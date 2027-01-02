
import uuid

from django.db import transaction
from django.utils import timezone

from apps.accounts.models import (
    ContactVerification,
    User,
    UserRole,
)

from .exceptions import (
    InvalidVerificationState,
    VerificationAuthorizationError,
    VerificationNotFound,
    VerificationValidationError,
)
from .models import (
    BusinessVerification,
    CaseStatus,
    CheckStatus,
    HistoryEvent,
    HistorySubject,
    HostKind,
    HostVerificationCase,
    IdentityVerificationCheck,
    VerificationStatusHistory,
)

CURRENT_CASE_STATUSES = (
    CaseStatus.DRAFT,
    CaseStatus.SUBMITTED,
    CaseStatus.IN_REVIEW,
    CaseStatus.ACTION_REQUIRED,
    CaseStatus.VERIFIED,
)


def _lock_user(*, user_id):
    """Lock a user before modifying verification data."""
    user = User.objects.select_for_update().filter(pk=user_id).first()

    if user is None:
        raise VerificationNotFound("User not found.")

    if not user.is_active:
        raise VerificationAuthorizationError("User account is inactive.")

    return user


def _require_host(*, user):
    if not UserRole.objects.filter(
        user=user,
        role=UserRole.Role.HOST,
    ).exists():
        raise VerificationAuthorizationError(
            "An active host role is required."
        )


def _require_staff(*, user):
    """Require staff access and verification-case permission."""
    if not user.is_staff:
        raise VerificationAuthorizationError("Staff access is required.")

    if not user.has_perm(
        "host_verification.change_hostverificationcase"
    ):
        raise VerificationAuthorizationError(
            "Verification case permission is required."
        )


def _lock_case(*, case_id):
    case = (
        HostVerificationCase.objects.select_for_update()
        .filter(pk=case_id)
        .first()
    )

    if case is None:
        raise VerificationNotFound("Verification case not found.")

    return case


def _record_case_history(
    *,
    case,
    actor,
    event,
    previous_status,
    new_status,
    reason_code=None,
):
    return VerificationStatusHistory.objects.create(
        case=case,
        subject_type=HistorySubject.CASE,
        actor=actor,
        event_type=event,
        previous_status=previous_status,
        new_status=new_status,
        reason_code=reason_code,
    )


@transaction.atomic
def create_verification_case(*, host, host_kind):
    """Create a new draft verification case for a host."""
    host = _lock_user(user_id=host.pk)
    _require_host(user=host)

    if host_kind not in HostKind.values:
        raise VerificationValidationError("Invalid host kind.")

    existing_case = HostVerificationCase.objects.filter(
        host=host,
        status__in=CURRENT_CASE_STATUSES,
    ).exists()

    if existing_case:
        raise InvalidVerificationState(
            "A current verification case already exists."
        )

    case = HostVerificationCase.objects.create(
        host=host,
        host_kind=host_kind,
        business_subject_key=(
            uuid.uuid4()
            if host_kind == HostKind.PROFESSIONAL
            else None
        ),
        status=CaseStatus.DRAFT,
    )

    _record_case_history(
        case=case,
        actor=host,
        event=HistoryEvent.CASE_CREATED,
        previous_status=None,
        new_status=CaseStatus.DRAFT,
    )

    return case


@transaction.atomic
def submit_verification_case(*, host, case_id):
    """Submit a draft verification case for review."""
    host = _lock_user(user_id=host.pk)
    _require_host(user=host)

    case = _lock_case(case_id=case_id)

    if case.host_id != host.pk:
        raise VerificationAuthorizationError(
            "This verification case belongs to another host."
        )

    if case.status not in (
        CaseStatus.DRAFT,
        CaseStatus.ACTION_REQUIRED,
    ):
        raise InvalidVerificationState(
            "This verification case cannot be submitted."
        )

    previous_status = case.status
    case.status = CaseStatus.SUBMITTED

    if case.submitted_at is None:
        case.submitted_at = timezone.now()

    case.save(
        update_fields=(
            "status",
            "submitted_at",
            "updated_at",
        )
    )

    _record_case_history(
        case=case,
        actor=host,
        event=HistoryEvent.CASE_SUBMITTED,
        previous_status=previous_status,
        new_status=case.status,
    )

    return case


