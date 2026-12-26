from .base import *

DATABASES["default"]["PORT"] = env("POSTGRES_PORT", default="5433")

DEBUG = False
SECRET_KEY = "test-only-secret-key"
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
    },
}
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
