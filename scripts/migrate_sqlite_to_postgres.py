from __future__ import annotations

import argparse
import os
import sqlite3
from pathlib import Path

from sqlalchemy import text

from synapse_server.sqlalchemy_repository import SQLAlchemyRepository

TABLES = ("sessions", "players", "idempotency")


def migrate_sqlite_to_database(source_path: str | Path, target_database_url: str) -> dict[str, int]:
    source = Path(source_path).expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError("SQLite source file does not exist")
    if not target_database_url:
        raise ValueError("Target database URL is required")
    if target_database_url.startswith("sqlite:///"):
        target_path = target_database_url.removeprefix("sqlite:///").split("?", 1)[0]
        if target_path != ":memory:" and Path(target_path).expanduser().resolve() == source:
            raise ValueError("Source and target must not be the same SQLite file")
    db = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA query_only=ON")
        available = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        missing = set(TABLES) - available
        if missing:
            raise ValueError("SQLite source is missing required tables: " + ", ".join(sorted(missing)))
        rows = {table: [dict(row) for row in db.execute(f"SELECT * FROM {table}")] for table in TABLES}
    finally:
        db.close()
    target = SQLAlchemyRepository(target_database_url)
    try:
        with target.transaction() as connection:
            current = {table: int(connection.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()) for table in TABLES}
            if any(current.values()):
                raise RuntimeError("Target database is not empty; migration will not overwrite or merge")
            for row in rows["sessions"]:
                connection.execute(text(
                    "INSERT INTO sessions(id,room_code,version,state_json,created_at,updated_at) "
                    "VALUES(:id,:room_code,:version,:state_json,:created_at,:updated_at)"
                ), row)
            for row in rows["players"]:
                row.setdefault("refresh_hash", None)
                row.setdefault("refresh_expires_at", None)
                connection.execute(text(
                    "INSERT INTO players(id,session_id,display_name,role,token_hash,refresh_hash,refresh_expires_at,joined_at) "
                    "VALUES(:id,:session_id,:display_name,:role,:token_hash,:refresh_hash,:refresh_expires_at,:joined_at)"
                ), row)
            for row in rows["idempotency"]:
                row.setdefault("request_hash", None)
                connection.execute(text(
                    "INSERT INTO idempotency(session_id,player_id,command_id,response_json,created_at,request_hash) "
                    "VALUES(:session_id,:player_id,:command_id,:response_json,:created_at,:request_hash)"
                ), row)
        with target.connection() as connection:
            imported = {table: int(connection.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()) for table in TABLES}
        expected = {table: len(rows[table]) for table in TABLES}
        if imported != expected:
            raise RuntimeError(f"Migration verification failed: expected {expected}, imported {imported}")
        return imported
    finally:
        target.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Migrate SYNAPSE SQLite data to PostgreSQL/SQLAlchemy")
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--database-url-env", default="DATABASE_URL")
    parser.add_argument("--confirm", action="store_true")
    args = parser.parse_args()
    if not args.confirm:
        parser.error("Refusing to migrate without --confirm. The target must be empty.")
    target_url = os.getenv(args.database_url_env, "").strip()
    if not target_url:
        parser.error(f"Environment variable {args.database_url_env} is not set")
    counts = migrate_sqlite_to_database(args.source, target_url)
    print("SYNAPSE migration completed; rows imported: " + ", ".join(f"{key}={value}" for key, value in counts.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
