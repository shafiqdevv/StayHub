import os

import environ
from django.core.exceptions import ImproperlyConfigured

from .base import *

env = environ.Env()

required_environment = (
    "DJANGO_SECRET_KEY",
    "DJANGO_ALLOWED_HOSTS",
    "POSTGRES_DB",
    "POSTGRES_USER",
    "POSTGRES_PASSWORD",
    "POSTGRES_HOST",
    "REDIS_URL",
    "CELERY_BROKER_URL",
    "CONTACT_VERIFICATION_HMAC_KEY",
)
missing_environment = [
    name for name in required_environment if not os.environ.get(name)
]
if missing_environment:
    raise ImproperlyConfigured(
        "Missing required production environment variables: "
        + ", ".join(missing_environment)
    )

contact_verification_key = os.environ["CONTACT_VERIFICATION_HMAC_KEY"]
if len(contact_verification_key.encode("utf-8")) < 32:
    raise ImproperlyConfigured(
        "CONTACT_VERIFICATION_HMAC_KEY must contain at least 32 bytes."
    )

SECRET_KEY = os.environ["DJANGO_SECRET_KEY"]
DEBUG = False
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS")
if not ALLOWED_HOSTS:
    raise ImproperlyConfigured("DJANGO_ALLOWED_HOSTS must not be empty.")

CSRF_TRUSTED_ORIGINS = env.list("DJANGO_CSRF_TRUSTED_ORIGINS", default=[])
SECURE_SSL_REDIRECT = env.bool("DJANGO_SECURE_SSL_REDIRECT", default=True)
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
SECURE_HSTS_SECONDS = env.int("DJANGO_HSTS_SECONDS", default=0)

if env.bool("DJANGO_TRUST_PROXY_HEADERS", default=False):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
