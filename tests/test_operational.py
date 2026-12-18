from __future__ import annotations

import os
import sqlite3
import subprocess
from pathlib import Path

import pytest

from scripts.backup_daemon import prune_old_backups
from scripts.backup_postgres import create_backup
from scripts.backup_sqlite import backup_database
from scripts.migrate_sqlite_to_postgres import migrate_sqlite_to_database
from scripts.prune_expired_sessions import prune_expired_sessions
from scripts.preflight_production import validate
from synapse_server.errors import NotFound
from synapse_server.repository import SQLiteRepository
from synapse_server.service import SynapseService


def test_sqlite_online_backup_is_consistent_and_private(tmp_path):
    live = tmp_path / "live.sqlite3"
    backup = tmp_path / "backup.sqlite3"
    repo = SQLiteRepository(str(live))
    service = SynapseService(repo, jwt_secret="test-secret-which-is-long-enough-for-jwt", jwt_ttl_seconds=3600)
    session = service.create_session("Host", "HARMONY")
    service.join_session(session["room_code"], "Guest")

    backup_database(live, backup)

    with sqlite3.connect(backup) as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM players").fetchone()[0] == 2
    assert backup.stat().st_mode & 0o777 == 0o600


def test_sqlite_backup_never_overwrites_existing_destination(tmp_path):
    live = tmp_path / "live.sqlite3"
    destination = tmp_path / "backup.sqlite3"
    repo = SQLiteRepository(str(live))
    repo.create_session("s1", "ROOM0001", {"players": []}, {"id": "p1", "display_name": "Host"}, "hash", 1)
    destination.write_bytes(b"existing backup")
    with pytest.raises(FileExistsError):
        backup_database(live, destination)
    assert destination.read_bytes() == b"existing backup"


def test_backup_retention_removes_only_expired_synapse_named_files(tmp_path):
    old_file = tmp_path / "synapse-20260101.sqlite3"
    keep_file = tmp_path / "other.sqlite3"
    old_file.write_bytes(b"old")
    keep_file.write_bytes(b"keep")
    os.utime(old_file, (1, 1))
    removed = prune_old_backups(tmp_path, 14)
    assert removed == 1
    assert not old_file.exists()
    assert keep_file.exists()


def test_postgres_backup_is_verified_atomic_and_keeps_password_out_of_args(tmp_path, monkeypatch):
    commands = []

    def fake_run(args, *, env, check, timeout, capture_output):
        commands.append((list(args), env["PGPASSWORD"]))
        if args[0] == "pg_dump":
            output = Path(args[args.index("--file") + 1])
            output.write_bytes(b"PGDMP" + b"test archive content")
        else:
            assert args[0] == "pg_restore" and "--list" in args
        return subprocess.CompletedProcess(args, 0, stdout=b"", stderr=b"")

    monkeypatch.setattr(subprocess, "run", fake_run)
    result = create_backup(
        tmp_path, host="postgres", port=5432, database="synapse",
        user="synapse", password="do-not-log-this-secret",
    )
    assert result.is_file()
    assert result.read_bytes().startswith(b"PGDMP")
    assert result.stat().st_mode & 0o777 == 0o600
    assert all("do-not-log-this-secret" not in " ".join(args) for args, _ in commands)
    assert all(password == "do-not-log-this-secret" for _, password in commands)
    assert len(commands) == 2


def test_sqlite_to_sqlalchemy_migration_imports_all_rows_transactionally(tmp_path):
    source = tmp_path / "source.sqlite3"
    target = tmp_path / "target.sqlite3"
    repo = SQLiteRepository(str(source))
    service = SynapseService(repo, jwt_secret="test-secret-which-is-long-enough-for-jwt", jwt_ttl_seconds=3600)
    host = service.create_session("Host", "HARMONY")
    guest = service.join_session(host["room_code"], "Guest")
    service.command(
        session_id=host["session_id"],
        player={"id": host["player_id"], "display_name": "Host", "role": "HOST"},
        command_id="migration-command-0001",
        expected_version=guest["version"],
        command_type="ADD_NODE",
        payload={},
    )

    counts = migrate_sqlite_to_database(source, f"sqlite:///{target}")

    assert counts == {"sessions": 1, "players": 2, "idempotency": 1}
    with sqlite3.connect(target) as db:
        assert db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM players").fetchone()[0] == 2
        assert db.execute("SELECT COUNT(*) FROM idempotency").fetchone()[0] == 1
    with sqlite3.connect(source) as db:
        assert db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 1


