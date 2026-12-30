from collections.abc import Mapping

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import UserRole

from .exceptions import (
    InvalidListingState,
    ListingAuthorizationError,
    ListingNotFound,
    ListingValidationError,
    ListingVerificationRequired,
)
from .models import (
    Listing,
    ListingAddress,
    ListingPhoto,
    ListingRules,
    ListingStatus,
    ListingStatusHistory,
)
from .validators import (
    ADDRESS_EDITABLE_FIELDS,
    LISTING_EDITABLE_FIELDS,
    PHOTO_EDITABLE_FIELDS,
    RULES_EDITABLE_FIELDS,
    validate_fields,
    validate_instance,
    validate_publication_completeness,
)
from .verification import (
    VerificationResult,
    check_host_and_listing_verification,
)


def _database_for(actor):
    if actor is None or not getattr(actor, "is_authenticated", False):
        raise ListingAuthorizationError("An authenticated actor is required.")
    if actor.pk is None or actor._state.adding:
        raise ListingAuthorizationError("A saved actor is required.")
    return actor._state.db or "default"


def _require_host_role(actor, using):
    role = (
        UserRole.objects.using(using)
        .select_for_update()
        .filter(user_id=actor.pk, role=UserRole.Role.HOST)
        .first()
    )
    if role is None:
        raise ListingAuthorizationError("The user must have the host role.")


def _require_staff_permission(actor, permission, using):
    user_model = get_user_model()
    try:
        current_actor = user_model._default_manager.using(using).get(pk=actor.pk)
    except user_model.DoesNotExist as error:
        raise ListingAuthorizationError(
            "The staff actor no longer exists."
        ) from error
    if not current_actor.is_staff or not current_actor.has_perm(permission):
        raise ListingAuthorizationError(
            "The actor lacks the required Listings staff permission."
        )


def _locked_listing(listing_id, using):
    try:
        return Listing.objects.using(using).select_for_update().get(pk=listing_id)
    except Listing.DoesNotExist as error:
        raise ListingNotFound("Listing does not exist.") from error


def _locked_owner_listing(actor, listing_id, using):
    listing = _locked_listing(listing_id, using)
    _require_host_role(actor, using)
    if listing.host_id != actor.pk:
        raise ListingAuthorizationError("The actor does not own this listing.")
    if listing.archived_at is not None:
        raise InvalidListingState("Archived listings cannot be changed.")
    if listing.status not in (ListingStatus.DRAFT, ListingStatus.REJECTED):
        raise InvalidListingState(
            "Only draft or rejected listings may be changed by the host."
        )
    return listing


def _clean_reason(reason, required):
    if reason is None:
        normalized = None
    elif not isinstance(reason, str):
        raise ListingValidationError({"reason": ["A text reason is required."]})
    else:
        normalized = reason.strip() or None

    if required and normalized is None:
        raise ListingValidationError(
            {"reason": ["A nonempty reason is required."]}
        )
    return normalized


def _append_history(
    listing,
    actor,
    action,
    previous_status,
    new_status,
    reason,
    using,
):
    return ListingStatusHistory.objects.using(using).create(
        listing=listing,
        actor=actor,
        action=action,
        previous_status=previous_status,
        new_status=new_status,
        reason=reason,
    )


def _transition(listing, actor, action, new_status, reason, using):
    previous_status = listing.status
    listing.status = new_status
    listing.save(update_fields=("status", "updated_at"), using=using)
    _append_history(
        listing,
        actor,
        action,
        previous_status,
        new_status,
        reason,
        using,
    )
    return listing


def create_draft_listing(actor, fields=None):
    using = _database_for(actor)
    data = {} if fields is None else fields
    if not isinstance(data, Mapping):
        raise ListingValidationError(
            {"__all__": ["Listing fields must be supplied as a mapping."]}
        )
    unknown_fields = set(data) - LISTING_EDITABLE_FIELDS
    if unknown_fields:
        raise ListingValidationError(
            {
                str(field): ["This field cannot be set through this service."]
                for field in sorted(unknown_fields, key=str)
            }
        )

    with transaction.atomic(using=using):
        _require_host_role(actor, using)
        listing = Listing(host_id=actor.pk, **dict(data))
        validate_instance(listing)
        listing.save(using=using)
        _append_history(
            listing,
            actor,
            ListingStatusHistory.Action.CREATED,
            None,
            listing.status,
            None,
            using,
        )
        return listing


