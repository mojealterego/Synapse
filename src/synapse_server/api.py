from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
from collections import defaultdict
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, Header, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

from .config import Settings
from .errors import DependencyUnavailable, Forbidden, NotFound, RateLimited, SynapseError, Unauthorized
from .observability import Metrics, SecretRedactionFilter, SlidingWindowLimiter
from .repository import SQLiteRepository
from .sqlalchemy_repository import SQLAlchemyRepository
from .redis_runtime import RedisEventBus, RedisSlidingWindowLimiter
from .schemas import CommandEnvelope, CommandRequest, CreateSessionRequest, JoinSessionRequest, RefreshSessionRequest
from .security import Principal, decode_token
from .service import SynapseService

logger = logging.getLogger("synapse")
logger.addFilter(SecretRedactionFilter())


def server_event(event_type: str, state_version: int = 0, data: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "protocol_version": 1,
        "event_id": str(uuid.uuid4()),
        "type": event_type,
        "state_version": max(0, int(state_version)),
        "data": data or {},
    }


class ConnectionManager:
    def __init__(self) -> None:
        self._connections: dict[str, dict[WebSocket, tuple[str, str]]] = defaultdict(dict)
        self._send_locks: dict[WebSocket, asyncio.Lock] = {}
        self._lock = asyncio.Lock()

    async def disconnect(self, session_id: str, websocket: WebSocket) -> None:
        async with self._lock:
            self._connections[session_id].pop(websocket, None)
            self._send_locks.pop(websocket, None)
            if not self._connections[session_id]:
                self._connections.pop(session_id, None)

    async def register(self, session_id: str, websocket: WebSocket, player_id: str, token: str) -> None:
        async with self._lock:
            self._connections[session_id][websocket] = (player_id, token)
            self._send_locks[websocket] = asyncio.Lock()

    async def send_json(self, websocket: WebSocket, payload: dict[str, Any]) -> None:
        async with self._lock:
            lock = self._send_locks.get(websocket)
        if lock is None:
            return
        async with lock:
            await websocket.send_json(payload)

    async def disconnect_player(self, session_id: str, player_id: str, *, code: int = 4401) -> None:
        async with self._lock:
            targets = [socket for socket, identity in self._connections.get(session_id, {}).items() if identity[0] == player_id]
        for socket in targets:
            async with self._lock:
                send_lock = self._send_locks.get(socket)
            try:
                if send_lock is None:
                    await socket.close(code=code, reason="Session credentials rotated")
                else:
                    async with send_lock:
                        await socket.close(code=code, reason="Session credentials rotated")
            except Exception:
                pass
            await self.disconnect(session_id, socket)

    async def close_all(self) -> None:
        async with self._lock:
            targets = [(session_id, socket) for session_id, group in self._connections.items() for socket in group]
        for session_id, socket in targets:
            try:
                await asyncio.wait_for(socket.close(code=1001, reason="Server shutdown"), timeout=1.0)
            except Exception:
                pass
            await self.disconnect(session_id, socket)

    async def broadcast_all(self, service: SynapseService, jwt_secret: str) -> None:
        """Reconcile every local socket after a Redis subscriber reconnects."""
        async with self._lock:
            session_ids = list(self._connections)
        for session_id in session_ids:
            await self.broadcast_state(session_id, service, jwt_secret)

    async def broadcast_state(self, session_id: str, service: SynapseService, jwt_secret: str) -> None:
        async with self._lock:
            targets = list(self._connections.get(session_id, {}).items())
        stale = []
        for socket, (player_id, token) in targets:
            try:
                principal = decode_token(token, jwt_secret)
                if principal.session_id != session_id or principal.player_id != player_id:
                    raise Unauthorized("WebSocket token binding mismatch")
                service.authenticate(session_id, player_id, token)
                snapshot = service.get_player_snapshot(session_id, player_id)
                await asyncio.wait_for(self.send_json(socket, server_event(
                    "STATE",
                    snapshot["version"],
                    {"state": snapshot["state"], "private_view": snapshot["private_view"]},
                )), timeout=2.0)
            except SynapseError:
                try:
                    await socket.close(code=4401, reason="Session token expired or revoked")
                except Exception:
                    pass
                stale.append(socket)
            except Exception:
                try:
                    await socket.close(code=4410, reason="WebSocket delivery timeout or failure")
                except Exception:
                    pass
                stale.append(socket)
        for socket in stale:
            await self.disconnect(session_id, socket)


