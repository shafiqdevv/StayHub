# StayHub

A modern accommodation booking marketplace.

StayHub's initial launch market is France. It is an accommodation booking marketplace connecting guests with individual hosts and professional accommodation businesses, with a long-term direction of international expansion into other countries.

## Project status

This repository contains the initial runnable project foundation. The backend and frontend service shells, development configuration, and health check are in place; marketplace functionality has not yet been implemented.

## Technology direction

- **Backend:** Python, Django, Django REST Framework, and PostgreSQL
- **Frontend:** React
- **Caching and messaging:** Redis
- **Background tasks:** Celery
- **Infrastructure:** Docker
- **Future capabilities:** AI, LLMs, retrieval-augmented generation (RAG), and AI agents

The backend is intended to follow a modular monolith architecture, with a feature-based architecture on the frontend.

## Repository layout

- [`backend/`](backend/README.md) — backend project entry point and documentation
- [`frontend/`](frontend/README.md) — frontend project entry point and documentation
- [`docs/`](docs/) — product, architecture, API, database, security, testing, deployment, and decision documentation
- [`infrastructure/`](infrastructure/) — infrastructure and deployment-related assets
- [`scripts/`](scripts/) — project utility scripts
- [`.github/workflows/`](.github/workflows/) — reserved for future GitHub workflows

## Getting started

Requirements: Docker Desktop with Docker Compose, Git, and a copy of the environment template.

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
docker compose --env-file .env -f infrastructure/docker/compose.yaml up --build
```

The frontend is available at `http://localhost:5173/`; the backend health check is at `http://localhost:8000/api/v1/health/`. The Compose setup starts PostgreSQL, Redis, Django, the React dev server, a Celery worker, and Celery Beat. It does not run database migrations. Host-run Django uses `localhost:5433`; Django and Celery inside Compose use `db:5432`.

Stop the stack with `Ctrl+C`, then run `docker compose --env-file .env -f infrastructure/docker/compose.yaml down`. Named database and Redis data volumes are retained.

The `.env` file is local and ignored by Git. `.env.example` contains development placeholders only; replace them for local use and never use its values as production credentials. Production settings require explicit secrets and deployment-specific configuration.

See [backend/README.md](backend/README.md) and [frontend/README.md](frontend/README.md) for component-specific commands. The backend and frontend are scaffolds only; there are no booking, payment, or other marketplace features yet.
