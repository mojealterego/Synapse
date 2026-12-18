FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    APP_ENV=production

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates postgresql-client \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
COPY scripts ./scripts
RUN pip install --no-cache-dir . \
    && useradd --system --uid 10001 --create-home synapse \
    && mkdir -p /var/lib/synapse /var/backups/synapse \
    && chown -R synapse:synapse /var/lib/synapse /var/backups/synapse /app

USER synapse
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/ready', timeout=2).read()" || exit 1

CMD ["uvicorn", "synapse_server.api:app", "--host", "0.0.0.0", "--port", "8000"]
