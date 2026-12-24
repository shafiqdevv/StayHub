# StayHub Backend

The backend is a Django and Django REST Framework modular monolith. It includes the initial project configuration, PostgreSQL settings, Redis/Celery wiring, the approved Django App packages, and the custom UUID-based User model.

No business-domain models beyond the custom User, APIs beyond the versioned health check, or database migrations have been implemented.

## Local commands

From the repository root, install development dependencies and run checks:

```powershell
python -m venv backend\.venv
.\backend\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
.\backend\.venv\Scripts\python.exe -m ruff check backend
```

For the full development stack, follow the Docker Compose instructions in the root README.

Do not run `migrate` until the initial schema and migration plan are reviewed.
