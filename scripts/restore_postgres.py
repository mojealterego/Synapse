from __future__ import annotations

import argparse
import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

LOGGER = logging.getLogger("synapse.restore")
REQUIRED_TABLES = ("sessions", "players", "idempotency")


def _database_connection():
    import psycopg

    required = ("PGHOST", "PGDATABASE", "PGUSER", "PGPASSWORD")
    missing = [key for key in required if not os.getenv(key)]
    if missing:
        raise ValueError("Missing PostgreSQL environment variables: " + ", ".join(missing))
    return psycopg.connect(
        host=os.environ["PGHOST"],
        port=int(os.getenv("PGPORT", "5432")),
        dbname=os.environ["PGDATABASE"],
        user=os.environ["PGUSER"],
        password=os.environ["PGPASSWORD"],
        connect_timeout=5,
        application_name="synapse-restore",
    )


def _table_counts(connection: Any) -> dict[str, int]:
    counts: dict[str, int] = {}
    for table in REQUIRED_TABLES:
        row = connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()
        counts[table] = int(row[0])
    return counts


def _user_table_count(connection: Any) -> int:
    row = connection.execute(
        """
        SELECT COUNT(*)
        FROM information_schema.tables
        WHERE table_schema NOT IN ('pg_catalog', 'information_schema')
          AND table_type = 'BASE TABLE'
        """
    ).fetchone()
    return int(row[0])


def restore_backup(archive: Path) -> dict[str, int]:
    archive = archive.expanduser().resolve(strict=True)
    if not archive.is_file() or archive.is_symlink():
        raise ValueError("Restore archive must be a regular, non-symlink file")

    host = os.environ.get("PGHOST", "postgres")
    port = int(os.getenv("PGPORT", "5432"))
    database = os.environ.get("PGDATABASE", "synapse")
    user = os.environ.get("PGUSER", "synapse")
    password = os.environ.get("PGPASSWORD", "")
    if not password:
        raise ValueError("PGPASSWORD must be configured through the environment")
    if not 1 <= port <= 65535:
        raise ValueError("PGPORT is outside the valid range")

    environment = os.environ.copy()
    environment["PGCONNECT_TIMEOUT"] = "5"

    subprocess.run(
        ["pg_restore", "--list", str(archive)],
        env=environment,
        check=True,
        timeout=120,
        capture_output=True,
    )

    with _database_connection() as connection:
        if _user_table_count(connection) != 0:
            raise RuntimeError("Restore target is not empty; create a fresh database and retry")
        connection.rollback()

    command = [
        "pg_restore",
        "--no-owner",
        "--no-acl",
        "--single-transaction",
        "--exit-on-error",
        "--host", host,
        "--port", str(port),
        "--username", user,
        "--dbname", database,
        str(archive),
    ]
    # PGPASSWORD is passed only through the child process environment.
    subprocess.run(
        command,
        env=environment,
        check=True,
        timeout=3600,
        capture_output=True,
    )

    with _database_connection() as connection:
        table_names = {
            row[0]
            for row in connection.execute(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = current_schema()
                  AND table_type = 'BASE TABLE'
                """
            ).fetchall()
        }
        missing = set(REQUIRED_TABLES) - table_names
        if missing:
            raise RuntimeError("Restored database is missing required tables: " + ", ".join(sorted(missing)))
        counts = _table_counts(connection)

    LOGGER.info(
        "postgres_restore_verified sessions=%d players=%d idempotency=%d",
        counts["sessions"], counts["players"], counts["idempotency"],
    )
    return counts


def main() -> int:
    parser = argparse.ArgumentParser(description="Restore a SYNAPSE PostgreSQL custom-format backup to an empty database")
    parser.add_argument("archive", type=Path)
    parser.add_argument("--confirm", action="store_true")
    args = parser.parse_args()
    if not args.confirm:
        parser.error("Refusing to restore without explicit --confirm. The target database must be empty.")
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    try:
        counts = restore_backup(args.archive)
    except Exception as exc:
        LOGGER.error("postgres_restore_failed error_type=%s", type(exc).__name__)
        return 1
    print("SYNAPSE restore verified: " + ", ".join(f"{key}={value}" for key, value in counts.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
