# StayHub

A modern accommodation booking marketplace.

StayHub's initial launch market is France. It is an accommodation booking marketplace connecting guests with individual hosts and professional accommodation businesses, with a long-term direction of international expansion into other countries.

## Project status

This repository contains the initial project structure. Application functionality has not yet been implemented.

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

The application components and development setup have not been created yet. See the backend and frontend README files for their intended scope.

Environment variable names are listed in [`.env.example`](.env.example). Supply local values in an untracked `.env` file when implementation work defines how they are used. Never put real credentials in `.env.example`.
