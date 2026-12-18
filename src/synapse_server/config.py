from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class Settings:
    app_env: str
    database_path: str
    jwt_secret: str
    jwt_ttl_seconds: int
    cors_origins: tuple[str, ...]
    rate_limit_requests: int
    rate_limit_window_seconds: int
    refresh_ttl_seconds: int = 2_592_000
    database_url: str | None = None
    redis_url: str | None = None
    database_pool_size: int = 8
    database_max_overflow: int = 4

    @classmethod
    def from_env(cls) -> "Settings":
        app_env = os.getenv("APP_ENV", "development").strip().lower()
        configured_secret = os.getenv("JWT_SECRET", "").strip()
        if app_env == "production" and not configured_secret:
            raise RuntimeError("JWT_SECRET must be explicitly configured in production")
        secret = configured_secret or "local-development-only-secret-change-me-32chars"
        if app_env == "production" and len(secret.encode("utf-8")) < 48:
            raise RuntimeError("JWT_SECRET must contain at least 48 bytes in production")
        raw_origins = os.getenv("CORS_ORIGINS", "").strip()
        if app_env == "production" and not raw_origins:
            raise RuntimeError("CORS_ORIGINS must be explicitly configured in production")
        origin_source = raw_origins or "http://localhost:5173,http://localhost:3000"
        origins = tuple(origin.strip() for origin in origin_source.split(",") if origin.strip())
        if app_env == "production" and (not origins or "*" in origins):
            raise RuntimeError("Production CORS_ORIGINS must contain explicit origins and cannot include '*'")
        return cls(
            app_env=app_env,
            database_path=os.getenv("DATABASE_PATH", "./data/synapse.sqlite3"),
            jwt_secret=secret,
            jwt_ttl_seconds=max(300, int(os.getenv("JWT_TTL_SECONDS", "86400"))),
            cors_origins=origins,
            rate_limit_requests=max(1, int(os.getenv("RATE_LIMIT_REQUESTS", "60"))),
            rate_limit_window_seconds=max(1, int(os.getenv("RATE_LIMIT_WINDOW_SECONDS", "60"))),
            refresh_ttl_seconds=max(300, int(os.getenv("REFRESH_TTL_SECONDS", "2592000"))),
            database_url=os.getenv("DATABASE_URL", "").strip() or None,
            redis_url=os.getenv("REDIS_URL", "").strip() or None,
            database_pool_size=max(1, min(64, int(os.getenv("SQL_POOL_SIZE", "8")))),
            database_max_overflow=max(0, min(64, int(os.getenv("SQL_MAX_OVERFLOW", "4")))),
        )

    def ensure_database_directory(self) -> None:
        if self.database_url:
            return
        if self.database_path != ":memory:":
            Path(self.database_path).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
