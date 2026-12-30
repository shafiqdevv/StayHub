from decimal import Decimal

from django.core.exceptions import ValidationError

from .exceptions import ListingValidationError
from .models import (
    ListingAddress,
    ListingRules,
)

SUPPORTED_PUBLICATION_CURRENCIES = frozenset({"EUR"})

LISTING_EDITABLE_FIELDS = frozenset(
    {
        "title",
        "description",
        "accommodation_type",
        "booking_mode",
        "max_guests",
        "bedrooms",
        "beds",
        "bathrooms",
        "nightly_price",
        "currency",
        "cancellation_policy",
    }
)
ADDRESS_EDITABLE_FIELDS = frozenset(
    {
        "country",
        "city",
        "postal_code",
        "street_address",
        "latitude",
        "longitude",
    }
)
RULES_EDITABLE_FIELDS = frozenset(
    {
        "check_in_time",
        "check_out_time",
        "min_nights",
        "max_nights",
        "pets_allowed",
        "smoking_allowed",
        "events_allowed",
        "children_allowed",
        "infants_allowed",
        "additional_rules",
    }
)
PHOTO_EDITABLE_FIELDS = frozenset(
    {
        "storage_key",
        "caption",
        "display_order",
        "is_cover",
        "mime_type",
        "byte_size",
        "width",
        "height",
    }
)


def _errors_from_validation(error):
    if hasattr(error, "message_dict"):
        return {
            field: [str(message) for message in messages]
            for field, messages in error.message_dict.items()
        }
    return {"__all__": [str(message) for message in error.messages]}


def validate_fields(data, allowed_fields):
    if not hasattr(data, "items"):
        raise ListingValidationError(
            {"__all__": ["Changes must be supplied as a mapping."]}
        )
    unknown_fields = set(data) - allowed_fields
    if unknown_fields:
        raise ListingValidationError(
            {
                str(field): ["This field cannot be changed through this service."]
                for field in sorted(unknown_fields, key=str)
            }
        )
    if not data:
        raise ListingValidationError(
            {"__all__": ["At least one field change is required."]}
        )
    return dict(data)


def validate_instance(instance):
    try:
        instance.full_clean()
    except ValidationError as error:
        raise ListingValidationError(_errors_from_validation(error)) from error


def validate_publication_completeness(listing):
    errors = {}
    required_fields = (
        "title",
        "description",
        "accommodation_type",
        "booking_mode",
        "max_guests",
        "bedrooms",
        "beds",
        "bathrooms",
        "nightly_price",
        "currency",
        "cancellation_policy",
    )
    for field in required_fields:
        value = getattr(listing, field)
        if value is None or (isinstance(value, str) and not value.strip()):
            errors[field] = ["This field is required before submission."]
    if (
        listing.currency is not None
        and listing.currency not in SUPPORTED_PUBLICATION_CURRENCIES
    ):
        errors["currency"] = [
            "This currency is not supported for publication."
        ]

    try:
        validate_instance(listing)
    except ListingValidationError as error:
        errors.update(error.errors)
    if (
        isinstance(listing.nightly_price, Decimal)
        and listing.nightly_price.is_finite()
        and listing.nightly_price <= 0
    ):
        errors["nightly_price"] = [
            "Nightly price must be greater than zero before submission."
        ]

    try:
        address = listing.address
    except ListingAddress.DoesNotExist:
        errors["address"] = ["An address is required before submission."]
    else:
        for field in ("country", "city", "postal_code", "street_address"):
            value = getattr(address, field)
            if value is None or (isinstance(value, str) and not value.strip()):
                errors[f"address.{field}"] = [
                    "This field is required before submission."
                ]
        try:
            validate_instance(address)
        except ListingValidationError as error:
            errors.update(
                {f"address.{field}": messages for field, messages in error.errors.items()}
            )

    try:
        rules = listing.rules
    except ListingRules.DoesNotExist:
        errors["rules"] = ["Listing rules are required before submission."]
    else:
        try:
            validate_instance(rules)
        except ListingValidationError as error:
            errors.update(
                {f"rules.{field}": messages for field, messages in error.errors.items()}
            )

    photos = list(listing.photos.all().order_by("pk"))
    if len(photos) < 5:
        errors["photos"] = ["At least five photos are required before submission."]
    if sum(photo.is_cover for photo in photos) != 1:
        errors["photos.cover"] = ["Exactly one cover photo is required."]
    for photo in photos:
        try:
            validate_instance(photo)
        except ListingValidationError as error:
            errors.update(
                {
                    f"photos.{photo.pk}.{field}": messages
                    for field, messages in error.errors.items()
                }
            )

    if errors:
        raise ListingValidationError(errors)
