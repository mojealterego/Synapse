from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.pool import StaticPool

from .errors import Conflict, Forbidden, Gone, NotFound, Unauthorized


class SQLAlchemyRepository:
    """SQLAlchemy repository for PostgreSQL and SQLite migration/test workflows.

    PostgreSQL uses SELECT ... FOR UPDATE to serialize room mutations across workers.
    SQLite remains useful for deterministic tests and local development, but is not
    advertised as a horizontally-scalable production database.
    """

    def __init__(self, database_url: str, *, pool_size: int = 10, max_overflow: int = 20):
        if not database_url or not database_url.strip():
            raise ValueError("DATABASE_URL must not be empty")
        self.database_url = database_url
        self.dialect_name = database_url.split(":", 1)[0].split("+", 1)[0]
        engine_options: dict[str, Any] = {"pool_pre_ping": True, "future": True}
        if self.dialect_name == "sqlite":
            engine_options["connect_args"] = {"check_same_thread": False, "timeout": 10}
            if database_url.endswith(":memory:") or database_url.endswith("/:memory:"):
                engine_options["poolclass"] = StaticPool
        else:
            engine_options.update(pool_size=max(1, pool_size), max_overflow=max(0, max_overflow), pool_recycle=1800)
        self.engine: Engine = create_engine(database_url, **engine_options)
        if self.dialect_name == "sqlite":
            from sqlalchemy import event

            @event.listens_for(self.engine, "connect")
            def _sqlite_pragmas(dbapi_connection, _connection_record) -> None:
                cursor = dbapi_connection.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.execute("PRAGMA busy_timeout=10000")
                cursor.close()
        self._initialize()

    def close(self) -> None:
        self.engine.dispose()

    @contextmanager
    def connection(self) -> Iterator[Connection]:
        with self.engine.connect() as connection:
            yield connection

    @contextmanager
    def transaction(self) -> Iterator[Connection]:
        with self.engine.begin() as connection:
            yield connection

    def _lock_suffix(self) -> str:
        return " FOR UPDATE" if self.dialect_name == "postgresql" else ""

    def health_check(self) -> bool:
        try:
            with self.connection() as connection:
                return connection.execute(text("SELECT 1")).scalar_one() == 1
        except SQLAlchemyError:
            return False

    def prune_expired_sessions(self, cutoff_epoch: int) -> int:
        with self.transaction() as connection:
            result = connection.execute(
                text("DELETE FROM sessions WHERE updated_at < :cutoff"),
                {"cutoff": cutoff_epoch},
            )
            return int(result.rowcount or 0)

    def _initialize(self) -> None:
        if self.dialect_name == "sqlite" and self.database_url.startswith("sqlite:///"):
            raw_path = self.database_url.removeprefix("sqlite:///").split("?", 1)[0]
            if raw_path and raw_path != ":memory:":
                Path(raw_path).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
        statements = (
            """CREATE TABLE IF NOT EXISTS sessions (
                id VARCHAR(64) PRIMARY KEY,
                room_code VARCHAR(16) NOT NULL UNIQUE,
                version INTEGER NOT NULL,
                state_json TEXT NOT NULL,
                created_at BIGINT NOT NULL,
                updated_at BIGINT NOT NULL
            )""",
            """CREATE TABLE IF NOT EXISTS players (
                id VARCHAR(64) PRIMARY KEY,
                session_id VARCHAR(64) NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                display_name VARCHAR(32) NOT NULL,
                role VARCHAR(16) NOT NULL CHECK(role IN ('HOST','PLAYER')),
                token_hash VARCHAR(128) NOT NULL,
                refresh_hash VARCHAR(128),
                refresh_expires_at BIGINT,
                joined_at BIGINT NOT NULL,
                UNIQUE(session_id, display_name)
            )""",
            """CREATE TABLE IF NOT EXISTS idempotency (
                session_id VARCHAR(64) NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                player_id VARCHAR(64) NOT NULL,
                command_id VARCHAR(128) NOT NULL,
                response_json TEXT NOT NULL,
                created_at BIGINT NOT NULL,
                request_hash VARCHAR(128),
                PRIMARY KEY(session_id, player_id, command_id)
            )""",
            "CREATE INDEX IF NOT EXISTS idx_players_session ON players(session_id)",
        )
        with self.transaction() as connection:
            for statement in statements:
                connection.execute(text(statement))
            player_columns = {column["name"] for column in inspect(connection).get_columns("players")}
            if "refresh_hash" not in player_columns:
                connection.execute(text("ALTER TABLE players ADD COLUMN refresh_hash VARCHAR(128)"))
            if "refresh_expires_at" not in player_columns:
                connection.execute(text("ALTER TABLE players ADD COLUMN refresh_expires_at BIGINT"))
            idempotency_columns = {column["name"] for column in inspect(connection).get_columns("idempotency")}
            if "request_hash" not in idempotency_columns:
                connection.execute(text("ALTER TABLE idempotency ADD COLUMN request_hash VARCHAR(128)"))
            connection.execute(text(
                "UPDATE players SET refresh_expires_at=joined_at+2592000 "
                "WHERE refresh_hash IS NOT NULL AND refresh_expires_at IS NULL"
            ))
            # Create indexes only after legacy columns have been upgraded.
            connection.execute(text("CREATE INDEX IF NOT EXISTS idx_players_refresh ON players(session_id, refresh_hash)"))

    @staticmethod
    def encode_state(state: dict[str, Any]) -> str:
        return json.dumps(state, ensure_ascii=False, separators=(",", ":"), sort_keys=True)

    @staticmethod
    def decode_state(raw: str) -> dict[str, Any]:
        return json.loads(raw)

    @staticmethod
    def _session(row: Any) -> dict[str, Any]:
        return {
            "id": row["id"], "room_code": row["room_code"],
            "version": int(row["version"]),
            "state": SQLAlchemyRepository.decode_state(row["state_json"]),
        }

    def create_session(self, session_id: str, room_code: str, state: dict[str, Any], host: dict[str, str], token_hash: str, now: int, refresh_hash: str | None = None, refresh_expires_at: int | None = None) -> None:
        try:
            with self.transaction() as connection:
                connection.execute(text(
                    "INSERT INTO sessions(id,room_code,version,state_json,created_at,updated_at) VALUES(:id,:room_code,1,:state_json,:now,:now)"
                ), {"id": session_id, "room_code": room_code, "state_json": self.encode_state(state), "now": now})
                connection.execute(text(
                    "INSERT INTO players(id,session_id,display_name,role,token_hash,refresh_hash,refresh_expires_at,joined_at) "
                    "VALUES(:id,:session_id,:display_name,'HOST',:token_hash,:refresh_hash,:refresh_expires_at,:now)"
                ), {"id": host["id"], "session_id": session_id, "display_name": host["display_name"],
                    "token_hash": token_hash, "refresh_hash": refresh_hash,
                    "refresh_expires_at": refresh_expires_at, "now": now})
        except IntegrityError as exc:
            if "room_code" in str(exc).lower():
                raise Conflict("UNIQUE constraint failed: sessions.room_code") from exc
            raise

    def get_session_by_id(self, session_id: str) -> dict[str, Any]:
        with self.connection() as connection:
            row = connection.execute(text("SELECT * FROM sessions WHERE id=:id"), {"id": session_id}).mappings().first()
        if row is None:
            raise NotFound("Session not found")
        return self._session(row)

    def get_session_by_code(self, room_code: str) -> dict[str, Any]:
        with self.connection() as connection:
            row = connection.execute(text("SELECT * FROM sessions WHERE room_code=:code"), {"code": room_code.upper()}).mappings().first()
        if row is None:
            raise NotFound("Room not found")
        return self._session(row)

    def add_player(self, session_id: str, player: dict[str, str], token_hash: str, now: int, refresh_hash: str | None = None, private_fragment: dict[str, Any] | None = None, refresh_expires_at: int | None = None) -> dict[str, Any]:
        with self.transaction() as connection:
            row = connection.execute(text(
                "SELECT version,state_json,room_code FROM sessions WHERE id=:id" + self._lock_suffix()
            ), {"id": session_id}).mappings().first()
            if row is None:
                raise NotFound("Session not found")
            state = self.decode_state(row["state_json"])
            if state.get("game_status") != "ACTIVE":
                raise Gone("This scenario is not accepting new players")
            if len(state["players"]) >= 12:
                raise Conflict("Session is full")
            if any(p["display_name"].casefold() == player["display_name"].casefold() for p in state["players"]):
                raise Conflict("Display name is already in use in this room")
            connection.execute(text(
                "INSERT INTO players(id,session_id,display_name,role,token_hash,refresh_hash,refresh_expires_at,joined_at) "
                "VALUES(:id,:session_id,:display_name,'PLAYER',:token_hash,:refresh_hash,:refresh_expires_at,:now)"
            ), {"id": player["id"], "session_id": session_id, "display_name": player["display_name"],
                "token_hash": token_hash, "refresh_hash": refresh_hash,
                "refresh_expires_at": refresh_expires_at, "now": now})
            state["players"].append(player)
            state.setdefault("private_fragments", {})[player["id"]] = private_fragment or {}
            version = int(row["version"]) + 1
            connection.execute(text(
                "UPDATE sessions SET version=:version,state_json=:state_json,updated_at=:now WHERE id=:id"
            ), {"version": version, "state_json": self.encode_state(state), "now": now, "id": session_id})
            return {"id": session_id, "room_code": row["room_code"], "version": version, "state": state}

    def remove_player(self, session_id: str, player_id: str, now: int) -> dict[str, Any]:
        """Atomically remove a non-host player under a database-level room lock."""
        with self.transaction() as connection:
            row = connection.execute(text(
                "SELECT version,state_json,room_code FROM sessions WHERE id=:id" + self._lock_suffix()
            ), {"id": session_id}).mappings().first()
            if row is None:
                raise NotFound("Session not found")
            state = self.decode_state(row["state_json"])
            players = state.get("players", [])
            index = next((i for i, item in enumerate(players) if item.get("id") == player_id), None)
            if index is None:
                raise NotFound("Player is no longer in this room")
            departing = players[index]
            if departing.get("role") == "HOST":
                raise Forbidden("Transfer host ownership or close the room before leaving")
            players.pop(index)
            if not players or sum(1 for item in players if item.get("role") == "HOST") != 1:
                raise Conflict("A room must retain exactly one host")
            fragments = state.get("private_fragments")
            if isinstance(fragments, dict):
                fragments.pop(player_id, None)
            selected = int(state.get("selected_player", 0))
            if index < selected:
                selected -= 1
            state["selected_player"] = selected % len(players)
            next_event_id = int(state.get("next_event_id", 1))
            events = state.setdefault("events", [])
            events.insert(0, {
                "id": next_event_id,
                "cycle": int(state.get("phase", 1)),
                "kind": "SYSTEM",
                "title": "Gracz opuścił pokój",
                "detail": f"{str(departing.get('display_name', 'Gracz'))[:32]} opuścił sesję.",
            })
            state["events"] = events[:50]
            state["next_event_id"] = next_event_id + 1
            if isinstance(state.get("results"), list):
                state["results"] = [item for item in state["results"] if item.get("player_id") != player_id]
                for rank, item in enumerate(state["results"], start=1):
                    item["rank"] = rank
            version = int(row["version"]) + 1
            connection.execute(text(
                "UPDATE sessions SET version=:version,state_json=:state_json,updated_at=:now WHERE id=:id"
            ), {"version": version, "state_json": self.encode_state(state), "now": now, "id": session_id})
            connection.execute(text(
                "DELETE FROM players WHERE session_id=:session_id AND id=:player_id"
            ), {"session_id": session_id, "player_id": player_id})
            connection.execute(text(
                "DELETE FROM idempotency WHERE session_id=:session_id AND player_id=:player_id"
            ), {"session_id": session_id, "player_id": player_id})
            return {"id": session_id, "room_code": row["room_code"], "version": version, "state": state}

    def find_player_by_refresh_hash(self, session_id: str, refresh_hash: str, now: int) -> dict[str, str]:
        with self.connection() as connection:
            row = connection.execute(text(
                "SELECT id,display_name,role FROM players WHERE session_id=:session_id AND refresh_hash=:refresh_hash AND refresh_expires_at>:now"
            ), {"session_id": session_id, "refresh_hash": refresh_hash, "now": now}).mappings().first()
        if row is None:
            raise Unauthorized("Invalid or expired refresh token")
        return {"id": row["id"], "display_name": row["display_name"], "role": row["role"]}

    def rotate_player_tokens(self, session_id: str, player_id: str, old_refresh_hash: str, new_access_hash: str, new_refresh_hash: str, new_refresh_expires_at: int) -> None:
        with self.transaction() as connection:
            result = connection.execute(text(
                "UPDATE players SET token_hash=:access_hash,refresh_hash=:new_hash,refresh_expires_at=:expires "
                "WHERE session_id=:session_id AND id=:player_id AND refresh_hash=:old_hash"
            ), {"access_hash": new_access_hash, "new_hash": new_refresh_hash, "expires": new_refresh_expires_at,
                "session_id": session_id, "player_id": player_id, "old_hash": old_refresh_hash})
            if result.rowcount != 1:
                raise Unauthorized("Refresh token was already rotated or is invalid")

    def revoke_player_tokens(self, session_id: str, player_id: str) -> None:
        with self.transaction() as connection:
            result = connection.execute(text(
                "UPDATE players SET token_hash='',refresh_hash=NULL,refresh_expires_at=0 WHERE session_id=:session_id AND id=:player_id"
            ), {"session_id": session_id, "player_id": player_id})
            if result.rowcount != 1:
                raise NotFound("Player not found")

    def authenticate_player(self, session_id: str, player_id: str, token_hash: str) -> dict[str, str]:
        with self.connection() as connection:
            row = connection.execute(text(
                "SELECT id,display_name,role FROM players WHERE session_id=:session_id AND id=:player_id AND token_hash=:token_hash"
            ), {"session_id": session_id, "player_id": player_id, "token_hash": token_hash}).mappings().first()
        if row is None:
            raise Unauthorized("Invalid or revoked access token")
        return {"id": row["id"], "display_name": row["display_name"], "role": row["role"]}

    def execute_idempotent(self, *, session_id: str, player_id: str, command_id: str, expected_version: int, now: int, request_hash: str, mutate) -> tuple[dict[str, Any], bool]:
        with self.transaction() as connection:
            # Lock before receipt lookup: concurrent retries serialize and see the first receipt.
            row = connection.execute(text(
                "SELECT version,state_json,room_code FROM sessions WHERE id=:id" + self._lock_suffix()
            ), {"id": session_id}).mappings().first()
            if row is None:
                raise NotFound("Session not found")
            receipt = connection.execute(text(
                "SELECT response_json,request_hash FROM idempotency "
                "WHERE session_id=:session_id AND player_id=:player_id AND command_id=:command_id"
            ), {"session_id": session_id, "player_id": player_id, "command_id": command_id}).mappings().first()
            if receipt is not None:
                if receipt["request_hash"] != request_hash:
                    raise Conflict("Idempotency key was already used for a different command", details={"idempotency_key_reused": True})
                return self.decode_state(receipt["response_json"]), True
            version = int(row["version"])
            if version != expected_version:
                raise Conflict("Session version changed", details={
                    "expected_version": expected_version, "current_version": version,
                    "current_state": self.decode_state(row["state_json"]),
                })
            state = self.decode_state(row["state_json"])
            next_state = mutate(state)
            players = next_state.get("players", [])
            if sum(1 for player in players if player.get("role") == "HOST") != 1:
                raise ValueError("A session must have exactly one host")
            for player in players:
                role = player.get("role")
                if role not in {"HOST", "PLAYER"}:
                    raise ValueError("Invalid persisted player role")
                result = connection.execute(text(
                    "UPDATE players SET role=:role WHERE session_id=:session_id AND id=:player_id"
                ), {"role": role, "session_id": session_id, "player_id": player["id"]})
                if result.rowcount != 1:
                    raise ValueError("Session state references an unknown player")
            next_version = version + 1
            response = {"session_id": session_id, "room_code": row["room_code"], "version": next_version, "state": next_state}
            connection.execute(text(
                "UPDATE sessions SET version=:version,state_json=:state_json,updated_at=:now WHERE id=:id"
            ), {"version": next_version, "state_json": self.encode_state(next_state), "now": now, "id": session_id})
            connection.execute(text(
                "INSERT INTO idempotency(session_id,player_id,command_id,response_json,created_at,request_hash) "
                "VALUES(:session_id,:player_id,:command_id,:response_json,:now,:request_hash)"
            ), {"session_id": session_id, "player_id": player_id, "command_id": command_id,
                "response_json": self.encode_state(response), "now": now, "request_hash": request_hash})
            return response, False
