# Birdcam Web

Self-hosted, ad-free web application (PWA) for viewing and recording a smart bird feeder camera on a Raspberry Pi.

## Features

- Live low-latency video and audio streaming via WebRTC (`go2rtc`)
- One-click snapshots and manual video recording
- Local rolling media storage with configurable disk quota
- Simple password-protected access for family and friends
- Demo mode for local development without a physical camera

## Tech Stack

- Python 3.12 + FastAPI + Jinja2
- `go2rtc` for RTSP-to-WebRTC streaming
- `uv` for dependency management
- Docker + GitHub Actions (CI/CD via Tailscale)

## Local Setup

1. Copy `.env.example` to `.env` and adjust the values:
   ```bash
   cp .env.example .env
   ```
2. Install dependencies:
   ```bash
   uv sync
   ```
3. Run linter and formatter checks:
   ```bash
   uvx ruff check .
   uvx ruff format --check .
   ```

## License

MIT
