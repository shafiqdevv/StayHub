from datetime import datetime

from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from apps.listings.models import Listing

from .exceptions import (
    InvalidVerificationState,
    VerificationNotFound,
    VerificationValidationError,
)
from .models import (
    AuthorityBasis,
    BusinessVerification,
    CaseStatus,
    CheckStatus,
    DecisionSource,
    HistoryEvent,
    HistorySubject,
    HostKind,
    IdentityVerificationCheck,
    ListingAuthorizationCheck,
    VerificationStatusHistory,
)
from .services import (
    _lock_case,
    _lock_user,
    _require_reason_code,
    _require_staff,
)

CHECK_MODELS = {
    HistorySubject.IDENTITY_CHECK: IdentityVerificationCheck,
    HistorySubject.BUSINESS_VERIFICATION: BusinessVerification,
    HistorySubject.LISTING_AUTHORIZATION_CHECK: (
        ListingAuthorizationCheck
    ),
}

CURRENT_CHECK_STATUSES = (
    CheckStatus.PENDING,
    CheckStatus.IN_REVIEW,
    CheckStatus.ACTION_REQUIRED,
    CheckStatus.VERIFIED,
)


def _get_check_model(subject_type):
    try:
        return CHECK_MODELS[subject_type]
    except KeyError:
        raise VerificationValidationError(
            "Invalid verification check type."
        )


def _record_check_history(
    *,
    case,
    check,
    subject_type,
    actor,
    event,
    previous_status,
    new_status,
    reason_code=None,
):
    target_fields = {
        HistorySubject.IDENTITY_CHECK: "identity_check",
        HistorySubject.BUSINESS_VERIFICATION: "business_verification",
        HistorySubject.LISTING_AUTHORIZATION_CHECK: (
            "listing_authorization_check"
        ),
    }

    VerificationStatusHistory.objects.create(
        case=case,
        subject_type=subject_type,
        actor=actor,
        event_type=event,
        previous_status=previous_status,
        new_status=new_status,
        reason_code=reason_code,
        **{target_fields[subject_type]: check},
    )


def _lock_authority_listing(*, case, listing_id, require_active=True):
    queryset = Listing.objects.select_for_update().filter(
        pk=listing_id,
        host_id=case.host_id,
    )
    if require_active:
        queryset = queryset.filter(archived_at__isnull=True)
    listing = queryset.first()
    if listing is None or (require_active and listing.archived_at is not None):
        raise InvalidVerificationState(
            "The listing is no longer eligible for authorization."
        )
    return listing


def _prepare_staff_case(staff, case_id, *, allow_verified=False):
    staff = _lock_user(user_id=staff.pk)
    _require_staff(user=staff)
    case = _lock_case(case_id=case_id)

    allowed_statuses = (
        (CaseStatus.IN_REVIEW, CaseStatus.VERIFIED)
        if allow_verified
        else (CaseStatus.IN_REVIEW,)
    )
    if case.status not in allowed_statuses:
        raise InvalidVerificationState(
            "The verification case must be in review."
        )

    if case.host_kind_reviewed_at is None:
        raise InvalidVerificationState(
            "Host kind must be confirmed first."
        )

    return staff, case


def _check_scope(model, case, listing=None):
    if model is ListingAuthorizationCheck:
        return {"listing": listing}

    return {"case": case}


def _expire_current_check(
    *,
    model,
    case,
    subject_type,
    actor,
    listing=None,
):
    current = (
        model.objects.select_for_update()
        .filter(
            status__in=CURRENT_CHECK_STATUSES,
            **_check_scope(model, case, listing),
        )
        .first()
    )

    if current is None:
        return

    now = timezone.now()

    if (
        current.status == CheckStatus.VERIFIED
        and current.valid_until is not None
        and current.valid_until <= now
    ):
        previous_status = current.status
        current.status = CheckStatus.EXPIRED
        current.decided_at = now
        current.save(
            update_fields=[
                "status",
                "decided_at",
                "updated_at",
            ]
        )

        _record_check_history(
            case=current.case,
            check=current,
            subject_type=subject_type,
            actor=actor,
            event=HistoryEvent.EXPIRED,
            previous_status=previous_status,
            new_status=CheckStatus.EXPIRED,
        )
        return

    raise InvalidVerificationState(
        "A current verification check already exists."
    )


@transaction.atomic
def request_verification_check(
    *,
    staff,
    case_id,
    subject_type,
    listing_id=None,
    authority_basis=None,
):
    model = _get_check_model(subject_type)
    staff, case = _prepare_staff_case(
        staff,
        case_id,
        allow_verified=model is ListingAuthorizationCheck,
    )
    listing = None

    if (
        model is BusinessVerification
        and case.host_kind != HostKind.PROFESSIONAL
    ):
        raise VerificationValidationError(
            "Business verification is only for professional hosts."
        )

    if model is ListingAuthorizationCheck:
        if listing_id is None:
            raise VerificationValidationError(
                "Listing ID is required."
            )

        if authority_basis not in AuthorityBasis.values:
            raise VerificationValidationError(
                "Invalid listing authority basis."
            )

        listing = (
            Listing.objects.select_for_update()
            .filter(
                pk=listing_id,
                host=case.host,
                archived_at__isnull=True,
            )
            .first()
        )

        if listing is None:
            raise VerificationNotFound(
                "Listing not found."
            )

    elif listing_id is not None or authority_basis is not None:
        raise VerificationValidationError(
            "Listing information is not valid for this check."
        )

    _expire_current_check(
        model=model,
        case=case,
        subject_type=subject_type,
        actor=staff,
        listing=listing,
    )

    last_attempt = model.objects.filter(case=case).aggregate(
        last=Max("attempt_number")
    )["last"]

    data = {
        "case": case,
        "attempt_number": (last_attempt or 0) + 1,
        "status": CheckStatus.PENDING,
        "requested_at": timezone.now(),
    }

    if model is BusinessVerification:
        data["business_subject_key"] = case.business_subject_key

    if model is ListingAuthorizationCheck:
        data.update(
            listing=listing,
            host=case.host,
            authority_basis=authority_basis,
        )

    check = model.objects.create(**data)

    _record_check_history(
        case=case,
        check=check,
        subject_type=subject_type,
        actor=staff,
        event=HistoryEvent.CHECK_REQUESTED,
        previous_status=None,
        new_status=CheckStatus.PENDING,
    )

    return check