def update_listing(actor, listing_id, changes):
    using = _database_for(actor)
    fields = validate_fields(changes, LISTING_EDITABLE_FIELDS)
    with transaction.atomic(using=using):
        listing = _locked_owner_listing(actor, listing_id, using)
        for field, value in fields.items():
            setattr(listing, field, value)
        validate_instance(listing)
        listing.save(update_fields=tuple(fields) + ("updated_at",), using=using)
        return listing


def update_listing_address(actor, listing_id, changes):
    using = _database_for(actor)
    fields = validate_fields(changes, ADDRESS_EDITABLE_FIELDS)
    with transaction.atomic(using=using):
        listing = _locked_owner_listing(actor, listing_id, using)
        address, _ = ListingAddress.objects.using(using).get_or_create(
            listing=listing
        )
        address = (
            ListingAddress.objects.using(using)
            .select_for_update()
            .get(pk=address.pk)
        )
        for field, value in fields.items():
            setattr(address, field, value)
        validate_instance(address)
        address.save(update_fields=tuple(fields) + ("updated_at",), using=using)
        return address


def update_listing_rules(actor, listing_id, changes):
    using = _database_for(actor)
    fields = validate_fields(changes, RULES_EDITABLE_FIELDS)
    with transaction.atomic(using=using):
        listing = _locked_owner_listing(actor, listing_id, using)
        rules, _ = ListingRules.objects.using(using).get_or_create(listing=listing)
        rules = (
            ListingRules.objects.using(using).select_for_update().get(pk=rules.pk)
        )
        for field, value in fields.items():
            setattr(rules, field, value)
        validate_instance(rules)
        rules.save(update_fields=tuple(fields) + ("updated_at",), using=using)
        return rules


def _clear_other_cover_photos(listing, except_photo_id, using):
    covers = (
        ListingPhoto.objects.using(using)
        .select_for_update()
        .filter(listing=listing, is_cover=True)
        .order_by("pk")
    )
    if except_photo_id is not None:
        covers = covers.exclude(pk=except_photo_id)
    for photo in covers:
        photo.is_cover = False
        photo.save(update_fields=("is_cover", "updated_at"), using=using)


def add_listing_photo(actor, listing_id, fields):
    using = _database_for(actor)
    values = validate_fields(fields, PHOTO_EDITABLE_FIELDS)
    with transaction.atomic(using=using):
        listing = _locked_owner_listing(actor, listing_id, using)
        if values.get("is_cover"):
            _clear_other_cover_photos(listing, None, using)
        photo = ListingPhoto(listing=listing, **values)
        validate_instance(photo)
        photo.save(using=using)
        return photo


def update_listing_photo(actor, listing_id, photo_id, changes):
    using = _database_for(actor)
    fields = validate_fields(changes, PHOTO_EDITABLE_FIELDS)
    with transaction.atomic(using=using):
        listing = _locked_owner_listing(actor, listing_id, using)
        try:
            photo = (
                ListingPhoto.objects.using(using)
                .select_for_update()
                .get(pk=photo_id, listing=listing)
            )
        except ListingPhoto.DoesNotExist as error:
            raise ListingNotFound("Listing photo does not exist.") from error
        if fields.get("is_cover") is True:
            _clear_other_cover_photos(listing, photo.pk, using)
        for field, value in fields.items():
            setattr(photo, field, value)
        validate_instance(photo)
        photo.save(update_fields=tuple(fields) + ("updated_at",), using=using)
        return photo


def remove_listing_photo(actor, listing_id, photo_id):
    using = _database_for(actor)
    with transaction.atomic(using=using):
        listing = _locked_owner_listing(actor, listing_id, using)
        try:
            photo = (
                ListingPhoto.objects.using(using)
                .select_for_update()
                .get(pk=photo_id, listing=listing)
            )
        except ListingPhoto.DoesNotExist as error:
            raise ListingNotFound("Listing photo does not exist.") from error
        photo.delete(using=using)


