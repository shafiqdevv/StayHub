# StayHub Backend

The backend is a Django and Django REST Framework modular monolith. It includes the initial project configuration, PostgreSQL settings, Redis/Celery wiring, the approved Django App packages, and the custom UUID-based User model with an automatically created profile.

The Accounts initial migration is generated but has not been applied. Other business-domain models and APIs beyond the versioned health check are not implemented.

## Local commands

From the repository root, install development dependencies and run checks:

```powershell
python -m venv backend\.venv
.\backend\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
.\backend\.venv\Scripts\python.exe -m ruff check backend
```

For host-run Django, configure `POSTGRES_HOST=localhost` and `POSTGRES_PORT=5433` to reach the Compose-published PostgreSQL port. Django running inside Compose uses `db:5432`. For the full development stack, follow the Docker Compose instructions in the root README.

Do not run `migrate` yet.
