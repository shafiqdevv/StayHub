# StayHub Backend

The backend is a Django and Django REST Framework modular monolith. It includes the initial project configuration, PostgreSQL settings, Redis/Celery wiring, the approved Django App packages, and the custom UUID-based User model with an automatically created profile.

The Accounts migration `0001_initial` has been applied to the development database. The Listings migrations `0001_initial`, `0002_amenity_availabilityblock_listingaddress_and_more`, `0003_remove_amenity_amenities_slug_nonempty_and_more`, and `0004_listingphoto_listing_photos_storage_key_no_backslash` are implemented and applied; no Listings APIs or services are implemented.

## Local commands

From the repository root, install development dependencies and run checks:

```powershell
python -m venv backend\.venv
.\backend\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
.\backend\.venv\Scripts\python.exe -m ruff check backend
```

For host-run Django against Docker Compose, configure `POSTGRES_HOST=localhost` and `POSTGRES_PORT=5433`, where `5433` is the host-published port. Django running inside Compose uses `POSTGRES_HOST=db` and `POSTGRES_PORT=5432`. A host-side local PostgreSQL installation may instead use `POSTGRES_PORT=5432`. Never commit passwords or environment secrets.