def submit_listing_for_review(actor, listing_id):
    using = _database_for(actor)
    with transaction.atomic(using=using):
        listing = _locked_owner_listing(actor, listing_id, using)
        validate_publication_completeness(listing)
        return _transition(
            listing,
            actor,
            ListingStatusHistory.Action.SUBMITTED,
            ListingStatus.PENDING_REVIEW,
            None,
            using,
        )


def _moderation_snapshot(actor, listing_id, expected_status, permission, using):
    with transaction.atomic(using=using):
        _require_staff_permission(actor, permission, using)
        listing = _locked_listing(listing_id, using)
        if listing.archived_at is not None or listing.status != expected_status:
            raise InvalidListingState("The listing is not in the required state.")
        return listing.host_id


def _verified_staff_transition(
    actor,
    listing_id,
    expected_status,
    new_status,
    action,
    permission,
    using,
):
    host_id = _moderation_snapshot(
        actor,
        listing_id,
        expected_status,
        permission,
        using,
    )
    result = check_host_and_listing_verification(host_id, listing_id)
    if not isinstance(result, VerificationResult) or (
        result.identity_verified is not True
        or result.authority_verified is not True
    ):
        raise ListingVerificationRequired(
            "Host identity and listing authority must both be verified."
        )

    with transaction.atomic(using=using):
        _require_staff_permission(actor, permission, using)
        listing = _locked_listing(listing_id, using)
        if (
            listing.archived_at is not None
            or listing.status != expected_status
            or listing.host_id != host_id
        ):
            raise InvalidListingState("The listing is not in the required state.")
        return _transition(listing, actor, action, new_status, None, using)


def approve_listing(actor, listing_id):
    using = _database_for(actor)
    return _verified_staff_transition(
        actor,
        listing_id,
        ListingStatus.PENDING_REVIEW,
        ListingStatus.APPROVED,
        ListingStatusHistory.Action.APPROVED,
        "listings.moderate_listing",
        using,
    )


def reject_listing(actor, listing_id, reason):
    using = _database_for(actor)
    normalized_reason = _clean_reason(reason, required=True)
    with transaction.atomic(using=using):
        _require_staff_permission(
            actor,
            "listings.moderate_listing",
            using,
        )
        listing = _locked_listing(listing_id, using)
        if listing.archived_at is not None or listing.status != ListingStatus.PENDING_REVIEW:
            raise InvalidListingState("Only pending listings may be rejected.")
        return _transition(
            listing,
            actor,
            ListingStatusHistory.Action.REJECTED,
            ListingStatus.REJECTED,
            normalized_reason,
            using,
        )


def suspend_listing(actor, listing_id, reason):
    using = _database_for(actor)
    normalized_reason = _clean_reason(reason, required=True)
    with transaction.atomic(using=using):
        _require_staff_permission(
            actor,
            "listings.suspend_listing",
            using,
        )
        listing = _locked_listing(listing_id, using)
        if listing.archived_at is not None or listing.status != ListingStatus.APPROVED:
            raise InvalidListingState("Only approved listings may be suspended.")
        return _transition(
            listing,
            actor,
            ListingStatusHistory.Action.SUSPENDED,
            ListingStatus.SUSPENDED,
            normalized_reason,
            using,
        )


def reinstate_listing(actor, listing_id):
    using = _database_for(actor)
    return _verified_staff_transition(
        actor,
        listing_id,
        ListingStatus.SUSPENDED,
        ListingStatus.APPROVED,
        ListingStatusHistory.Action.REINSTATED,
        "listings.suspend_listing",
        using,
    )


def archive_listing(actor, listing_id, reason=None):
    using = _database_for(actor)
    normalized_reason = _clean_reason(reason, required=False)
    with transaction.atomic(using=using):
        listing = _locked_owner_listing(actor, listing_id, using)
        previous_status = listing.status
        listing.archived_at = timezone.now()
        listing.save(update_fields=("archived_at", "updated_at"), using=using)
        _append_history(
            listing,
            actor,
            ListingStatusHistory.Action.ARCHIVED,
            previous_status,
            previous_status,
            normalized_reason,
            using,
        )
        return listing
