# Build from `personal_Astro` root so `scripts/` + `pandit_app/` are bundled cleanly:
#   docker build -f Dockerfile -t ecliptiq-api .
# Run with a persistent volume for `/data` (SQLite DB + backups + ephemeris baselines):
#   docker run -p 8899:8899 -v ecliptiq_data:/data --env-file pandit_app/backend/.env ecliptiq-api
FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends build-essential && rm -rf /var/lib/apt/lists/*
WORKDIR /wheels
COPY pandit_app/backend/requirements.txt .
RUN pip wheel --no-cache-dir --wheel-dir /wheels -r requirements.txt

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    ECLIPTIQ_DATA_DIR=/data \
    PORT=8899

RUN useradd --create-home --shell /bin/bash ecliptiq && mkdir -p /data && chown -R ecliptiq:ecliptiq /data
COPY --from=builder /wheels /wheels
RUN pip install --no-cache-dir /wheels/*.whl && rm -rf /wheels

WORKDIR /app
COPY scripts /app/scripts
COPY pandit_app/backend /app/pandit_app/backend
COPY pandit_app/mobile/www /app/pandit_app/mobile/www
RUN chown -R ecliptiq:ecliptiq /app

USER ecliptiq
WORKDIR /app/pandit_app/backend
VOLUME ["/data"]
EXPOSE 8899

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8899/healthz', timeout=3)" || exit 1

CMD ["sh", "-c", "uvicorn app:app --host 0.0.0.0 --port ${PORT:-8899}"]

