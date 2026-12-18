from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from scripts import restore_postgres


class FakeResult:
    def __init__(self, value):
        self.value = value

    def fetchone(self):
        return (self.value,)

    def fetchall(self):
        return self.value


class FakeConnection:
    def __init__(self, *, user_tables=0, table_names=None, counts=None):
        self.user_tables = user_tables
        self.table_names = table_names or set(restore_postgres.REQUIRED_TABLES)
        self.counts = counts or {"sessions": 3, "players": 7, "idempotency": 12}
        self.queries = []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def rollback(self):
        return None

    def execute(self, query):
        self.queries.append(query)
        normalized = " ".join(query.split())
        if "information_schema.tables" in normalized and "current_schema()" not in normalized:
            return FakeResult(self.user_tables)
        if "information_schema.tables" in normalized and "current_schema()" in normalized:
            return FakeResult([(name,) for name in self.table_names])
        for table, count in self.counts.items():
            if f'FROM "{table}"' in query:
                return FakeResult(count)
        raise AssertionError(f"Unexpected SQL query: {query}")


def test_restore_refuses_non_empty_database_before_running_restore(tmp_path, monkeypatch):
    archive = tmp_path / "backup.dump"
    archive.write_bytes(b"PGDMPtest")
    fake = FakeConnection(user_tables=1)
    monkeypatch.setattr(restore_postgres, "_database_connection", lambda: fake)
    commands = []
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: commands.append(args[0]))
    monkeypatch.setenv("PGHOST", "db")
    monkeypatch.setenv("PGDATABASE", "synapse")
    monkeypatch.setenv("PGUSER", "synapse")
    monkeypatch.setenv("PGPASSWORD", "private-password")

    with pytest.raises(RuntimeError, match="not empty"):
        restore_postgres.restore_backup(archive)

    assert len(commands) == 1
    assert commands[0][0:2] == ["pg_restore", "--list"]
    assert "private-password" not in " ".join(commands[0])


def test_restore_uses_password_only_in_environment_and_verifies_counts(tmp_path, monkeypatch):
    archive = tmp_path / "backup.dump"
    archive.write_bytes(b"PGDMPtest")
    fake = FakeConnection()
    monkeypatch.setattr(restore_postgres, "_database_connection", lambda: fake)
    calls = []

    def fake_run(command, *, env, check, timeout, capture_output):
        calls.append((command, env.copy(), check, timeout, capture_output))
        return subprocess.CompletedProcess(command, 0, stdout=b"", stderr=b"")

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setenv("PGHOST", "db.internal")
    monkeypatch.setenv("PGPORT", "5432")
    monkeypatch.setenv("PGDATABASE", "synapse")
    monkeypatch.setenv("PGUSER", "synapse")
    monkeypatch.setenv("PGPASSWORD", "private-password")

    counts = restore_postgres.restore_backup(archive)

    assert counts == {"sessions": 3, "players": 7, "idempotency": 12}
    assert len(calls) == 2
    assert all(call[1]["PGPASSWORD"] == "private-password" for call in calls)
    assert all("private-password" not in " ".join(call[0]) for call in calls)
    assert "--single-transaction" in calls[1][0]
    assert "--exit-on-error" in calls[1][0]