def test_production_preflight_rejects_missing_secrets_without_exposing_values(tmp_path):
    errors = validate({}, root=tmp_path)
    assert any("JWT_SECRET" in error for error in errors)
    assert any("POSTGRES_PASSWORD" in error for error in errors)
    assert any("REDIS_PASSWORD" in error for error in errors)


def test_production_preflight_accepts_valid_configuration_tree(tmp_path):
    import shutil

    root = Path(__file__).resolve().parents[1]
    for path in (
        "docker-compose.production.yml",
        "Dockerfile",
        ".dockerignore",
        "deploy/Caddyfile",
        "apps/web/index.html",
        "apps/web/app.js",
    ):
        destination = tmp_path / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / path, destination)
    env = {
        "APP_ENV": "production",
        "JWT_SECRET": "j" * 64,
        "POSTGRES_PASSWORD": "p" * 48,
        "REDIS_PASSWORD": "r" * 48,
        "DOMAIN": "api.synapse-test.invalid",
        "CORS_ORIGINS": "https://app.synapse-test.invalid",
    }
    assert validate(env, root=tmp_path) == []


def test_sqlalchemy_repository_upgrades_legacy_tables_before_creating_indexes(tmp_path):
    from sqlalchemy import create_engine, text, inspect
    from synapse_server.sqlalchemy_repository import SQLAlchemyRepository

    database = tmp_path / "legacy.sqlite3"
    engine = create_engine(f"sqlite:///{database}")
    with engine.begin() as connection:
        connection.execute(text("""
            CREATE TABLE sessions (
                id VARCHAR(64) PRIMARY KEY,
                room_code VARCHAR(16) NOT NULL UNIQUE,
                version INTEGER NOT NULL,
                state_json TEXT NOT NULL,
                created_at BIGINT NOT NULL,
                updated_at BIGINT NOT NULL
            )
        """))
        connection.execute(text("""
            CREATE TABLE players (
                id VARCHAR(64) PRIMARY KEY,
                session_id VARCHAR(64) NOT NULL REFERENCES sessions(id),
                display_name VARCHAR(32) NOT NULL,
                role VARCHAR(16) NOT NULL,
                token_hash VARCHAR(128) NOT NULL,
                joined_at BIGINT NOT NULL,
                UNIQUE(session_id, display_name)
            )
        """))
        connection.execute(text("""
            CREATE TABLE idempotency (
                session_id VARCHAR(64) NOT NULL,
                player_id VARCHAR(64) NOT NULL,
                command_id VARCHAR(128) NOT NULL,
                response_json TEXT NOT NULL,
                created_at BIGINT NOT NULL,
                PRIMARY KEY(session_id, player_id, command_id)
            )
        """))
    engine.dispose()

    repository = SQLAlchemyRepository(f"sqlite:///{database}")
    try:
        with repository.connection() as connection:
            player_columns = {column["name"] for column in inspect(connection).get_columns("players")}
            receipt_columns = {column["name"] for column in inspect(connection).get_columns("idempotency")}
            indexes = {index["name"] for index in inspect(connection).get_indexes("players")}
        assert {"refresh_hash", "refresh_expires_at"}.issubset(player_columns)
        assert "request_hash" in receipt_columns
        assert "idx_players_refresh" in indexes
    finally:
        repository.close()


