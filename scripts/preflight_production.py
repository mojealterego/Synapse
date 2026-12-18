from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

import yaml

ROOT = Path(__file__).resolve().parents[1]
DOMAIN = re.compile(r"^(?=.{1,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}$")


def validate(env: dict[str, str], root: Path = ROOT) -> list[str]:
    errors: list[str] = []
    if env.get("APP_ENV", "").lower() != "production":
        errors.append("APP_ENV must be production")
    try:
        retention_days = int(env.get("SESSION_RETENTION_DAYS", "30"))
        if not 7 <= retention_days <= 365:
            errors.append("SESSION_RETENTION_DAYS must be between 7 and 365")
    except (TypeError, ValueError):
        errors.append("SESSION_RETENTION_DAYS must be an integer")
    try:
        prune_interval = int(env.get("PRUNE_INTERVAL_SECONDS", "86400"))
        if prune_interval < 3600:
            errors.append("PRUNE_INTERVAL_SECONDS must be at least 3600")
    except (TypeError, ValueError):
        errors.append("PRUNE_INTERVAL_SECONDS must be an integer")
    for key, minimum in (("JWT_SECRET", 48), ("POSTGRES_PASSWORD", 32), ("REDIS_PASSWORD", 32)):
        value = env.get(key, "")
        if len(value.encode("utf-8")) < minimum or "replace" in value.lower():
            errors.append(f"{key} must be a non-placeholder value of at least {minimum} bytes")
        if not re.fullmatch(r"[A-Za-z0-9_-]+", value):
            errors.append(f"{key} must contain only URL-safe Base64 characters")

    domain = env.get("DOMAIN", "").strip().lower()
    if not DOMAIN.fullmatch(domain) or domain.endswith(".example") or "your-domain" in domain:
        errors.append("DOMAIN must be a real public DNS hostname")
    origins = [item.strip() for item in env.get("CORS_ORIGINS", "").split(",") if item.strip()]
    if not origins:
        errors.append("CORS_ORIGINS must contain at least one exact HTTPS origin")
    for origin in origins:
        parsed = urlsplit(origin)
        if parsed.scheme != "https" or not parsed.hostname or parsed.path not in ("", "/") or parsed.query or parsed.fragment or parsed.username or parsed.password or "*" in origin or parsed.hostname.endswith(".example"):
            errors.append("CORS_ORIGINS contains an invalid exact HTTPS origin")

    compose_path = root / "docker-compose.production.yml"
    if not compose_path.is_file():
        errors.append("docker-compose.production.yml is missing")
    else:
        raw = compose_path.read_text(encoding="utf-8")
        for fragment in (
            "image: postgres:16-alpine", "image: redis:7-alpine", "DATABASE_URL:", "REDIS_URL:",
            "--forwarded-allow-ips", "172.31.0.2", "service_healthy",
            "synapse-backup", "scripts.backup_postgres", "./backups:/var/backups/synapse",
        ):
            if fragment not in raw:
                errors.append(f"Production Compose is missing required configuration: {fragment}")
        try:
            parsed_compose = yaml.safe_load(raw)
            services = parsed_compose.get("services", {}) if isinstance(parsed_compose, dict) else {}
            for service_name in ("postgres", "redis", "synapse-api"):
                if "ports" in services.get(service_name, {}):
                    errors.append(f"{service_name} must not publish a host port")
            caddy_ports = set(services.get("caddy", {}).get("ports", []))
            if caddy_ports != {"80:80", "443:443", "443:443/udp"}:
                errors.append("Caddy must be the only public ingress on ports 80 and 443")
            command = services.get("synapse-api", {}).get("command", [])
            try:
                proxy_index = command.index("--forwarded-allow-ips")
                trusted_proxy = command[proxy_index + 1]
            except (ValueError, IndexError, TypeError):
                trusted_proxy = None
            if trusted_proxy != "172.31.0.2":
                errors.append("Uvicorn must trust forwarded headers only from Caddy address 172.31.0.2")
        except Exception as exc:
            errors.append(f"Production Compose YAML is invalid: {type(exc).__name__}")

    dockerfile = root / "Dockerfile"
    if not dockerfile.is_file() or "postgresql-client" not in dockerfile.read_text(encoding="utf-8"):
        errors.append("Dockerfile must install the PostgreSQL client")
    dockerignore = root / ".dockerignore"
    if not dockerignore.is_file():
        errors.append(".dockerignore is required")
    else:
        ignored = {line.strip() for line in dockerignore.read_text(encoding="utf-8").splitlines() if line.strip() and not line.lstrip().startswith("#")}
        required = {".env", ".env.*", "data/", "backups/", "migration/", "apps/", "*.sqlite3", "*.sqlite3-wal", "*.sqlite3-shm", "*.db", "*.dump"}
        for pattern in sorted(required - ignored):
            errors.append(f".dockerignore must exclude: {pattern}")
    caddy = root / "deploy" / "Caddyfile"
    if not caddy.is_file() or "{$DOMAIN}" not in caddy.read_text(encoding="utf-8") or "reverse_proxy synapse-api:8000" not in caddy.read_text(encoding="utf-8"):
        errors.append("Caddyfile must route the configured domain to SYNAPSE API")
    return errors


def read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate production configuration without printing secrets")
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    args = parser.parse_args()
    env = read_env_file(args.env_file)
    env.update(dict(os.environ))
    errors = validate(env)
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print("SYNAPSE production preflight PASS (secrets not printed)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