@transaction.atomic
def withdraw_verification_case(*, host, case_id):
    """Allow a host to withdraw an unfinished verification case."""
    host = _lock_user(user_id=host.pk)
    _require_host(user=host)

    case = (
        HostVerificationCase.objects.select_for_update()
        .filter(pk=case_id, host=host)
        .first()
    )

    if case is None:
        raise VerificationNotFound("Verification case not found.")

    if case.status not in (
        CaseStatus.DRAFT,
        CaseStatus.SUBMITTED,
        CaseStatus.ACTION_REQUIRED,
    ):
        raise InvalidVerificationState(
            "This verification case cannot be withdrawn."
        )

    previous_status = case.status
    case.status = CaseStatus.WITHDRAWN
    case.closed_at = timezone.now()

    case.save(
        update_fields=(
            "status",
            "closed_at",
            "updated_at",
        )
    )

    _record_case_history(
        case=case,
        actor=host,
        event=HistoryEvent.WITHDRAWN,
        previous_status=previous_status,
        new_status=case.status,
    )

    return case


@transaction.atomic
def start_case_review(*, staff, case_id):
    """Allow an authorized staff member to start reviewing a case."""
    staff = _lock_user(user_id=staff.pk)
    _require_staff(user=staff)

    case = _lock_case(case_id=case_id)

    if case.status != CaseStatus.SUBMITTED:
        raise InvalidVerificationState(
            "Only submitted cases can enter review."
        )

    previous_status = case.status
    case.status = CaseStatus.IN_REVIEW
    case.save(update_fields=("status", "updated_at"))

    _record_case_history(
        case=case,
        actor=staff,
        event=HistoryEvent.REVIEW_STARTED,
        previous_status=previous_status,
        new_status=case.status,
    )

    return case


@transaction.atomic
def confirm_host_kind(*, staff, case_id, confirmed_kind):
    """Confirm the host classification through an authorized review."""
    staff = _lock_user(user_id=staff.pk)
    _require_staff(user=staff)

    if confirmed_kind not in HostKind.values:
        raise VerificationValidationError("Invalid host kind.")

    case = _lock_case(case_id=case_id)

    if case.status != CaseStatus.IN_REVIEW:
        raise InvalidVerificationState(
            "Host classification requires an active review."
        )

    if case.host_kind != confirmed_kind:
        raise VerificationValidationError(
            "The confirmed host kind does not match the case."
        )

    if case.host_kind_reviewed_at is not None:
        raise InvalidVerificationState(
            "Host classification has already been confirmed."
        )

    case.host_kind_reviewed_at = timezone.now()
    case.host_kind_reviewed_by = staff

    case.save(
        update_fields=(
            "host_kind_reviewed_at",
            "host_kind_reviewed_by",
            "updated_at",
        )
    )

    _record_case_history(
        case=case,
        actor=staff,
        event=HistoryEvent.HOST_KIND_CONFIRMED,
        previous_status=case.status,
        new_status=case.status,
    )

    return case


def _require_reason_code(reason_code):
    if not isinstance(reason_code, str):
        raise VerificationValidationError(
            "A reason code is required."
        )

    reason_code = reason_code.strip()

    if not reason_code:
        raise VerificationValidationError(
            "A reason code is required."
        )

    if len(reason_code) > 64:
        raise VerificationValidationError(
            "The reason code is too long."
        )

    return reason_code


@transaction.atomic
def request_case_changes(*, staff, case_id, reason_code):
    """Return a case to the host for additional action."""
    staff = _lock_user(user_id=staff.pk)
    _require_staff(user=staff)
    reason_code = _require_reason_code(reason_code)

    case = _lock_case(case_id=case_id)

    if case.status != CaseStatus.IN_REVIEW:
        raise InvalidVerificationState(
            "Only cases under review can require changes."
        )

    previous_status = case.status
    case.status = CaseStatus.ACTION_REQUIRED

    case.save(update_fields=("status", "updated_at"))

    _record_case_history(
        case=case,
        actor=staff,
        event=HistoryEvent.ACTION_REQUIRED,
        previous_status=previous_status,
        new_status=case.status,
        reason_code=reason_code,
    )

    return case


@transaction.atomic
def reject_verification_case(*, staff, case_id, reason_code):
    """Reject a case under review."""
    staff = _lock_user(user_id=staff.pk)
    _require_staff(user=staff)
    reason_code = _require_reason_code(reason_code)

    case = _lock_case(case_id=case_id)

    if case.status != CaseStatus.IN_REVIEW:
        raise InvalidVerificationState(
            "Only cases under review can be rejected."
        )

    previous_status = case.status
    case.status = CaseStatus.REJECTED
    case.closed_at = timezone.now()

    case.save(
        update_fields=(
            "status",
            "closed_at",
            "updated_at",
        )
    )

    _record_case_history(
        case=case,
        actor=staff,
        event=HistoryEvent.REJECTED,
        previous_status=previous_status,
        new_status=case.status,
        reason_code=reason_code,
    )

    return case