def test_sqlalchemy_repository_leave_removes_player_and_private_projection(tmp_path):
    from synapse_server.sqlalchemy_repository import SQLAlchemyRepository

    database = tmp_path / "leave-sqlalchemy.sqlite3"
    repository = SQLAlchemyRepository(f"sqlite:///{database}")
    service = SynapseService(
        repository,
        jwt_secret="test-secret-which-is-long-enough-for-jwt",
        jwt_ttl_seconds=3600,
    )
    try:
        host = service.create_session("Host", "HARMONY")
        guest = service.join_session(host["room_code"], "Guest")
        result = service.leave_session(host["session_id"], guest["player_id"])
        stored = repository.get_session_by_id(host["session_id"])

        assert result["version"] == guest["version"] + 1
        assert [player["id"] for player in stored["state"]["players"]] == [host["player_id"]]
        assert guest["player_id"] not in stored["state"]["private_fragments"]
        assert stored["state"]["selected_player"] == 0
        assert "private_fragments" not in result["state"]
    finally:
        repository.close()


def test_session_retention_removes_expired_session_and_cascades_children(tmp_path):
    now = 2_000_000_000
    database = tmp_path / "retention.sqlite3"
    repository = SQLiteRepository(str(database))
    service = SynapseService(
        repository,
        jwt_secret="test-secret-which-is-long-enough-for-jwt",
        jwt_ttl_seconds=3600,
    )
    old_session = service.create_session("OldHost", "HARMONY")
    service.join_session(old_session["room_code"], "OldGuest")
    old_player = {"id": old_session["player_id"], "display_name": "OldHost", "role": "HOST"}
    service.command(
        session_id=old_session["session_id"],
        player=old_player,
        command_id="retention-old-command-01",
        expected_version=2,
        command_type="ADD_NODE",
        payload={},
    )
    fresh_session = service.create_session("FreshHost", "SURGE")

    with repository.transaction() as db:
        db.execute(
            "UPDATE sessions SET updated_at=? WHERE id=?",
            (now - 31 * 86400, old_session["session_id"]),
        )
        db.execute(
            "UPDATE sessions SET updated_at=? WHERE id=?",
            (now - 2 * 86400, fresh_session["session_id"]),
        )

    deleted = prune_expired_sessions(repository, retention_days=30, now_epoch=now)

    assert deleted == 1
    with pytest.raises(NotFound):
        repository.get_session_by_id(old_session["session_id"])
    assert repository.get_session_by_id(fresh_session["session_id"])["id"] == fresh_session["session_id"]
    with repository.connection() as db:
        assert db.execute("SELECT COUNT(*) FROM players WHERE session_id=?", (old_session["session_id"],)).fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM idempotency WHERE session_id=?", (old_session["session_id"],)).fetchone()[0] == 0


def test_session_retention_rejects_unsafe_retention_period(tmp_path):
    repository = SQLiteRepository(str(tmp_path / "retention-invalid.sqlite3"))
    with pytest.raises(ValueError):
        prune_expired_sessions(repository, retention_days=1, now_epoch=2_000_000_000)
    with pytest.raises(ValueError):
        prune_expired_sessions(repository, retention_days=900, now_epoch=2_000_000_000)


def test_production_preflight_rejects_too_short_session_retention(tmp_path):
    import shutil

    root = Path(__file__).resolve().parents[1]
    for path in ("docker-compose.production.yml", "Dockerfile", ".dockerignore", "deploy/Caddyfile", "apps/web/index.html", "apps/web/app.js"):
        destination = tmp_path / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / path, destination)
    env = {
        "APP_ENV": "production",
        "JWT_SECRET": "j" * 64,
        "POSTGRES_PASSWORD": "p" * 48,
        "REDIS_PASSWORD": "r" * 48,
        "DOMAIN": "game.synapse-test.invalid",
        "CORS_ORIGINS": "https://game.synapse-test.invalid,https://localhost",
        "SESSION_RETENTION_DAYS": "1",
        "PRUNE_INTERVAL_SECONDS": "3600",
    }
    errors = validate(env, root=tmp_path)
    assert any("SESSION_RETENTION_DAYS" in error for error in errors)
