FROM python:3.12-slim

LABEL org.opencontainers.image.title="Psycursis" \
      org.opencontainers.image.version="8.5.2" \
      org.opencontainers.image.source="https://github.com/Zero-State-LLC/Psycursis" \
      org.opencontainers.image.licenses="Apache-2.0"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends chromium ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml setup.py VERSION README.md LICENSE server.json ./
COPY src ./src
COPY examples ./examples

RUN pip install --no-cache-dir .

EXPOSE 8790

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8790/health', timeout=3)" || exit 1

CMD ["psycursis", "--backend", "mock", "--transport", "http", "--host", "0.0.0.0", "--port", "8790"]
