from __future__ import annotations

import hashlib
import json
import logging
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

logger = logging.getLogger("synapse.redis")


class RedisSlidingWindowLimiter:
    """Atomic cross-worker sliding-window limiter using Redis server time.

    All replicas use the same clock source, so host clock drift cannot widen or
    shrink the effective rate-limit window.
    """

    _SCRIPT = """
    local key = KEYS[1]
    local redis_time = redis.call('TIME')
    local now = tonumber(redis_time[1]) * 1000 + math.floor(tonumber(redis_time[2]) / 1000)
    local window_ms = tonumber(ARGV[1])
    local maximum = tonumber(ARGV[2])
    local member = ARGV[3]
    local cutoff = now - window_ms
    redis.call('ZREMRANGEBYSCORE', key, '-inf', cutoff)
    local count = redis.call('ZCARD', key)
    if count >= maximum then
      redis.call('PEXPIRE', key, window_ms)
      return 0
    end
    redis.call('ZADD', key, now, member)
    redis.call('PEXPIRE', key, window_ms)
    return 1
    """

    def __init__(self, client: Any, *, prefix: str = "synapse:ratelimit:v1") -> None:
        self.client = client
        self.prefix = prefix

    async def check(self, key: str, maximum: int, window_seconds: int) -> bool:
        safe_key = hashlib.sha256(key.encode("utf-8")).hexdigest()
        redis_key = f"{self.prefix}:{safe_key}"
        window_ms = max(1, window_seconds) * 1000
        result = await self.client.eval(
            self._SCRIPT,
            1,
            redis_key,
            window_ms,
            max(1, maximum),
            uuid.uuid4().hex,
        )
        return int(result) == 1


class RedisEventBus:
    """Cross-process invalidation/fanout bus. Events intentionally carry no secrets or state."""

    CHANNEL = "synapse:events:v1"

    def __init__(self, redis_url: str, *, client: Any | None = None) -> None:
        if client is None:
            try:
                from redis.asyncio import Redis
            except ImportError as exc:
                raise RuntimeError("REDIS_URL is configured but the 'redis' package is not installed") from exc
            client = Redis.from_url(
                redis_url, decode_responses=True, socket_connect_timeout=3,
                socket_timeout=5, health_check_interval=30, retry_on_timeout=True,
            )
        self.client = client

    async def ping(self) -> bool:
        return bool(await self.client.ping())

    async def subscribe(self):
        pubsub = self.client.pubsub()
        await pubsub.subscribe(self.CHANNEL)
        return pubsub

    async def publish_state(self, session_id: str) -> None:
        await self.client.publish(self.CHANNEL, json.dumps({"type": "STATE", "session_id": session_id}, separators=(",", ":")))

    async def publish_disconnect(self, session_id: str, player_id: str) -> None:
        await self.client.publish(self.CHANNEL, json.dumps({"type": "DISCONNECT", "session_id": session_id, "player_id": player_id}, separators=(",", ":")))

    async def listen(self, pubsub: Any, handler: Callable[[dict[str, str]], Awaitable[None]]) -> None:
        async for message in pubsub.listen():
            if not isinstance(message, dict) or message.get("type") != "message":
                continue
            raw = message.get("data")
            if not isinstance(raw, str) or len(raw) > 1024:
                continue
            try:
                event = json.loads(raw)
            except json.JSONDecodeError:
                logger.warning("redis_event_invalid_json")
                continue
            if not isinstance(event, dict):
                continue
            event_type = event.get("type")
            session_id = event.get("session_id")
            if event_type == "STATE" and isinstance(session_id, str) and 1 <= len(session_id) <= 64:
                await handler({"type": "STATE", "session_id": session_id})
            elif (
                event_type == "DISCONNECT" and isinstance(session_id, str) and 1 <= len(session_id) <= 64
                and isinstance(event.get("player_id"), str) and 1 <= len(event["player_id"]) <= 64
            ):
                await handler({"type": "DISCONNECT", "session_id": session_id, "player_id": event["player_id"]})
            else:
                logger.warning("redis_event_rejected type=%s", str(event_type)[:24])

    async def close_pubsub(self, pubsub: Any) -> None:
        try:
            await pubsub.unsubscribe(self.CHANNEL)
        finally:
            close = getattr(pubsub, "aclose", None) or getattr(pubsub, "close", None)
            if close:
                result = close()
                if hasattr(result, "__await__"):
                    await result

    async def close(self, pubsub: Any | None = None) -> None:
        if pubsub is not None:
            await self.close_pubsub(pubsub)
        close_client = getattr(self.client, "aclose", None) or getattr(self.client, "close", None)
        if close_client:
            result = close_client()
            if hasattr(result, "__await__"):
                await result
