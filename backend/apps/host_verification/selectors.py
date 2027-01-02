from django.db.models import Exists, OuterRef
from django.utils import timezone

from apps.accounts.models import ContactVerification, User, UserRole
from apps.host_verification.models import (
    BusinessVerification,
    CaseStatus,
    CheckStatus,
    HostKind,
    HostVerificationCase,
    IdentityVerificationCheck,
    ListingAuthorizationCheck,
)
from apps.listings.models import Listing


def get_host_verification_cases(*, host):
    """Return all verification cases belonging to a host."""
    return HostVerificationCase.objects.filter(
        host=host
    ).order_by("-created_at")


def get_current_verification_case(*, host):
    """Return the host's current verification case, if one exists."""
    return (
        HostVerificationCase.objects.filter(
            host=host,
            status__in=[
                CaseStatus.DRAFT,
                CaseStatus.SUBMITTED,
                CaseStatus.IN_REVIEW,
                CaseStatus.ACTION_REQUIRED,
                CaseStatus.VERIFIED,
            ],
        )
        .order_by("-created_at")
        .first()
    )


def get_verification_case(*, case_id):
    """Return a verification case by its ID."""
    return HostVerificationCase.objects.filter(id=case_id).first()


def is_listing_verification_valid(*, host_id, listing_id, at=None):
    """
    Return whether a host currently satisfies all verification requirements
    for the specified listing.

    This selector is read-only and never acquires row locks.
    """
    at = at or timezone.now()

    host_is_active = User.objects.filter(
        id=host_id,
        is_active=True,
    ).exists()

    if not host_is_active:
        return False

    host_has_role = UserRole.objects.filter(
        user_id=host_id,
        role=UserRole.Role.HOST,
    ).exists()

    if not host_has_role:
        return False

    listing_belongs_to_host = Listing.objects.filter(
        id=listing_id,
        host_id=host_id,
        archived_at__isnull=True,
    ).exists()

    if not listing_belongs_to_host:
        return False

    email_verified = ContactVerification.objects.filter(
        user_id=host_id,
        contact_type="email",
        verified_at__isnull=False,
    ).exists()

    if not email_verified:
        return False

    phone_verified = ContactVerification.objects.filter(
        user_id=host_id,
        contact_type="phone",
        verified_at__isnull=False,
    ).exists()

    if not phone_verified:
        return False

    valid_identity = IdentityVerificationCheck.objects.filter(
        case_id=OuterRef("pk"),
        status=CheckStatus.VERIFIED,
        valid_until__gt=at,
    )

    valid_business = BusinessVerification.objects.filter(
        case_id=OuterRef("pk"),
        business_subject_key=OuterRef("business_subject_key"),
        status=CheckStatus.VERIFIED,
        valid_until__gt=at,
    )

    valid_authority = ListingAuthorizationCheck.objects.filter(
        case_id=OuterRef("pk"),
        listing_id=listing_id,
        host_id=host_id,
        status=CheckStatus.VERIFIED,
        valid_until__gt=at,
    )

    cases = (
        HostVerificationCase.objects.filter(
            host_id=host_id,
            status=CaseStatus.VERIFIED,
        )
        .annotate(
            has_valid_identity=Exists(valid_identity),
            has_valid_business=Exists(valid_business),
            has_valid_authority=Exists(valid_authority),
        )
        .filter(
            has_valid_identity=True,
            has_valid_authority=True,
        )
    )

    cases = cases.filter(
        host_kind_reviewed_at__isnull=False,
    )

    return cases.filter(
        host_kind=HostKind.INDIVIDUAL,
    ).exists() or cases.filter(
        host_kind=HostKind.PROFESSIONAL,
        business_subject_key__isnull=False,
        has_valid_business=True,
    ).exists()