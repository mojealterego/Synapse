from __future__ import annotations

import argparse
import logging
import os
import signal
import threading
import time
from pathlib import Path

from synapse_server.repository import SQLiteRepository
from synapse_server.sqlalchemy_repository import SQLAlchemyRepository

LOGGER = logging.getLogger("synapse.retention")
SECONDS_PER_DAY = 86_400


def prune_expired_sessions(repository, *, retention_days: int, now_epoch: int | None = None) -> int:
    if not 7 <= retention_days <= 365:
        raise ValueError("SESSION_RETENTION_DAYS must be between 7 and 365")
    current = int(now_epoch if now_epoch is not None else time.time())
    cutoff = current - retention_days * SECONDS_PER_DAY
    return repository.prune_expired_sessions(cutoff)


def build_repository():
    database_url = os.getenv("DATABASE_URL", "").strip()
    if database_url:
        return SQLAlchemyRepository(
            database_url,
            pool_size=int(os.getenv("SQL_POOL_SIZE", "2")),
            max_overflow=int(os.getenv("SQL_MAX_OVERFLOW", "1")),
        )
    return SQLiteRepository(os.getenv("DATABASE_PATH", "/var/lib/synapse/synapse.sqlite3"))


def run_loop(*, retention_days: int, interval_seconds: int) -> None:
    if interval_seconds < 3600:
        raise ValueError("PRUNE_INTERVAL_SECONDS must be at least 3600")
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    repository = build_repository()
    wait_seconds = interval_seconds
    try:
        while not stop.is_set():
            try:
                deleted = prune_expired_sessions(repository, retention_days=retention_days)
                LOGGER.info("session_retention_completed deleted=%d retention_days=%d", deleted, retention_days)
                wait_seconds = interval_seconds
            except Exception as exc:
                LOGGER.error("session_retention_failed error_type=%s", type(exc).__name__)
                wait_seconds = min(900, interval_seconds)
            stop.wait(wait_seconds)
    finally:
        close = getattr(repository, "close", None)
        if callable(close):
            close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Delete SYNAPSE sessions inactive beyond the configured retention period")
    parser.add_argument("--once", action="store_true", help="Run once and exit")
    args = parser.parse_args()
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    retention_days = int(os.getenv("SESSION_RETENTION_DAYS", "30"))
    interval_seconds = int(os.getenv("PRUNE_INTERVAL_SECONDS", str(SECONDS_PER_DAY)))
    if args.once:
        repository = build_repository()
        try:
            deleted = prune_expired_sessions(repository, retention_days=retention_days)
        finally:
            close = getattr(repository, "close", None)
            if callable(close):
                close()
        print(f"SYNAPSE session retention completed: deleted={deleted}")
        return 0
    run_loop(retention_days=retention_days, interval_seconds=interval_seconds)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
