from pathlib import Path

import environ

environ.Env.read_env(Path(__file__).resolve().parents[3] / ".env")

from .base import *

DATABASES["default"]["PORT"] = env("POSTGRES_PORT", default="5433")

DEBUG = env.bool("DJANGO_DEBUG", default=True)
SECRET_KEY = env("DJANGO_SECRET_KEY", default="") or (
    "development-only-insecure-key-do-not-deploy"
)
ALLOWED_HOSTS = env.list(
    "DJANGO_ALLOWED_HOSTS",
    default=["localhost", "127.0.0.1", "backend", "testserver"],
)
CSRF_TRUSTED_ORIGINS = env.list(
    "DJANGO_CSRF_TRUSTED_ORIGINS",
    default=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
)
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
