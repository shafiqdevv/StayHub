from urllib.parse import urlsplit

from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator

validate_e164_phone = RegexValidator(
    regex=r"\A\+[1-9][0-9]{0,14}\Z",
    message="Enter a valid E.164 phone number.",
)


def validate_object_storage_key(value):
    if not value:
        raise ValidationError("An object-storage key cannot be empty.")

    try:
        parsed = urlsplit(value)
    except ValueError as error:
        raise ValidationError(
            "Store a valid relative object-storage key.",
        ) from error
    if parsed.scheme or parsed.netloc:
        raise ValidationError("Store a relative object-storage key, not a URL.")
    if value.startswith(("/", "\\")):
        raise ValidationError("An object-storage key must be relative.")

    path_segments = value.replace("\\", "/").split("/")
    if any(segment in {".", ".."} for segment in path_segments):
        raise ValidationError("Object-storage keys cannot contain dot segments.")