def create_app(settings: Settings | None = None, repository: Any | None = None, *, event_bus_override: Any | None = None) -> FastAPI:
    config = settings or Settings.from_env()
    config.ensure_database_directory()
    if repository is not None:
        repo = repository
    elif config.database_url:
        repo = SQLAlchemyRepository(config.database_url, pool_size=config.database_pool_size, max_overflow=config.database_max_overflow)
    else:
        repo = SQLiteRepository(config.database_path)
    service = SynapseService(repo, jwt_secret=config.jwt_secret, jwt_ttl_seconds=config.jwt_ttl_seconds, refresh_ttl_seconds=config.refresh_ttl_seconds)
    local_limiter = SlidingWindowLimiter(config.rate_limit_requests, config.rate_limit_window_seconds)
    local_room_limiter = SlidingWindowLimiter(max(5, config.rate_limit_requests // 3), config.rate_limit_window_seconds)
    event_bus = event_bus_override or (RedisEventBus(config.redis_url) if config.redis_url else None)
    redis_limiter = RedisSlidingWindowLimiter(event_bus.client) if event_bus else None
    metrics = Metrics()
    sockets = ConnectionManager()

    async def check_limit(key: str, *, room: bool = False) -> bool:
        maximum = max(5, config.rate_limit_requests // 3) if room else config.rate_limit_requests
        if redis_limiter is not None:
            try:
                return await redis_limiter.check(key, maximum, config.rate_limit_window_seconds)
            except Exception as exc:
                logger.error("redis_rate_limit_failed error_type=%s", type(exc).__name__)
                raise DependencyUnavailable("Shared rate limiter is unavailable; retry shortly") from exc
        return (local_room_limiter if room else local_limiter).check(key)

    async def publish_state(session_id: str) -> None:
        if event_bus is None:
            await sockets.broadcast_state(session_id, service, config.jwt_secret)
            return
        try:
            await event_bus.publish_state(session_id)
        except Exception as exc:
            logger.error("redis_state_publish_failed session_id=%s error_type=%s", session_id, type(exc).__name__)
            await sockets.broadcast_state(session_id, service, config.jwt_secret)

    async def publish_disconnect(session_id: str, player_id: str) -> None:
        if event_bus is None:
            await sockets.disconnect_player(session_id, player_id)
            return
        try:
            await event_bus.publish_disconnect(session_id, player_id)
        except Exception as exc:
            logger.error("redis_disconnect_publish_failed session_id=%s player_id=%s error_type=%s", session_id, player_id, type(exc).__name__)
            await sockets.disconnect_player(session_id, player_id)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        listener_task: asyncio.Task | None = None
        if event_bus is not None:
            await event_bus.ping()

            async def handle_redis_event(event: dict[str, str]) -> None:
                if event["type"] == "STATE":
                    await sockets.broadcast_state(event["session_id"], service, config.jwt_secret)
                elif event["type"] == "DISCONNECT":
                    await sockets.disconnect_player(event["session_id"], event["player_id"])

            listener_ready = asyncio.Event()

            async def redis_listener_supervisor() -> None:
                retry_delay = 1.0
                while True:
                    pubsub = None
                    try:
                        pubsub = await event_bus.subscribe()
                        listener_ready.set()
                        retry_delay = 1.0
                        await sockets.broadcast_all(service, config.jwt_secret)
                        await event_bus.listen(pubsub, handle_redis_event)
                        raise RuntimeError("Redis pubsub listener ended unexpectedly")
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:
                        logger.error("redis_listener_interrupted error_type=%s retry_seconds=%s", type(exc).__name__, retry_delay)
                        await asyncio.sleep(retry_delay)
                        retry_delay = min(15.0, retry_delay * 2)
                    finally:
                        if pubsub is not None:
                            try:
                                await event_bus.close_pubsub(pubsub)
                            except Exception:
                                logger.warning("redis_pubsub_cleanup_failed")

            listener_task = asyncio.create_task(redis_listener_supervisor(), name="synapse-redis-events")
            await asyncio.wait_for(listener_ready.wait(), timeout=5.0)
        logger.info("SYNAPSE server started; environment=%s; database=%s; redis=%s", config.app_env, "external" if config.database_url else "sqlite", bool(event_bus))
        try:
            yield
        finally:
            if listener_task is not None:
                listener_task.cancel()
                try:
                    await listener_task
                except asyncio.CancelledError:
                    pass
            await sockets.close_all()
            if event_bus is not None:
                await event_bus.close()
            close_repo = getattr(repo, "close", None)
            if callable(close_repo):
                close_repo()
            logger.info("SYNAPSE server stopped")

    app = FastAPI(title="SYNAPSE Multiplayer API", version="0.3.0", lifespan=lifespan)
    app.state.service = service
    app.state.metrics = metrics
    app.state.sockets = sockets
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(config.cors_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
    )

    @app.middleware("http")
    async def measure_requests(request: Request, call_next):
        started = time.perf_counter()
        try:
            response = await call_next(request)
            response.headers["Cache-Control"] = "no-store"
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["Referrer-Policy"] = "no-referrer"
            return response
        finally:
            route = request.scope.get("route")
            metric_name = getattr(route, "path", request.url.path)
            metrics.record(str(metric_name), time.perf_counter() - started)

    def request_correlation_id(request: Request) -> str:
        candidate = request.headers.get("x-request-id", "").strip()
        if re.fullmatch(r"[A-Za-z0-9._:-]{1,80}", candidate):
            return candidate
        return uuid.uuid4().hex

    def error_response(
        request: Request,
        *,
        status_code: int,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> JSONResponse:
        correlation_id = request_correlation_id(request)
        retryable = status_code in {408, 425, 429, 502, 503, 504} or status_code >= 500
        error = {
            "code": code[:80],
            "message": message[:240],
            "retryable": retryable,
            "correlation_id": correlation_id,
        }
        if details:
            error["details"] = details
        return JSONResponse(
            status_code=status_code,
            content={"error": error},
            headers={"X-Request-ID": correlation_id, "Cache-Control": "no-store"},
        )

    @app.exception_handler(SynapseError)
    async def synapse_error_handler(request: Request, exc: SynapseError):
        return error_response(
            request,
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            details=exc.details,
        )

    @app.exception_handler(RequestValidationError)
    async def request_validation_error_handler(request: Request, exc: RequestValidationError):
        fields = sorted({
            ".".join(str(part) for part in item.get("loc", ()) if isinstance(part, (str, int)))[:128]
            for item in exc.errors()
        })
        return error_response(
            request,
            status_code=422,
            code="validation_failed",
            message="Request payload did not satisfy the API contract.",
            details={"fields": fields},
        )

    @app.exception_handler(Exception)
    async def unexpected_error_handler(request: Request, exc: Exception):
        correlation_id = request_correlation_id(request)
        logger.error(
            "unhandled_request_error correlation_id=%s error_type=%s",
            correlation_id,
            type(exc).__name__,
        )
        return error_response(
            request,
            status_code=500,
            code="internal_error",
            message="Unexpected server error. Use the correlation ID when contacting support.",
        )

    def get_principal(authorization: str | None = Header(default=None)) -> Principal:
        if not authorization or not authorization.startswith("Bearer "):
            raise Unauthorized("Bearer token required")
        token = authorization[7:].strip()
        principal = decode_token(token, config.jwt_secret)
        player = service.authenticate(principal.session_id, principal.player_id, token)
        return Principal(player["id"], principal.session_id, player["role"], player["display_name"])

    async def rate_limit(principal: Principal) -> None:
        if not await check_limit(f"{principal.session_id}:{principal.player_id}"):
            raise RateLimited("Too many requests; retry later")

    @app.get("/health")
    def health():
        return {"status": "ok", "service": "synapse-multiplayer", "version": "0.3.0"}

    @app.get("/health/live")
    def liveness():
        return {"status": "alive"}

    @app.get("/health/ready")
    async def readiness():
        if not repo.health_check():
            return JSONResponse(status_code=503, content={"status": "not_ready", "dependency": "database"})
        if event_bus is not None:
            try:
                await event_bus.ping()
            except Exception:
                return JSONResponse(status_code=503, content={"status": "not_ready", "dependency": "redis"})
        return {"status": "ready", "dependencies": {"database": "ready", "redis": "ready" if event_bus else "not_configured"}}

    @app.get("/metrics")
    def metrics_endpoint():
        if config.app_env == "production":
            raise NotFound("Metrics endpoint is disabled in production")
        return metrics.snapshot()

    @app.post("/v1/sessions", status_code=201)
    async def create_session(body: CreateSessionRequest, request: Request):
        client_ip = request.client.host if request.client else "unknown"
        if not await check_limit(f"create:{client_ip}", room=True):
            raise RateLimited("Too many room creation attempts; retry later")
        result = service.create_session(body.display_name, body.scenario_id.value)
        logger.info("session_created session_id=%s", result["session_id"])
        return result

    @app.post("/v1/sessions/{room_code}/join")
    async def join_session(room_code: str, body: JoinSessionRequest, request: Request):
        client_ip = request.client.host if request.client else "unknown"
        if not await check_limit(f"join:{client_ip}", room=True):
            raise RateLimited("Too many room join attempts; retry later")
        if not re.fullmatch(r"[A-HJ-NP-Z2-9]{8}", room_code.upper()):
            raise SynapseError("Invalid room code")
        result = service.join_session(room_code.upper(), body.display_name)
        logger.info("player_joined session_id=%s player_id=%s", result["session_id"], result["state"]["players"][-1]["id"])
        await publish_state(result["session_id"])
        return result

    @app.post("/v1/sessions/{session_id}/refresh")
    async def refresh_session(session_id: str, body: RefreshSessionRequest, request: Request):
        client_ip = request.client.host if request.client else "unknown"
        if not await check_limit(f"refresh:{client_ip}", room=True):
            raise RateLimited("Too many token refresh attempts; retry later")
        result = service.refresh_session(session_id, body.refresh_token)
        rotated_player_id = result.pop("_rotated_player_id")
        await publish_disconnect(session_id, rotated_player_id)
        return result

    @app.post("/v1/sessions/{session_id}/logout", status_code=204)
    async def logout_session(session_id: str, principal: Principal = Depends(get_principal)):
        await rate_limit(principal)
        if principal.session_id != session_id:
            raise Forbidden("Token is bound to another session")
        service.logout(session_id, principal.player_id)
        await publish_disconnect(session_id, principal.player_id)
        return Response(status_code=204)

    @app.post("/v1/sessions/{session_id}/leave", status_code=204)
    async def leave_session(session_id: str, principal: Principal = Depends(get_principal)):
        await rate_limit(principal)
        if principal.session_id != session_id:
            raise Forbidden("Token is bound to another session")
        service.leave_session(session_id, principal.player_id)
        await publish_disconnect(session_id, principal.player_id)
        await publish_state(session_id)
        logger.info("player_left session_id=%s player_id=%s", session_id, principal.player_id)
        return Response(status_code=204)

    @app.get("/v1/sessions/{session_id}/state")
    async def get_state(session_id: str, principal: Principal = Depends(get_principal)):
        await rate_limit(principal)
        if principal.session_id != session_id:
            raise Forbidden("Token is bound to another session")
        return service.get_player_snapshot(session_id, principal.player_id)

    @app.post("/v1/sessions/{session_id}/commands", response_model=CommandEnvelope)
    async def execute_command(session_id: str, body: CommandRequest, principal: Principal = Depends(get_principal)):
        await rate_limit(principal)
        if principal.session_id != session_id:
            raise Forbidden("Token is bound to another session")
        player = {"id": principal.player_id, "display_name": principal.display_name, "role": principal.role}
        response, duplicate = service.command(
            session_id=session_id, player=player, command_id=body.command_id,
            expected_version=body.expected_version, command_type=body.type.value, payload=body.payload,
        )
        await publish_state(session_id)
        return {"session_id": response["session_id"], "version": response["version"], "state": response["state"], "private_view": response["private_view"], "duplicate": duplicate}

    @app.websocket("/v1/sessions/{session_id}/stream")
    async def session_stream(websocket: WebSocket, session_id: str):
        origin = websocket.headers.get("origin")
        if origin and origin not in config.cors_origins and "*" not in config.cors_origins:
            await websocket.close(code=4403, reason="Origin is not allowed")
            return
        client_ip = websocket.client.host if websocket.client else "unknown"
        if not await check_limit(f"ws:{client_ip}", room=True):
            await websocket.close(code=4429, reason="Too many connection attempts")
            return
        await websocket.accept()
        try:
            try:
                message = await asyncio.wait_for(websocket.receive_json(), timeout=8)
            except asyncio.TimeoutError:
                await websocket.close(code=4401, reason="Authentication timeout")
                return
            if not isinstance(message, dict) or set(message) != {"type", "token"} or message.get("type") != "AUTH" or not isinstance(message.get("token"), str):
                await websocket.close(code=4401, reason="Authentication required")
                return
            principal = decode_token(message["token"], config.jwt_secret)
            if principal.session_id != session_id:
                await websocket.close(code=4403, reason="Wrong session")
                return
            service.authenticate(session_id, principal.player_id, message["token"])
            snapshot = service.get_player_snapshot(session_id, principal.player_id)
            await sockets.register(session_id, websocket, principal.player_id, message["token"])
            await asyncio.wait_for(
                sockets.send_json(websocket, server_event(
                    "SNAPSHOT",
                    snapshot["version"],
                    {"state": snapshot["state"], "private_view": snapshot["private_view"]},
                )),
                timeout=2.0,
            )
            while True:
                try:
                    data = await asyncio.wait_for(websocket.receive_json(), timeout=70.0)
                except asyncio.TimeoutError:
                    await websocket.close(code=4408, reason="Heartbeat timeout")
                    return
                if data == {"type": "PING"}:
                    current_principal = decode_token(message["token"], config.jwt_secret)
                    if current_principal.session_id != session_id or current_principal.player_id != principal.player_id:
                        await websocket.close(code=4401, reason="Session token binding mismatch")
                        return
                    service.authenticate(session_id, principal.player_id, message["token"])
                    await sockets.send_json(websocket, server_event("PONG"))
                else:
                    await websocket.send_json(server_event(
                        "ERROR",
                        snapshot["version"],
                        {"code": "COMMANDS_USE_HTTP", "message": "Submit commands through the idempotent HTTP command endpoint."},
                    ))
        except WebSocketDisconnect:
            pass
        except SynapseError:
            await websocket.close(code=4401, reason="Invalid session token")
        finally:
            await sockets.disconnect(session_id, websocket)

    return app


app = create_app()
