FROM python:3.12-slim

LABEL org.opencontainers.image.title="Scryer Sentinel" \
      org.opencontainers.image.name="scryer-sentinel" \
      org.opencontainers.image.description="Dockerized poller that cleans stalled Scryer torrents and identical-content import blocks" \
      org.opencontainers.image.source="https://github.com/Blase-Hades/scryer-sentinel"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    STATE_PATH=/config/state.json \
    DRY_RUN=true

RUN apt-get update \
    && apt-get install -y --no-install-recommends gosu \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 1000 cleaner \
    && useradd --uid 1000 --gid 1000 --home-dir /app --shell /usr/sbin/nologin cleaner \
    && mkdir -p /config /app \
    && chown -R cleaner:cleaner /config /app

WORKDIR /app

COPY requirements.txt pyproject.toml README.md ./
COPY scryer_sentinel ./scryer_sentinel
COPY docker/entrypoint.sh /entrypoint.sh

RUN pip install --no-cache-dir -r requirements.txt \
    && pip install --no-cache-dir . \
    && chmod 755 /entrypoint.sh

VOLUME ["/config"]

ENTRYPOINT ["/entrypoint.sh"]
CMD ["scryer-sentinel"]
