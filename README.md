# StayHub

A full-stack accommodation marketplace built with Django REST Framework and React.

StayHub is an independent accommodation booking platform designed to connect guests with individual hosts and professional accommodation businesses.

The initial launch market is France, with a long-term vision of international expansion.

## Project Status

**In active development — Foundation phase**

The initial runnable project foundation is in place, including:

- Django backend and React frontend scaffolding
- Development environment configuration
- Docker-based local infrastructure
- PostgreSQL and Redis integration
- Celery worker and scheduler configuration
- Backend health check

Core marketplace functionality is still under development.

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

The `.env` file is ignored by Git and should never contain production credentials.

### Start the Development Environment

```bash
docker compose -f infrastructure/docker/compose.yaml up --build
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

### Database Migrations

The Docker Compose startup does not automatically apply database migrations.

After the database is running, apply the migrations using the backend service.

Refer to the backend documentation for component-specific commands.

### Stop the Development Environment

Press `Ctrl+C`, then run:

```bash
docker compose -f infrastructure/docker/compose.yaml down
```

Named database and Redis volumes are retained unless explicitly removed.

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

The planned development areas include:

- Project foundation
- Accounts and authentication
- Accommodation listings
- Booking management
- Payments and payouts
- Host verification
- Reviews and ratings
- Messaging
- Notifications
- Customer support
- AI-powered capabilities

This roadmap describes the intended development direction rather than completed features.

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
