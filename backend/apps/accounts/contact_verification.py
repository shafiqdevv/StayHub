import hashlib
import hmac
import json
import secrets
import string
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import transaction
from django.utils import timezone

from .models import (
    MAX_CONTACT_VERIFICATION_ATTEMPTS,
    ContactVerification,
    User,
    UserProfile,
)
from .normalization import normalize_email
from .validators import validate_e164_phone

CONTACT_VERIFICATION_LIFETIME = timedelta(minutes=10)
ISSUE_COOLDOWN = timedelta(seconds=60)
MAX_ISSUES_PER_HOUR = 5
OTP_LENGTH = 6


def _hmac_key():
    key = settings.CONTACT_VERIFICATION_HMAC_KEY
    if not isinstance(key, str) or len(key.encode("utf-8")) < 32:
        raise ImproperlyConfigured(
            "CONTACT_VERIFICATION_HMAC_KEY must contain at least 32 bytes."
        )
    return key.encode("utf-8")


def _current_contact_value(user, contact_type, using):
    if contact_type == ContactVerification.ContactType.EMAIL:
        return normalize_email(user.email)
    if contact_type == ContactVerification.ContactType.PHONE:
        value = (
            UserProfile.objects.using(using)
            .filter(user_id=user.pk)
            .values_list("phone_number", flat=True)
            .first()
        )
        if value:
            validate_e164_phone(value)
        return value
    raise ValidationError("Unsupported contact type.")


def _challenge_digest(key, user_id, contact_type, contact_value, otp):
    payload = json.dumps(
        [
            "stayhub-contact-verification-v1",
            str(user_id),
            contact_type,
            contact_value,
            otp,
        ],
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return hmac.new(key, payload, hashlib.sha256).digest()


def update_user_email(user, email):
    if user.pk is None or user._state.adding:
        raise ValidationError("A saved user is required.")

    normalized_email = normalize_email(email)
    using = user._state.db or "default"
    with transaction.atomic(using=using):
        locked_user = User.objects.using(using).select_for_update().get(pk=user.pk)
        normalized_email = User._meta.get_field("email").clean(
            normalized_email,
            locked_user,
        )
        locked_user.email = normalized_email
        locked_user.save(update_fields=("email", "updated_at"))
        return locked_user


def update_profile_phone(user, phone_number):
    if user.pk is None or user._state.adding:
        raise ValidationError("A saved user is required.")
    if phone_number:
        validate_e164_phone(phone_number)

    using = user._state.db or "default"
    with transaction.atomic(using=using):
        locked_user = User.objects.using(using).select_for_update().get(pk=user.pk)
        profile = (
            UserProfile.objects.using(using).select_for_update().get(user=locked_user)
        )
        profile.phone_number = phone_number or None
        profile.save(update_fields=("phone_number", "updated_at"))
        return profile


def issue_contact_verification(user, contact_type):
    if user.pk is None or user._state.adding:
        raise ValidationError("A saved user is required.")
    if contact_type not in ContactVerification.ContactType.values:
        raise ValidationError("Unsupported contact type.")

    key = _hmac_key()
    using = user._state.db or "default"
    with transaction.atomic(using=using):
        locked_user = User.objects.using(using).select_for_update().get(pk=user.pk)
        now = timezone.now()
        contact_value = _current_contact_value(locked_user, contact_type, using)
        if not contact_value:
            raise ValidationError("The user has no contact value of this type.")

        recent = ContactVerification.objects.using(using).filter(
            user_id=locked_user.pk,
            contact_type=contact_type,
            created_at__gte=now - timedelta(hours=1),
        )
        if recent.filter(created_at__gte=now - ISSUE_COOLDOWN).exists():
            raise ValidationError("A new challenge was issued too recently.")
        if recent.count() >= MAX_ISSUES_PER_HOUR:
            raise ValidationError("The challenge issuance limit was reached.")

        ContactVerification.objects.using(using).filter(
            user_id=locked_user.pk,
            contact_type=contact_type,
            verified_at__isnull=True,
            challenge_digest__isnull=False,
        ).update(challenge_digest=None)

        otp = "".join(secrets.choice(string.digits) for _ in range(OTP_LENGTH))
        verification = ContactVerification.objects.using(using).create(
            user=locked_user,
            contact_type=contact_type,
            challenge_digest=_challenge_digest(
                key,
                locked_user.pk,
                contact_type,
                contact_value,
                otp,
            ),
            expires_at=now + CONTACT_VERIFICATION_LIFETIME,
        )
        return verification.pk, otp


def verify_contact_verification(verification_id, submitted_otp):
    key = _hmac_key()
    using = "default"

    with transaction.atomic(using=using):
        reference = (
            ContactVerification.objects.using(using)
            .filter(pk=verification_id)
            .values("user_id")
            .first()
        )
        if reference is None:
            return False

        user = (
            User.objects.using(using).select_for_update().get(pk=reference["user_id"])
        )
        verification = (
            ContactVerification.objects.using(using)
            .select_for_update()
            .get(pk=verification_id)
        )
        now = timezone.now()

        if not verification.challenge_is_usable:
            if verification.challenge_digest is not None:
                verification.challenge_digest = None
                verification.save(update_fields=("challenge_digest",))
            return False

        contact_value = _current_contact_value(
            user,
            verification.contact_type,
            using,
        )
        if not contact_value:
            verification.challenge_digest = None
            verification.save(update_fields=("challenge_digest",))
            return False

        valid_format = (
            isinstance(submitted_otp, str)
            and len(submitted_otp) == OTP_LENGTH
            and submitted_otp.isascii()
            and submitted_otp.isdigit()
        )
        expected_digest = _challenge_digest(
            key,
            user.pk,
            verification.contact_type,
            contact_value,
            submitted_otp if valid_format else "",
        )
        matches = valid_format and hmac.compare_digest(
            verification.challenge_digest,
            expected_digest,
        )
        if not matches:
            verification.attempt_count += 1
            update_fields = ["attempt_count"]
            if verification.attempt_count >= MAX_CONTACT_VERIFICATION_ATTEMPTS:
                verification.challenge_digest = None
                update_fields.append("challenge_digest")
            verification.save(update_fields=update_fields)
            return False

        verification.verified_at = now
        verification.challenge_digest = None
        verification.save(update_fields=("verified_at", "challenge_digest"))
        return True