@transaction.atomic
def start_check_review(*, staff, case_id, subject_type, check_id):
    model = _get_check_model(subject_type)
    staff, case = _prepare_staff_case(
        staff,
        case_id,
        allow_verified=model is ListingAuthorizationCheck,
    )

    check = (
        model.objects.select_for_update()
        .filter(pk=check_id, case=case)
        .first()
    )

    if check is None:
        raise VerificationNotFound(
            "Verification check not found."
        )

    if check.status != CheckStatus.PENDING:
        raise InvalidVerificationState(
            "Only a pending check can enter review."
        )

    previous_status = check.status
    check.status = CheckStatus.IN_REVIEW
    check.save(update_fields=["status", "updated_at"])

    _record_check_history(
        case=case,
        check=check,
        subject_type=subject_type,
        actor=staff,
        event=HistoryEvent.REVIEW_STARTED,
        previous_status=previous_status,
        new_status=check.status,
    )

    return check


@transaction.atomic
def decide_manual_check(
    *,
    staff,
    case_id,
    subject_type,
    check_id,
    approved,
    valid_until=None,
    reason_code=None,
):
    model = _get_check_model(subject_type)
    staff, case = _prepare_staff_case(
        staff,
        case_id,
        allow_verified=model is ListingAuthorizationCheck,
    )

    if not isinstance(approved, bool):
        raise VerificationValidationError(
            "Approved must be a boolean."
        )

    if model is ListingAuthorizationCheck:
        listing_id = (
            model.objects.filter(pk=check_id, case=case)
            .values_list("listing_id", flat=True)
            .first()
        )
        if listing_id is None:
            raise VerificationNotFound(
                "Verification check not found."
            )
        _lock_authority_listing(case=case, listing_id=listing_id)

    check = (
        model.objects.select_for_update()
        .filter(pk=check_id, case=case)
        .first()
    )

    if check is None:
        raise VerificationNotFound(
            "Verification check not found."
        )

    if check.status != CheckStatus.IN_REVIEW:
        raise InvalidVerificationState(
            "Only a check in review can be decided."
        )

    now = timezone.now()
    previous_status = check.status

    if approved:
        if (
            not isinstance(valid_until, datetime)
            or timezone.is_naive(valid_until)
            or valid_until <= now
        ):
            raise VerificationValidationError(
                "A future timezone-aware validity date is required."
            )

        if reason_code is not None:
            reason_code = _require_reason_code(reason_code)

        check.status = CheckStatus.VERIFIED
        check.valid_until = valid_until
        event = HistoryEvent.VERIFIED

    else:
        if valid_until is not None:
            raise VerificationValidationError(
                "A rejected check cannot have a validity date."
            )

        reason_code = _require_reason_code(reason_code)
        check.status = CheckStatus.REJECTED
        check.valid_until = None
        event = HistoryEvent.REJECTED

    check.decision_source = DecisionSource.MANUAL
    check.decided_at = now
    check.reviewed_by = staff

    check.save(
        update_fields=[
            "status",
            "valid_until",
            "decision_source",
            "decided_at",
            "reviewed_by",
            "updated_at",
        ]
    )

    _record_check_history(
        case=case,
        check=check,
        subject_type=subject_type,
        actor=staff,
        event=event,
        previous_status=previous_status,
        new_status=check.status,
        reason_code=reason_code,
    )

    return check


@transaction.atomic
def revoke_verification_check(
    *,
    staff,
    case_id,
    subject_type,
    check_id,
    reason_code,
):
    """Revoke a verified verification check with an audit reason."""
    model = _get_check_model(subject_type)
    staff, case = _prepare_staff_case(
        staff,
        case_id,
        allow_verified=model is ListingAuthorizationCheck,
    )
    reason_code = _require_reason_code(reason_code)

    if model is ListingAuthorizationCheck:
        listing_id = (
            model.objects.filter(pk=check_id, case=case)
            .values_list("listing_id", flat=True)
            .first()
        )
        if listing_id is None:
            raise VerificationNotFound(
                "Verification check not found."
            )
        _lock_authority_listing(
            case=case,
            listing_id=listing_id,
            require_active=False,
        )

    check = (
        model.objects.select_for_update()
        .filter(pk=check_id, case=case)
        .first()
    )

    if check is None:
        raise VerificationNotFound(
            "Verification check not found."
        )

    if check.status != CheckStatus.VERIFIED:
        raise InvalidVerificationState(
            "Only a verified check can be revoked."
        )

    now = timezone.now()
    previous_status = check.status
    check.status = CheckStatus.REVOKED
    check.decided_at = now
    check.valid_until = None
    check.save(
        update_fields=[
            "status",
            "decided_at",
            "valid_until",
            "updated_at",
        ]
    )

    _record_check_history(
        case=case,
        check=check,
        subject_type=subject_type,
        actor=staff,
        event=HistoryEvent.REVOKED,
        previous_status=previous_status,
        new_status=check.status,
        reason_code=reason_code,
    )

    return check
