# syntax=docker/dockerfile:1.7
FROM node:22-alpine AS ui
WORKDIR /source/web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.12-slim-bookworm AS runtime
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    CANDLECAST_MARKET_DIR=/var/lib/candlecast/data \
    CANDLECAST_MODELS_DIR=/var/lib/candlecast/models \
    CANDLECAST_BACKUP_DIR=/var/backups/candlecast \
    CANDLECAST_BROKER_FILE=/var/lib/candlecast/secrets/broker.json \
    CANDLECAST_CLOUD_FILE=/var/lib/candlecast/secrets/cloud.json

RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 --shell /usr/sbin/nologin candlecast

WORKDIR /opt/candlecast
COPY requirements.lock ./
RUN python -m pip install --no-cache-dir -r requirements.lock
COPY app/ ./app/
COPY lessons/ ./lessons/
COPY models/ ./seed-models/
COPY --from=ui /source/web/dist ./web/dist/
COPY deploy/entrypoint.sh /usr/local/bin/candlecast-entrypoint
RUN chmod 755 /usr/local/bin/candlecast-entrypoint \
    && mkdir -p /var/lib/candlecast/data /var/lib/candlecast/models /var/lib/candlecast/secrets /var/backups/candlecast \
    && chown -R candlecast:candlecast /var/lib/candlecast /var/backups/candlecast /opt/candlecast

USER candlecast
EXPOSE 8000
ENTRYPOINT ["/usr/local/bin/candlecast-entrypoint"]
CMD ["python", "-m", "uvicorn", "app.server:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--proxy-headers", "--forwarded-allow-ips=*"]
HEALTHCHECK --interval=30s --timeout=5s --start-period=90s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3).read()"]
