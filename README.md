<div align="center">
  <img src="src/birdcam_web/static/icon.png" alt="Birdcam Logo" width="128" height="128" style="border-radius: 24px;" />
  <h1>Birdcam Web</h1>
  <p>
    <strong>Self-hosted, ad-free PWA for watching and recording a smart bird feeder camera on a Raspberry Pi.</strong>
  </p>

  <p>
    <img src="https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white" alt="Python 3.12" />
    <img src="https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white" alt="FastAPI" />
    <img src="https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white" alt="Docker" />
    <img src="https://img.shields.io/badge/Code%20Style-Ruff-D7FF64?logo=ruff&logoColor=black" alt="Ruff" />
    <img src="https://img.shields.io/badge/License-MIT-22c55e" alt="MIT License" />
  </p>
</div>

---

## Features

- **Single-Port Live Streaming** — Low-latency video and audio via embedded `go2rtc` using MSE over WebSocket (`/api/ws`), compatible with all modern browsers and HTTPS reverse proxies (including Tailscale Funnel and Cloudflare Tunnel).
- **Smart Audio Autoplay** — Attempts playback with audio and automatically unlocks sound on the first user interaction when browsers enforce autoplay policies.
- **Snapshots & Manual Recording** — Capture instant JPEG snapshots and record MP4 clips directly from the live stream with a real-time recording timer.
- **Rolling Media Storage** — Built-in media gallery with modal viewer, download/delete actions, live disk usage bar, and automatic FIFO cleanup when the configured storage quota (`MAX_STORAGE_GB`) is reached.
- **Responsive PWA & Localization** — Mobile-first dark UI installable to the home screen on iOS/Android, with built-in **English (`EN`)** and **Russian (`RU`)** language switching.
- **Family-Friendly Auth** — Lightweight HMAC-signed cookie authentication (`30-day` session) with a shared password and show/hide password toggle.
- **Built-in Demo Mode** — Generates a synthetic live video and audio stream via `ffmpeg` so you can develop and test everything without a physical camera.

## Tech Stack

| Layer | Technology |
| :--- | :--- |
| **Backend** | Python 3.12, FastAPI, Jinja2, Uvicorn, Pydantic Settings |
| **Streaming & Recording** | `go2rtc` (embedded binary), `ffmpeg` |
| **Frontend** | Vanilla JS (MSE over WebSocket), responsive CSS, PWA Manifest |
| **Packaging & Tooling** | `uv`, Docker (multi-arch `amd64` / `arm64`), Ruff |
| **Deployment** | Docker Compose, GitHub Actions CI/CD, Tailscale Funnel |

## Quick Start

### Option 1: Docker (Recommended)

1. Clone the repository and configure environment variables:
   ```bash
   git clone [https://github.com/](https://github.com/)<your-username>/birdcam-web.git
   cd birdcam-web
   cp .env.example .env
   ```
2. Generate a secure `SECRET_KEY` and set your `APP_PASSWORD` in `.env`:
   ```bash
   python3 -c "import secrets; print(secrets.token_hex(32))"
   ```
3. Build and run the container:
   ```bash
   docker build -t birdcam-web .
   docker run -d \
     --name birdcam-web \
     --restart unless-stopped \
     -p 8000:8000 \
     --env-file .env \
     -v "$(pwd)/data:/app/data" \
     birdcam-web
   ```
4. Open `http://127.0.0.1:8000` in your browser.

### Option 2: Local Development (without Docker)

Requires Python 3.12+ and [`uv`](https://docs.astral.sh/uv/).

```bash
cp .env.example .env
uv sync
uv run uvicorn birdcam_web.main:app --reload
```

Run linter and formatter checks:
```bash
uvx ruff check . && uvx ruff format --check .
```

## Configuration

All settings are loaded from `.env` or container environment variables:

| Variable | Default | Description |
| :--- | :--- | :--- |
| `APP_PASSWORD` | `birdcam123` | Shared password required to sign in to the web interface |
| `SECRET_KEY` | *(dev default)* | Random secret string used to sign session cookies (change in production) |
| `CAMERA_MODE` | `demo` | `demo` for a synthetic test stream, or `rtsp` for a real IP camera |
| `CAMERA_RTSP_URL` | `""` | Local RTSP stream URL (required when `CAMERA_MODE=rtsp`) |
| `GO2RTC_URL` | `http://127.0.0.1:1984` | Internal `go2rtc` API endpoint |
| `DATA_DIR` | `data` | Directory where snapshots and recordings are stored |
| `MAX_STORAGE_GB` | `10` | Maximum rolling storage quota in GB before oldest files are pruned |
| `DEFAULT_LANG` | `en` | Default UI language (`en` or `ru`); users can switch anytime in the UI |
| `TZ` | `UTC` | Container timezone (e.g. `Europe/Minsk`) |

## Deployment on Raspberry Pi + Tailscale Funnel

Add the service to your `docker-compose.yml`:

```yaml
services:
  birdcam-web:
    build: ./birdcam-web
    container_name: birdcam-web
    restart: unless-stopped
    mem_limit: 512m
    env_file: ./birdcam-web/.env
    ports:
      - "127.0.0.1:8000:8000"
    volumes:
      - ./birdcam-web/data:/app/data
```

Start the container and expose it over HTTPS with [Tailscale Funnel](https://tailscale.com/kb/1223/funnel):

```bash
docker compose up -d --build birdcam-web
sudo tailscale funnel --bg 8000
```

Your family and friends can now access the stream securely from anywhere at `https://<your-device>.<your-tailnet>.ts.net/` without installing Tailscale.

## Project Structure

```text
birdcam-web/
├── .github/workflows/deploy.yml   # Ruff checks & auto-deploy via Tailscale
├── src/birdcam_web/
│   ├── main.py                    # FastAPI routes & WebSocket stream proxy
│   ├── auth.py                    # HMAC cookie session authentication
│   ├── camera.py                  # go2rtc integration, snapshots & recording
│   ├── storage.py                 # Media manager & rolling 10 GB quota
│   ├── config.py                  # Pydantic settings
│   ├── i18n.py                    # EN / RU translations
│   ├── static/                    # CSS, JS (MSE player), PWA manifest & icon
│   └── templates/                 # Jinja2 HTML templates (index, login)
├── Dockerfile                     # Multi-arch image with uv, ffmpeg & go2rtc
├── entrypoint.sh                  # Generates go2rtc config & starts services
└── pyproject.toml
```

## License

This project is licensed under the [MIT License](LICENSE).
