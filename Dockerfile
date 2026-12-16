FROM python:3.12-slim-bookworm

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg curl ca-certificates fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

ARG TARGETARCH
RUN case "${TARGETARCH}" in \
      amd64) GO2RTC_BIN="go2rtc_linux_amd64" ;; \
      arm64) GO2RTC_BIN="go2rtc_linux_arm64" ;; \
      *) echo "Unsupported architecture: ${TARGETARCH}" && exit 1 ;; \
    esac && \
    curl -fsSL "https://github.com/AlexxIT/go2rtc/releases/latest/download/${GO2RTC_BIN}" -o /usr/local/bin/go2rtc && \
    chmod +x /usr/local/bin/go2rtc

WORKDIR /app

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1

COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src ./src
COPY entrypoint.sh ./entrypoint.sh
RUN chmod +x /app/entrypoint.sh && uv sync --frozen --no-dev

ENV PATH="/app/.venv/bin:$PATH"

EXPOSE 8000 8555/tcp 8555/udp

ENTRYPOINT ["/app/entrypoint.sh"]