@transaction.atomic
def revoke_verification_case(*, staff, case_id, reason_code):
    """Revoke a previously verified case."""
    staff = _lock_user(user_id=staff.pk)
    _require_staff(user=staff)
    reason_code = _require_reason_code(reason_code)

    case = _lock_case(case_id=case_id)

    if case.status != CaseStatus.VERIFIED:
        raise InvalidVerificationState(
            "Only verified cases can be revoked."
        )

    previous_status = case.status
    case.status = CaseStatus.REVOKED
    case.closed_at = timezone.now()

    case.save(
        update_fields=(
            "status",
            "closed_at",
            "updated_at",
        )
    )

    _record_case_history(
        case=case,
        actor=staff,
        event=HistoryEvent.REVOKED,
        previous_status=previous_status,
        new_status=case.status,
        reason_code=reason_code,
    )

    return case


@transaction.atomic
def approve_verification_case(*, staff, case_id):
    """Approve a host verification case after all required checks pass."""
    staff = _lock_user(user_id=staff.pk)
    _require_staff(user=staff)

    # Read the host ID before locking the host and case.
    host_id = (
        HostVerificationCase.objects
        .filter(pk=case_id)
        .values_list("host_id", flat=True)
        .first()
    )

    if host_id is None:
        raise VerificationNotFound("Verification case not found.")

    host = _lock_user(user_id=host_id)
    _require_host(user=host)

    case = _lock_case(case_id=case_id)

    if case.host_id != host.pk:
        raise InvalidVerificationState("Case ownership changed.")

    if case.status != CaseStatus.IN_REVIEW:
        raise InvalidVerificationState(
            "Only cases under review can be approved."
        )

    if case.host_kind_reviewed_at is None:
        raise InvalidVerificationState(
            "Host kind must be confirmed first."
        )

    now = timezone.now()

    verified_contacts = set(
        ContactVerification.objects.filter(
            user=host,
            verified_at__isnull=False,
        ).values_list("contact_type", flat=True)
    )

    required_contacts = {
        ContactVerification.ContactType.EMAIL,
        ContactVerification.ContactType.PHONE,
    }

    if not required_contacts.issubset(verified_contacts):
        raise VerificationValidationError(
            "Host email and phone must both be verified."
        )

    identity_check = (
        IdentityVerificationCheck.objects
        .select_for_update()
        .filter(
            case=case,
            status=CheckStatus.VERIFIED,
            valid_until__gt=now,
        )
        .first()
    )

    if identity_check is None:
        raise InvalidVerificationState(
            "A valid identity verification is required."
        )

    if case.host_kind == HostKind.PROFESSIONAL:
        business_check = (
            BusinessVerification.objects
            .select_for_update()
            .filter(
                case=case,
                status=CheckStatus.VERIFIED,
                valid_until__gt=now,
                business_subject_key=case.business_subject_key,
            )
            .first()
        )

        if business_check is None:
            raise InvalidVerificationState(
                "A valid business verification is required."
            )

    previous_status = case.status

    case.status = CaseStatus.VERIFIED
    case.verified_at = now
    case.closed_at = None

    case.save(
        update_fields=(
            "status",
            "verified_at",
            "closed_at",
            "updated_at",
        )
    )

    _record_case_history(
        case=case,
        actor=staff,
        event=HistoryEvent.VERIFIED,
        previous_status=previous_status,
        new_status=case.status,
    )

    return case


@transaction.atomic
def expire_verification_case(*, staff, case_id):
    """Expire a verified case when a required check is no longer valid."""
    staff = _lock_user(user_id=staff.pk)
    _require_staff(user=staff)

    case = _lock_case(case_id=case_id)

    if case.status != CaseStatus.VERIFIED:
        raise InvalidVerificationState(
            "Only verified cases can expire."
        )

    now = timezone.now()

    identity_is_valid = IdentityVerificationCheck.objects.filter(
        case=case,
        status=CheckStatus.VERIFIED,
        valid_until__gt=now,
    ).exists()

    business_is_valid = True
    if case.host_kind == HostKind.PROFESSIONAL:
        business_is_valid = BusinessVerification.objects.filter(
            case=case,
            status=CheckStatus.VERIFIED,
            valid_until__gt=now,
            business_subject_key=case.business_subject_key,
        ).exists()

    if identity_is_valid and business_is_valid:
        raise InvalidVerificationState(
            "Required verification checks are still valid."
        )

    previous_status = case.status
    case.status = CaseStatus.EXPIRED
    case.closed_at = now

    case.save(
        update_fields=(
            "status",
            "closed_at",
            "updated_at",
        )
    )

    _record_case_history(
        case=case,
        actor=staff,
        event=HistoryEvent.EXPIRED,
        previous_status=previous_status,
        new_status=case.status,
    )

    return case
