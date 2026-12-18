from __future__ import annotations

import argparse
import logging
import os
import re
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

LOGGER = logging.getLogger("synapse.postgres_backup")
BACKUP_NAME = re.compile(r"^synapse-pg-\d{8}T\d{6}\.\d{6}Z\.dump$")


def create_backup(
    directory: Path, *, host: str, port: int, database: str, user: str,
    password: str, retention_days: int = 14,
) -> Path:
    if not all((host, database, user, password)):
        raise ValueError("PostgreSQL backup connection settings must all be configured")
    if not 1 <= port <= 65535:
        raise ValueError("PostgreSQL port is outside the valid range")
    if not 1 <= retention_days <= 365:
        raise ValueError("Backup retention must be between 1 and 365 days")
    directory = directory.expanduser().resolve()
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("Backup target must be a real directory")
    os.chmod(directory, 0o700)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    final_path = directory / f"synapse-pg-{timestamp}.dump"
    fd, temp_name = tempfile.mkstemp(prefix=".synapse-pg-", suffix=".tmp", dir=directory)
    os.close(fd)
    temp_path = Path(temp_name)
    os.chmod(temp_path, 0o600)
    environment = os.environ.copy()
    environment["PGPASSWORD"] = password
    environment["PGCONNECT_TIMEOUT"] = "5"
    base_args = [
        "pg_dump", "--format=custom", "--no-owner", "--no-acl",
        "--host", host, "--port", str(port), "--username", user, "--dbname", database,
    ]
    try:
        subprocess.run(base_args + ["--file", str(temp_path)], env=environment, check=True, timeout=3600, capture_output=True)
        with temp_path.open("rb") as handle:
            if handle.read(5) != b"PGDMP":
                raise RuntimeError("pg_dump output does not have a valid custom archive signature")
            os.fsync(handle.fileno())
        subprocess.run(["pg_restore", "--list", str(temp_path)], env=environment, check=True, timeout=60, capture_output=True)
        os.link(temp_path, final_path)
        temp_path.unlink()
        directory_fd = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise
    cutoff = time.time() - retention_days * 86400
    deleted = 0
    for candidate in directory.iterdir():
        if not BACKUP_NAME.fullmatch(candidate.name) or candidate.is_symlink() or not candidate.is_file():
            continue
        try:
            if candidate.stat().st_mtime < cutoff and candidate != final_path:
                candidate.unlink()
                deleted += 1
        except FileNotFoundError:
            continue
    if deleted:
        directory_fd = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    LOGGER.info("postgres_backup_completed file=%s retention_deleted=%d", final_path.name, deleted)
    return final_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Create verified, atomic PostgreSQL backups for SYNAPSE")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    directory = Path(os.getenv("BACKUP_DIRECTORY", "/var/backups/synapse"))
    interval = max(300, int(os.getenv("BACKUP_INTERVAL_SECONDS", "86400")))
    retention = max(1, min(365, int(os.getenv("BACKUP_RETENTION_DAYS", "14"))))
    options = {
        "host": os.getenv("PGHOST", "postgres"),
        "port": int(os.getenv("PGPORT", "5432")),
        "database": os.getenv("PGDATABASE", "synapse"),
        "user": os.getenv("PGUSER", "synapse"),
        "password": os.getenv("PGPASSWORD", ""),
        "retention_days": retention,
    }
    while True:
        try:
            create_backup(directory, **options)
        except Exception as exc:
            LOGGER.error("postgres_backup_failed error_type=%s", type(exc).__name__)
            if args.once:
                return 1
        if args.once:
            return 0
        time.sleep(interval)


if __name__ == "__main__":
    raise SystemExit(main())
