from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path


def backup_database(source: Path, destination: Path) -> None:
    if not source.is_file():
        raise FileNotFoundError(f"Database file not found: {source}")
    source_resolved = source.resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    if source_resolved == destination.resolve():
        raise ValueError("Backup destination must differ from the live database")
    if destination.exists():
        raise FileExistsError(f"Backup destination already exists: {destination.name}")
    fd, temporary_name = tempfile.mkstemp(prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent)
    os.close(fd)
    temporary = Path(temporary_name)
    try:
        with closing(sqlite3.connect(f"file:{source_resolved}?mode=ro", uri=True, timeout=15)) as source_db:
            with closing(sqlite3.connect(temporary, timeout=15)) as target_db:
                source_db.backup(target_db, pages=256, sleep=0.05)
                integrity = target_db.execute("PRAGMA integrity_check").fetchone()
                if not integrity or integrity[0] != "ok":
                    raise RuntimeError("SQLite backup integrity check failed")
                tables = {row[0] for row in target_db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if not {"sessions", "players", "idempotency"}.issubset(tables):
                    raise RuntimeError("Backup is missing required SYNAPSE tables")
        with temporary.open("rb") as completed:
            os.fsync(completed.fileno())
        os.replace(temporary, destination)
        os.chmod(destination, 0o600)
        directory_fd = os.open(destination.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        temporary.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Create a consistent SQLite online backup of SYNAPSE")
    parser.add_argument("destination", type=Path)
    parser.add_argument("--source", type=Path, default=Path(os.getenv("DATABASE_PATH", "./data/synapse.sqlite3")))
    args = parser.parse_args()
    try:
        backup_database(args.source, args.destination)
    except (OSError, sqlite3.Error, RuntimeError, ValueError) as exc:
        print(f"backup failed: {type(exc).__name__}", file=sys.stderr)
        return 1
    print(f"backup created: {args.destination.name} ({args.destination.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
