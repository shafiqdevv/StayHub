# StayHub

A full-stack accommodation marketplace built with Django REST Framework and React.

StayHub is an independent accommodation booking platform designed to connect guests with individual hosts and professional accommodation businesses.

The initial launch market is France, with a long-term vision of international expansion.

## Project Status

**Project foundation and Accounts completed — marketplace development ongoing**

Completed:

- Django backend and React frontend scaffolding
- Development environment configuration
- Docker-based local infrastructure
- PostgreSQL and Redis integration
- Celery worker and scheduler configuration
- Backend health check
- Accounts implementation
- Successful application of the Accounts initial migration

Accommodation listings and subsequent marketplace features remain under development.

## Product Scope

StayHub is designed to support:

- Short-term and long-term accommodation stays
- Individual hosts and professional accommodation businesses
- Accommodation search and filtering
- Instant booking and booking requests
- Secure payment processing
- Host verification
- Reviews and ratings
- Guest-host messaging
- Notifications and customer support

These are planned product capabilities and are not yet fully implemented.

## Technology Stack

### Backend

- Python
- Django
- Django REST Framework
- PostgreSQL

### Frontend

- React
- TypeScript
- Vite

### Infrastructure and Background Processing

- Docker and Docker Compose
- Redis
- Celery
- Celery Beat

### Future AI Capabilities

- Large Language Models
- Retrieval-Augmented Generation (RAG)
- AI Agents
- Semantic search
- Intelligent recommendations

AI capabilities are planned for later development phases.

## Architecture

StayHub follows a production-oriented architecture designed for maintainability, scalability, and security.

### Backend Architecture

The backend follows a modular monolith approach using domain-oriented Django applications.

Key architectural principles include:

- Separation of business logic and API responsibilities
- Custom user model
- Service and selector patterns
- Role-based access control
- Object-level permissions
- Database transactions and constraints
- Background task processing
- Security-focused development
- Automated testing

### Frontend Architecture

The frontend follows a feature-based architecture intended to support modular and maintainable development.

## Repository Structure

```text
StayHub/
├── backend/          # Django backend
├── frontend/         # React frontend
├── docs/             # Project documentation
├── infrastructure/   # Docker and deployment configuration
├── scripts/          # Utility scripts
├── .github/          # GitHub workflows
├── .env.example      # Environment configuration template
└── .gitignore
```

## Getting Started

### Prerequisites

- Git
- Docker Desktop
- Docker Compose

### Clone the Repository

```bash
git clone https://github.com/shafiqdevv/StayHub.git
cd StayHub
```

### Configure Environment Variables

In Windows PowerShell:

```powershell
if (-not (Test-Path .env)) {
    Copy-Item .env.example .env
}
```

The `.env` file is ignored by Git and is for local development only. `.env.example` contains placeholders; do not use its values as production credentials. Production secrets must be provided through deployment-specific secret configuration and must never be committed.

### Start the Development Environment

```powershell
docker compose --env-file .env -f infrastructure/docker/compose.yaml up --build
```

### Local Services

| Service | Address |
|---|---|
| Frontend | http://localhost:5173 |
| Backend health check | http://localhost:8000/api/v1/health/ |

The development environment includes:

- Django
- React
- PostgreSQL
- Redis
- Celery Worker
- Celery Beat

The Compose setup starts PostgreSQL, Redis, Django, the React development server, a Celery worker, and Celery Beat. Host-run Django connects to Docker PostgreSQL at `localhost:5433`; Django and Celery running inside Compose connect to PostgreSQL at `db:5432`.

### Database Migrations

Docker Compose does not automatically apply database migrations. Accounts migration `0001_initial` and Listings migrations `0001_initial`, `0002_amenity_availabilityblock_listingaddress_and_more`, `0003_remove_amenity_amenities_slug_nonempty_and_more`, and `0004_listingphoto_listing_photos_storage_key_no_backslash` are applied through the Django migration command. Apply subsequent migrations using the backend service, as described in the backend documentation.

### Stop the Development Environment

Press `Ctrl+C`, then run:

```powershell
docker compose --env-file .env -f infrastructure/docker/compose.yaml down
```

The named PostgreSQL and Redis volumes are retained when Compose is stopped this way.

## Documentation

The project documentation is organized by domain:

- [Backend](backend/README.md)
- [Frontend](frontend/README.md)
- [Product](docs/product/)
- [Architecture](docs/architecture/)
- [API](docs/api/)
- [Database](docs/database/)
- [Security](docs/security/)
- [Testing](docs/testing/)
- [Deployment](docs/deployment/)
- [Architecture Decisions](docs/decisions/)
- [Infrastructure](infrastructure/)

Documentation is developed alongside the application.

## Development Roadmap

Completed:

- Project foundation
- Accounts and authentication

Under development:

- Accommodation listings
- Booking management
- Payments and payouts
- Host verification
- Reviews and ratings
- Messaging
- Notifications
- Customer support

Later direction:

- AI-powered capabilities

This roadmap distinguishes completed foundation work from marketplace features still under development and later capabilities.

## Security

StayHub is being developed with security as a core architectural requirement.

The project emphasizes:

- Environment-based configuration
- Secure authentication
- Authorization and access control
- Protection of sensitive data
- Database integrity
- Automated testing
- Production-oriented deployment practices

## Vision

The long-term goal of StayHub is to build a reliable, secure, and scalable accommodation marketplace while applying professional software engineering practices throughout the development lifecycle.
