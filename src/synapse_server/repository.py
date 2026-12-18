from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .errors import Conflict, NotFound, Unauthorized


class SQLiteRepository:
    """SQLite WAL repository; command mutation and idempotency receipt share one transaction."""

    def __init__(self, database_path: str):
        self.database_path = database_path
        self._schema_lock = threading.Lock()
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=10, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 10000")
        return connection

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        db = self._connect()
        try:
            yield db
        finally:
            db.close()

    def health_check(self) -> bool:
        try:
            with self.connection() as db:
                row = db.execute("SELECT 1").fetchone()
                return row is not None and row[0] == 1
        except sqlite3.Error:
            return False

    def prune_expired_sessions(self, cutoff_epoch: int) -> int:
        with self.transaction() as db:
            cursor = db.execute("DELETE FROM sessions WHERE updated_at < ?", (cutoff_epoch,))
            return int(cursor.rowcount)

    def _initialize(self) -> None:
        if self.database_path != ":memory:":
            Path(self.database_path).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
        with self._schema_lock, self.connection() as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript("""
            CREATE TABLE IF NOT EXISTS sessions (
                id TEXT PRIMARY KEY,
                room_code TEXT NOT NULL UNIQUE,
                version INTEGER NOT NULL,
                state_json TEXT NOT NULL,
                created_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS players (
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                display_name TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('HOST','PLAYER')),
                token_hash TEXT NOT NULL,
                refresh_hash TEXT,
                refresh_expires_at INTEGER,
                joined_at INTEGER NOT NULL,
                UNIQUE(session_id, display_name)
            );
            CREATE TABLE IF NOT EXISTS idempotency (
                session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                player_id TEXT NOT NULL,
                command_id TEXT NOT NULL,
                response_json TEXT NOT NULL,
                created_at INTEGER NOT NULL,
                request_hash TEXT,
                PRIMARY KEY(session_id, player_id, command_id)
            );
            CREATE INDEX IF NOT EXISTS idx_players_session ON players(session_id);
            """)
            player_columns = {row[1] for row in db.execute("PRAGMA table_info(players)").fetchall()}
            if "refresh_hash" not in player_columns:
                db.execute("ALTER TABLE players ADD COLUMN refresh_hash TEXT")
            if "refresh_expires_at" not in player_columns:
                db.execute("ALTER TABLE players ADD COLUMN refresh_expires_at INTEGER")
            db.execute("UPDATE players SET refresh_expires_at=joined_at+2592000 WHERE refresh_hash IS NOT NULL AND refresh_expires_at IS NULL")
            idempotency_columns = {row[1] for row in db.execute("PRAGMA table_info(idempotency)").fetchall()}
            if "request_hash" not in idempotency_columns:
                db.execute("ALTER TABLE idempotency ADD COLUMN request_hash TEXT")
            db.execute("CREATE INDEX IF NOT EXISTS idx_players_refresh ON players(session_id, refresh_hash)")

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def encode_state(state: dict[str, Any]) -> str:
        return json.dumps(state, ensure_ascii=False, separators=(",", ":"), sort_keys=True)

    @staticmethod
    def decode_state(raw: str) -> dict[str, Any]:
        return json.loads(raw)

    def create_session(self, session_id: str, room_code: str, state: dict[str, Any], host: dict[str, str], token_hash: str, now: int, refresh_hash: str | None = None, refresh_expires_at: int | None = None) -> None:
        with self.transaction() as db:
            db.execute(
                "INSERT INTO sessions(id,room_code,version,state_json,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                (session_id, room_code, 1, self.encode_state(state), now, now),
            )
            db.execute(
                "INSERT INTO players(id,session_id,display_name,role,token_hash,refresh_hash,refresh_expires_at,joined_at) VALUES(?,?,?,?,?,?,?,?)",
                (host["id"], session_id, host["display_name"], "HOST", token_hash, refresh_hash, refresh_expires_at, now),
            )

    def get_session_by_id(self, session_id: str) -> dict[str, Any]:
        with self.connection() as db:
            row = db.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
        if row is None:
            raise NotFound("Session not found")
        return {"id": row["id"], "room_code": row["room_code"], "version": row["version"], "state": self.decode_state(row["state_json"])}

    def get_session_by_code(self, room_code: str) -> dict[str, Any]:
        with self.connection() as db:
            row = db.execute("SELECT * FROM sessions WHERE room_code=?", (room_code.upper(),)).fetchone()
        if row is None:
            raise NotFound("Room not found")
        return {"id": row["id"], "room_code": row["room_code"], "version": row["version"], "state": self.decode_state(row["state_json"])}

    def add_player(self, session_id: str, player: dict[str, str], token_hash: str, now: int, refresh_hash: str | None = None, private_fragment: dict[str, Any] | None = None, refresh_expires_at: int | None = None) -> dict[str, Any]:
        with self.transaction() as db:
            row = db.execute("SELECT version,state_json,room_code FROM sessions WHERE id=?", (session_id,)).fetchone()
            if row is None:
                raise NotFound("Session not found")
            state = self.decode_state(row["state_json"])
            if state.get("game_status") != "ACTIVE":
                from .errors import Gone
                raise Gone("This scenario is not accepting new players")
            if len(state["players"]) >= 12:
                raise Conflict("Session is full")
            if any(p["display_name"].casefold() == player["display_name"].casefold() for p in state["players"]):
                raise Conflict("Display name is already in use in this room")
            db.execute(
                "INSERT INTO players(id,session_id,display_name,role,token_hash,refresh_hash,refresh_expires_at,joined_at) VALUES(?,?,?,?,?,?,?,?)",
                (player["id"], session_id, player["display_name"], "PLAYER", token_hash, refresh_hash, refresh_expires_at, now),
            )
            state["players"].append(player)
            state.setdefault("private_fragments", {})[player["id"]] = private_fragment or {}
            version = int(row["version"]) + 1
            db.execute("UPDATE sessions SET version=?,state_json=?,updated_at=? WHERE id=?", (version, self.encode_state(state), now, session_id))
            return {"id": session_id, "room_code": row["room_code"], "version": version, "state": state}

    def remove_player(self, session_id: str, player_id: str, now: int) -> dict[str, Any]:
        """Atomically remove a non-host player and all of their private/session credentials."""
        with self.transaction() as db:
            row = db.execute(
                "SELECT version,state_json,room_code FROM sessions WHERE id=?",
                (session_id,),
            ).fetchone()
            if row is None:
                raise NotFound("Session not found")
            state = self.decode_state(row["state_json"])
            players = state.get("players", [])
            index = next((i for i, item in enumerate(players) if item.get("id") == player_id), None)
            if index is None:
                raise NotFound("Player is no longer in this room")
            departing = players[index]
            if departing.get("role") == "HOST":
                from .errors import Forbidden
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
            db.execute(
                "UPDATE sessions SET version=?,state_json=?,updated_at=? WHERE id=?",
                (version, self.encode_state(state), now, session_id),
            )
            db.execute("DELETE FROM players WHERE session_id=? AND id=?", (session_id, player_id))
            db.execute("DELETE FROM idempotency WHERE session_id=? AND player_id=?", (session_id, player_id))
            return {"id": session_id, "room_code": row["room_code"], "version": version, "state": state}

    def find_player_by_refresh_hash(self, session_id: str, refresh_hash: str, now: int) -> dict[str, str]:
        with self.connection() as db:
            row = db.execute(
                "SELECT id,display_name,role FROM players WHERE session_id=? AND refresh_hash=? AND refresh_expires_at>?",
                (session_id, refresh_hash, now),
            ).fetchone()
        if row is None:
            raise Unauthorized("Invalid or expired refresh token")
        return {"id": row["id"], "display_name": row["display_name"], "role": row["role"]}

    def rotate_player_tokens(self, session_id: str, player_id: str, old_refresh_hash: str, new_access_hash: str, new_refresh_hash: str, new_refresh_expires_at: int) -> None:
        with self.transaction() as db:
            cursor = db.execute(
                "UPDATE players SET token_hash=?, refresh_hash=?, refresh_expires_at=? WHERE session_id=? AND id=? AND refresh_hash=?",
                (new_access_hash, new_refresh_hash, new_refresh_expires_at, session_id, player_id, old_refresh_hash),
            )
            if cursor.rowcount != 1:
                raise Unauthorized("Refresh token was already rotated or is invalid")

    def revoke_player_tokens(self, session_id: str, player_id: str) -> None:
        with self.transaction() as db:
            cursor = db.execute(
                "UPDATE players SET token_hash='', refresh_hash=NULL, refresh_expires_at=0 WHERE session_id=? AND id=?",
                (session_id, player_id),
            )
            if cursor.rowcount != 1:
                raise NotFound("Player not found")

    def authenticate_player(self, session_id: str, player_id: str, token_hash: str) -> dict[str, str]:
        with self.connection() as db:
            row = db.execute(
                "SELECT id,display_name,role FROM players WHERE session_id=? AND id=? AND token_hash=?",
                (session_id, player_id, token_hash),
            ).fetchone()
        if row is None:
            raise Unauthorized("Invalid or revoked access token")
        return {"id": row["id"], "display_name": row["display_name"], "role": row["role"]}

    def execute_idempotent(self, *, session_id: str, player_id: str, command_id: str, expected_version: int, now: int, request_hash: str, mutate) -> tuple[dict[str, Any], bool]:
        with self.transaction() as db:
            receipt = db.execute(
                "SELECT response_json,request_hash FROM idempotency WHERE session_id=? AND player_id=? AND command_id=?",
                (session_id, player_id, command_id),
            ).fetchone()
            if receipt is not None:
                if receipt["request_hash"] != request_hash:
                    raise Conflict("Idempotency key was already used for a different command", details={"idempotency_key_reused": True})
                return self.decode_state(receipt["response_json"]), True
            row = db.execute("SELECT version,state_json,room_code FROM sessions WHERE id=?", (session_id,)).fetchone()
            if row is None:
                raise NotFound("Session not found")
            version = int(row["version"])
            if version != expected_version:
                raise Conflict("Session version changed", details={"expected_version": expected_version, "current_version": version, "current_state": self.decode_state(row["state_json"])})
            state = self.decode_state(row["state_json"])
            next_state = mutate(state)
            players = next_state.get("players", [])
            if sum(1 for player in players if player.get("role") == "HOST") != 1:
                raise ValueError("A session must have exactly one host")
            for player in players:
                role = player.get("role")
                if role not in {"HOST", "PLAYER"}:
                    raise ValueError("Invalid persisted player role")
                cursor = db.execute("UPDATE players SET role=? WHERE session_id=? AND id=?", (role, session_id, player["id"]))
                if cursor.rowcount != 1:
                    raise ValueError("Session state references an unknown player")
            next_version = version + 1
            response = {"session_id": session_id, "room_code": row["room_code"], "version": next_version, "state": next_state}
            db.execute("UPDATE sessions SET version=?,state_json=?,updated_at=? WHERE id=?", (next_version, self.encode_state(next_state), now, session_id))
            db.execute(
                "INSERT INTO idempotency(session_id,player_id,command_id,response_json,created_at,request_hash) VALUES(?,?,?,?,?,?)",
                (session_id, player_id, command_id, self.encode_state(response), now, request_hash),
            )
            return response, False
