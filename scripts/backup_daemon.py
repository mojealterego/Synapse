from __future__ import annotations

import logging
import os
import signal
import threading
from datetime import datetime, timezone
from pathlib import Path

from scripts.backup_sqlite import backup_database

logger = logging.getLogger("synapse.backup")


def prune_old_backups(directory: Path, retention_days: int, *, now: datetime | None = None) -> int:
    if retention_days < 1:
        raise ValueError("retention_days must be at least one")
    cutoff = (now or datetime.now(timezone.utc)).timestamp() - retention_days * 86400
    removed = 0
    for candidate in directory.glob("synapse-*.sqlite3"):
        if candidate.is_file() and not candidate.is_symlink() and candidate.stat().st_mtime < cutoff:
            candidate.unlink()
            removed += 1
    return removed


def run_backup_cycle(database: Path, directory: Path, retention_days: int) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    destination = directory / f"synapse-{stamp}.sqlite3"
    backup_database(database, destination)
    removed = prune_old_backups(directory, retention_days)
    logger.info("backup_completed file=%s bytes=%s pruned=%s", destination.name, destination.stat().st_size, removed)
    return destination


def run_daemon(database: Path, directory: Path, interval_seconds: int, retention_days: int) -> None:
    if interval_seconds < 3600:
        raise ValueError("BACKUP_INTERVAL_SECONDS must be at least 3600")
    if retention_days < 1 or retention_days > 365:
        raise ValueError("BACKUP_RETENTION_DAYS must be between 1 and 365")
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    while not stop.is_set():
        try:
            run_backup_cycle(database, directory, retention_days)
            wait_seconds = interval_seconds
        except Exception as exc:
            logger.error("backup_failed error_type=%s", type(exc).__name__)
            wait_seconds = min(900, interval_seconds)
        stop.wait(wait_seconds)


def main() -> int:
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    run_daemon(
        Path(os.getenv("DATABASE_PATH", "/var/lib/synapse/synapse.sqlite3")),
        Path(os.getenv("BACKUP_DIRECTORY", "/var/backups/synapse")),
        int(os.getenv("BACKUP_INTERVAL_SECONDS", "86400")),
        int(os.getenv("BACKUP_RETENTION_DAYS", "14")),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
