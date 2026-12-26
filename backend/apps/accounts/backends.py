import logging

from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend

from .normalization import normalize_email

logger = logging.getLogger(__name__)


class CaseInsensitiveEmailBackend(ModelBackend):
    def authenticate(self, request, username=None, password=None, **kwargs):
        user_model = get_user_model()
        if username is None:
            username = kwargs.get(user_model.USERNAME_FIELD)
        if not isinstance(username, str) or password is None:
            return None

        email = normalize_email(username)
        try:
            user = user_model._default_manager.get(email__iexact=email)
        except user_model.DoesNotExist:
            user_model().set_password(password)
            return None
        except user_model.MultipleObjectsReturned:
            logger.error("Case-insensitive email lookup matched multiple users.")
            return None

        if user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None
