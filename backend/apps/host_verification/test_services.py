from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth.models import Permission
from django.db import connection, connections
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from apps.accounts.contact_verification import (
    update_profile_phone,
    update_user_email,
)
from apps.accounts.models import (
    ContactVerification,
    User,
    UserRole,
)
from apps.listings.exceptions import ListingVerificationUnavailable
from apps.listings.models import Listing, ListingStatus, ListingStatusHistory
from apps.listings.services import approve_listing
from apps.listings.verification import check_host_and_listing_verification

from .checks import (
    decide_manual_check,
    request_verification_check,
    revoke_verification_check,
    start_check_review,
)
from .exceptions import (
    InvalidVerificationState,
    VerificationAuthorizationError,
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
    HostVerificationCase,
    IdentityVerificationCheck,
    ListingAuthorizationCheck,
    VerificationStatusHistory,
)
from .selectors import (
    get_current_verification_case,
    get_host_verification_cases,
    is_listing_verification_valid,
)
from .services import (
    approve_verification_case,
    confirm_host_kind,
    create_verification_case,
    expire_verification_case,
    reject_verification_case,
    request_case_changes,
    revoke_verification_case,
    start_case_review,
    submit_verification_case,
    withdraw_verification_case,
)

STAFF_PERMISSION = "host_verification.change_hostverificationcase"
MODERATE_LISTING_PERMISSION = "listings.moderate_listing"


def create_host(email, *, with_role=True, is_active=True):
    user = User.objects.create_user(
        email=email,
        password=None,
        first_name="Verification",
        last_name="Host",
        is_active=is_active,
    )
    if with_role:
        UserRole.objects.create(user=user, role=UserRole.Role.HOST)
    return user


def grant_permissions(user, *codenames):
    for fully_qualified in codenames:
        app_label, codename = fully_qualified.split(".")
        user.user_permissions.add(
            Permission.objects.get(
                content_type__app_label=app_label,
                codename=codename,
            )
        )


def create_staff(email, *, permissions=(STAFF_PERMISSION,)):
    user = User.objects.create_user(
        email=email,
        password=None,
        first_name="Staff",
        last_name="Reviewer",
        is_staff=True,
    )
    grant_permissions(user, *permissions)
    return user


def verify_contact(user, contact_type):
    return ContactVerification.objects.create(
        user=user,
        contact_type=contact_type,
        expires_at=timezone.now() + timedelta(minutes=10),
        verified_at=timezone.now(),
    )


def verify_both_contacts(user):
    verify_contact(user, ContactVerification.ContactType.EMAIL)
    verify_contact(user, ContactVerification.ContactType.PHONE)


def future(days=30):
    return timezone.now() + timedelta(days=days)


def create_reviewed_case(host, staff, host_kind=HostKind.INDIVIDUAL):
    case = create_verification_case(host=host, host_kind=host_kind)
    submit_verification_case(host=host, case_id=case.pk)
    start_case_review(staff=staff, case_id=case.pk)
    confirm_host_kind(
        staff=staff,
        case_id=case.pk,
        confirmed_kind=host_kind,
    )
    case.refresh_from_db()
    return case


def approve_check(
    *,
    staff,
    case,
    subject_type,
    listing=None,
    authority_basis=None,
    valid_until=None,
):
    check = request_verification_check(
        staff=staff,
        case_id=case.pk,
        subject_type=subject_type,
        listing_id=listing.pk if listing is not None else None,
        authority_basis=authority_basis,
    )
    start_check_review(
        staff=staff,
        case_id=case.pk,
        subject_type=subject_type,
        check_id=check.pk,
    )
    check = decide_manual_check(
        staff=staff,
        case_id=case.pk,
        subject_type=subject_type,
        check_id=check.pk,
        approved=True,
        valid_until=valid_until or future(),
    )
    return check


def create_eligible_listing_host(
    *,
    email,
    host_kind=HostKind.INDIVIDUAL,
):
    host = create_host(email)
    verify_both_contacts(host)
    staff = create_staff(f"staff-{email}")
    case = create_reviewed_case(host, staff, host_kind)
    approve_check(
        staff=staff,
        case=case,
        subject_type=HistorySubject.IDENTITY_CHECK,
    )
    if host_kind == HostKind.PROFESSIONAL:
        approve_check(
            staff=staff,
            case=case,
            subject_type=HistorySubject.BUSINESS_VERIFICATION,
        )
    listing = Listing.objects.create(host=host, title="Eligible stay")
    approve_check(
        staff=staff,
        case=case,
        subject_type=HistorySubject.LISTING_AUTHORIZATION_CHECK,
        listing=listing,
        authority_basis=AuthorityBasis.OWNER,
    )
    approve_verification_case(staff=staff, case_id=case.pk)
    case.refresh_from_db()
    return host, staff, case, listing


class VerificationCaseServiceTests(TestCase):
    def setUp(self):
        self.host = create_host("case-host@example.com")
        self.other_host = create_host("other-case-host@example.com")
        self.staff = create_staff("case-staff@example.com")

    def test_create_case_validation_and_history(self):
        case = create_verification_case(
            host=self.host,
            host_kind=HostKind.INDIVIDUAL,
        )
        self.assertEqual(case.status, CaseStatus.DRAFT)
        self.assertIsNone(case.business_subject_key)
        self.assertEqual(
            VerificationStatusHistory.objects.filter(
                case=case,
                event_type=HistoryEvent.CASE_CREATED,
            ).count(),
            1,
        )

        with self.assertRaises(InvalidVerificationState):
            create_verification_case(
                host=self.host,
                host_kind=HostKind.INDIVIDUAL,
            )

        professional_host = create_host("professional-case-host@example.com")
        professional_case = create_verification_case(
            host=professional_host,
            host_kind=HostKind.PROFESSIONAL,
        )
        self.assertIsNotNone(professional_case.business_subject_key)

    def test_create_case_requires_active_host_role_and_valid_kind(self):
        no_role_host = create_host(
            "no-role-case-host@example.com",
            with_role=False,
        )
        with self.assertRaises(VerificationAuthorizationError):
            create_verification_case(
                host=no_role_host,
                host_kind=HostKind.INDIVIDUAL,
            )

        inactive_host = create_host(
            "inactive-case-host@example.com",
            is_active=False,
        )
        with self.assertRaises(VerificationAuthorizationError):
            create_verification_case(
                host=inactive_host,
                host_kind=HostKind.INDIVIDUAL,
            )

        with self.assertRaises(VerificationValidationError):
            create_verification_case(
                host=self.host,
                host_kind="invalid",
            )

    def test_terminal_case_allows_replacement_case(self):
        case = create_verification_case(
            host=self.host,
            host_kind=HostKind.INDIVIDUAL,
        )
        withdraw_verification_case(host=self.host, case_id=case.pk)

        replacement = create_verification_case(
            host=self.host,
            host_kind=HostKind.INDIVIDUAL,
        )
        self.assertNotEqual(case.pk, replacement.pk)
        self.assertTrue(
            HostVerificationCase.objects.filter(pk=case.pk).exists()
        )

    def test_submit_transitions_and_ownership(self):
        case = create_verification_case(
            host=self.host,
            host_kind=HostKind.INDIVIDUAL,
        )
        with self.assertRaises(VerificationAuthorizationError):
            submit_verification_case(
                host=self.other_host,
                case_id=case.pk,
            )

        submitted = submit_verification_case(
            host=self.host,
            case_id=case.pk,
        )
        self.assertEqual(submitted.status, CaseStatus.SUBMITTED)
        self.assertIsNotNone(submitted.submitted_at)
        first_submitted_at = submitted.submitted_at

        with self.assertRaises(InvalidVerificationState):
            submit_verification_case(
                host=self.host,
                case_id=case.pk,
            )

        start_case_review(staff=self.staff, case_id=case.pk)
        confirm_host_kind(
            staff=self.staff,
            case_id=case.pk,
            confirmed_kind=HostKind.INDIVIDUAL,
        )
        request_case_changes(
            staff=self.staff,
            case_id=case.pk,
            reason_code="document_unreadable",
        )
        resubmitted = submit_verification_case(
            host=self.host,
            case_id=case.pk,
        )
        self.assertEqual(resubmitted.status, CaseStatus.SUBMITTED)
        self.assertEqual(resubmitted.submitted_at, first_submitted_at)

    def test_withdraw_allowed_states_and_audit(self):
        case = create_verification_case(
            host=self.host,
            host_kind=HostKind.INDIVIDUAL,
        )
        submit_verification_case(host=self.host, case_id=case.pk)

        withdrawn = withdraw_verification_case(
            host=self.host,
            case_id=case.pk,
        )
        self.assertEqual(withdrawn.status, CaseStatus.WITHDRAWN)
        self.assertIsNotNone(withdrawn.closed_at)
        history = VerificationStatusHistory.objects.get(
            case=case,
            event_type=HistoryEvent.WITHDRAWN,
        )
        self.assertEqual(history.previous_status, CaseStatus.SUBMITTED)
        self.assertEqual(history.new_status, CaseStatus.WITHDRAWN)
        self.assertEqual(history.actor, self.host)

        with self.assertRaises(InvalidVerificationState):
            submit_verification_case(host=self.host, case_id=case.pk)

    def test_withdraw_denied_once_in_review(self):
        case = create_verification_case(
            host=self.host,
            host_kind=HostKind.INDIVIDUAL,
        )
        submit_verification_case(host=self.host, case_id=case.pk)
        start_case_review(staff=self.staff, case_id=case.pk)

        with self.assertRaises(InvalidVerificationState):
            withdraw_verification_case(host=self.host, case_id=case.pk)

        with self.assertRaises(VerificationNotFound):
            withdraw_verification_case(
                host=self.other_host,
                case_id=case.pk,
            )

    def test_start_review_and_classification_confirmation(self):
        case = create_verification_case(
            host=self.host,
            host_kind=HostKind.INDIVIDUAL,
        )
        with self.assertRaises(InvalidVerificationState):
            start_case_review(staff=self.staff, case_id=case.pk)

        submit_verification_case(host=self.host, case_id=case.pk)
        reviewed = start_case_review(staff=self.staff, case_id=case.pk)
        self.assertEqual(reviewed.status, CaseStatus.IN_REVIEW)

        with self.assertRaises(InvalidVerificationState):
            approve_verification_case(staff=self.staff, case_id=case.pk)

        with self.assertRaises(VerificationValidationError):
            confirm_host_kind(
                staff=self.staff,
                case_id=case.pk,
                confirmed_kind=HostKind.PROFESSIONAL,
            )

        with self.assertRaises(VerificationValidationError):
            confirm_host_kind(
                staff=self.staff,
                case_id=case.pk,
                confirmed_kind="invalid",
            )

        confirmed = confirm_host_kind(
            staff=self.staff,
            case_id=case.pk,
            confirmed_kind=HostKind.INDIVIDUAL,
        )
        self.assertIsNotNone(confirmed.host_kind_reviewed_at)
        self.assertEqual(confirmed.host_kind_reviewed_by, self.staff)
        self.assertEqual(
            VerificationStatusHistory.objects.filter(
                case=case,
                event_type=HistoryEvent.HOST_KIND_CONFIRMED,
            ).count(),
            1,
        )

        with self.assertRaises(InvalidVerificationState):
            confirm_host_kind(
                staff=self.staff,
                case_id=case.pk,
                confirmed_kind=HostKind.INDIVIDUAL,
            )

    def test_request_changes_and_reject_require_reason_and_transition(self):
        case = create_reviewed_case(self.host, self.staff)

        for invalid_reason in (None, "", "   ", "x" * 65):
            with self.assertRaises(VerificationValidationError):
                request_case_changes(
                    staff=self.staff,
                    case_id=case.pk,
                    reason_code=invalid_reason,
                )

        changed = request_case_changes(
            staff=self.staff,
            case_id=case.pk,
            reason_code="missing_document",
        )
        self.assertEqual(changed.status, CaseStatus.ACTION_REQUIRED)

        submit_verification_case(host=self.host, case_id=case.pk)
        start_case_review(staff=self.staff, case_id=case.pk)

        with self.assertRaises(VerificationValidationError):
            reject_verification_case(
                staff=self.staff,
                case_id=case.pk,
                reason_code=None,
            )

        rejected = reject_verification_case(
            staff=self.staff,
            case_id=case.pk,
            reason_code="fraudulent_document",
        )
        self.assertEqual(rejected.status, CaseStatus.REJECTED)
        self.assertIsNotNone(rejected.closed_at)
        history = VerificationStatusHistory.objects.get(
            case=case,
            event_type=HistoryEvent.REJECTED,
        )
        self.assertEqual(history.reason_code, "fraudulent_document")
        self.assertEqual(history.actor, self.staff)


class StaffAuthorizationTests(TestCase):
    def setUp(self):
        self.host = create_host("auth-host@example.com")
        self.other_host = create_host("auth-other-host@example.com")
        self.staff = create_staff("auth-staff@example.com")
        self.staff_without_permission = User.objects.create_user(
            email="no-perm-staff@example.com",
            password=None,
            first_name="No",
            last_name="Permission",
            is_staff=True,
        )
        self.inactive_staff = create_staff("inactive-staff@example.com")
        self.inactive_staff.is_active = False
        self.inactive_staff.save(update_fields=("is_active", "updated_at"))
        self.case = create_reviewed_case(self.host, self.staff)

    def test_staff_operations_require_active_staff_with_permission(self):
        checks = (
            lambda actor: start_case_review(
                staff=actor,
                case_id=self.case.pk,
            ),
            lambda actor: confirm_host_kind(
                staff=actor,
                case_id=self.case.pk,
                confirmed_kind=HostKind.INDIVIDUAL,
            ),
            lambda actor: request_case_changes(
                staff=actor,
                case_id=self.case.pk,
                reason_code="test_reason",
            ),
            lambda actor: reject_verification_case(
                staff=actor,
                case_id=self.case.pk,
                reason_code="test_reason",
            ),
            lambda actor: approve_verification_case(
                staff=actor,
                case_id=self.case.pk,
            ),
            lambda actor: expire_verification_case(
                staff=actor,
                case_id=self.case.pk,
            ),
        )

        for actor in (
            self.host,
            self.staff_without_permission,
            self.inactive_staff,
        ):
            for operation in checks:
                with self.subTest(
                    actor=actor.email,
                    operation=operation,
                ), self.assertRaises(VerificationAuthorizationError):
                    operation(actor)

    def test_check_operations_require_staff_permission(self):
        with self.assertRaises(VerificationAuthorizationError):
            request_verification_check(
                staff=self.host,
                case_id=self.case.pk,
                subject_type=HistorySubject.IDENTITY_CHECK,
            )
        with self.assertRaises(VerificationAuthorizationError):
            request_verification_check(
                staff=self.staff_without_permission,
                case_id=self.case.pk,
                subject_type=HistorySubject.IDENTITY_CHECK,
            )

        check = request_verification_check(
            staff=self.staff,
            case_id=self.case.pk,
            subject_type=HistorySubject.IDENTITY_CHECK,
        )
        with self.assertRaises(VerificationAuthorizationError):
            start_check_review(
                staff=self.staff_without_permission,
                case_id=self.case.pk,
                subject_type=HistorySubject.IDENTITY_CHECK,
                check_id=check.pk,
            )
        start_check_review(
            staff=self.staff,
            case_id=self.case.pk,
            subject_type=HistorySubject.IDENTITY_CHECK,
            check_id=check.pk,
        )
        with self.assertRaises(VerificationAuthorizationError):
            decide_manual_check(
                staff=self.staff_without_permission,
                case_id=self.case.pk,
                subject_type=HistorySubject.IDENTITY_CHECK,
                check_id=check.pk,
                approved=True,
                valid_until=future(),
            )

    def test_host_cannot_act_on_another_hosts_case_or_check(self):
        with self.assertRaises(VerificationAuthorizationError):
            submit_verification_case(
                host=self.other_host,
                case_id=self.case.pk,
            )

        IdentityVerificationCheck.objects.create(
            case=self.case,
            attempt_number=1,
        )
        with self.assertRaises(VerificationAuthorizationError):
            request_verification_check(
                staff=self.other_host,
                case_id=self.case.pk,
                subject_type=HistorySubject.IDENTITY_CHECK,
            )
        with self.assertRaises(VerificationNotFound):
            start_check_review(
                staff=self.staff,
                case_id=self.case.pk,
                subject_type=HistorySubject.IDENTITY_CHECK,
                check_id="00000000-0000-0000-0000-000000000000",
            )

    def test_staff_actions_for_unknown_case_raise_not_found(self):
        unknown = "00000000-0000-0000-0000-000000000000"
        for operation in (
            lambda: start_case_review(staff=self.staff, case_id=unknown),
            lambda: reject_verification_case(
                staff=self.staff,
                case_id=unknown,
                reason_code="test",
            ),
            lambda: approve_verification_case(
                staff=self.staff,
                case_id=unknown,
            ),
        ):
            with self.assertRaises(VerificationNotFound):
                operation()


class VerificationCheckServiceTests(TestCase):
    def setUp(self):
        self.host = create_host("check-host@example.com")
        self.staff = create_staff("check-staff@example.com")
        self.case = create_reviewed_case(self.host, self.staff)

    def test_identity_check_lifecycle_and_manual_decision(self):
        check = request_verification_check(
            staff=self.staff,
            case_id=self.case.pk,
            subject_type=HistorySubject.IDENTITY_CHECK,
        )
        self.assertEqual(check.status, CheckStatus.PENDING)
        self.assertEqual(check.attempt_number, 1)
        self.assertEqual(check.case, self.case)

        with self.assertRaises(InvalidVerificationState):
            decide_manual_check(
                staff=self.staff,
                case_id=self.case.pk,
                subject_type=HistorySubject.IDENTITY_CHECK,
                check_id=check.pk,
                approved=True,
                valid_until=future(),
            )

        start_check_review(
            staff=self.staff,
            case_id=self.case.pk,
            subject_type=HistorySubject.IDENTITY_CHECK,
            check_id=check.pk,
        )
        with self.assertRaises(InvalidVerificationState):
            start_check_review(
                staff=self.staff,
                case_id=self.case.pk,
                subject_type=HistorySubject.IDENTITY_CHECK,
                check_id=check.pk,
            )

        with self.assertRaises(VerificationValidationError):
            decide_manual_check(
                staff=self.staff,
                case_id=self.case.pk,
                subject_type=HistorySubject.IDENTITY_CHECK,
                check_id=check.pk,
                approved="yes",
                valid_until=future(),
            )
        with self.assertRaises(VerificationValidationError):
            decide_manual_check(
                staff=self.staff,
                case_id=self.case.pk,
                subject_type=HistorySubject.IDENTITY_CHECK,
                check_id=check.pk,
                approved=True,
                valid_until=timezone.now() - timedelta(minutes=1),
            )
        with self.assertRaises(VerificationValidationError):
            decide_manual_check(
                staff=self.staff,
                case_id=self.case.pk,
                subject_type=HistorySubject.IDENTITY_CHECK,
                check_id=check.pk,
                approved=True,
                valid_until=timezone.now(),
            )
        with self.assertRaises(VerificationValidationError):
            decide_manual_check(
                staff=self.staff,
                case_id=self.case.pk,
                subject_type=HistorySubject.IDENTITY_CHECK,
                check_id=check.pk,
                approved=True,
                valid_until=timezone.make_naive(future()),
            )

        valid_until = future()
        decided = decide_manual_check(
            staff=self.staff,
            case_id=self.case.pk,
            subject_type=HistorySubject.IDENTITY_CHECK,
            check_id=check.pk,
            approved=True,
            valid_until=valid_until,
        )
        self.assertEqual(decided.status, CheckStatus.VERIFIED)
        self.assertEqual(decided.decision_source, DecisionSource.MANUAL)
        self.assertEqual(decided.reviewed_by, self.staff)
        self.assertEqual(decided.valid_until, valid_until)
        history = VerificationStatusHistory.objects.get(
            case=self.case,
            identity_check=check,
            event_type=HistoryEvent.VERIFIED,
        )
        self.assertEqual(history.previous_status, CheckStatus.IN_REVIEW)
        self.assertEqual(history.actor, self.staff)

    def test_rejected_check_requires_reason_and_has_no_validity(self):
        check = request_verification_check(
            staff=self.staff,
            case_id=self.case.pk,
            subject_type=HistorySubject.IDENTITY_CHECK,
        )
        start_check_review(
            staff=self.staff,
            case_id=self.case.pk,
            subject_type=HistorySubject.IDENTITY_CHECK,
            check_id=check.pk,
        )

        with self.assertRaises(VerificationValidationError):
            decide_manual_check(
                staff=self.staff,
                case_id=self.case.pk,
                subject_type=HistorySubject.IDENTITY_CHECK,
                check_id=check.pk,
                approved=False,
                reason_code=None,
            )
        with self.assertRaises(VerificationValidationError):
            decide_manual_check(
                staff=self.staff,
                case_id=self.case.pk,
                subject_type=HistorySubject.IDENTITY_CHECK,
                check_id=check.pk,
                approved=False,
                valid_until=future(),
                reason_code="blurry_document",
            )

        rejected = decide_manual_check(
            staff=self.staff,
            case_id=self.case.pk,
            subject_type=HistorySubject.IDENTITY_CHECK,
            check_id=check.pk,
            approved=False,
            reason_code="blurry_document",
        )
        self.assertEqual(rejected.status, CheckStatus.REJECTED)
        self.assertIsNone(rejected.valid_until)
        history = VerificationStatusHistory.objects.get(
            case=self.case,
            identity_check=check,
            event_type=HistoryEvent.REJECTED,
        )
        self.assertEqual(history.reason_code, "blurry_document")

    def test_invalid_subject_and_unknown_checks_are_rejected(self):
        with self.assertRaises(VerificationValidationError):
            request_verification_check(
                staff=self.staff,
                case_id=self.case.pk,
                subject_type=HistorySubject.CASE,
            )
        with self.assertRaises(VerificationValidationError):
            request_verification_check(
                staff=self.staff,
                case_id=self.case.pk,
                subject_type="invalid",
            )

        check = request_verification_check(
            staff=self.staff,
            case_id=self.case.pk,
            subject_type=HistorySubject.IDENTITY_CHECK,
        )
        with self.assertRaises(VerificationNotFound):
            start_check_review(
                staff=self.staff,
                case_id=self.case.pk,
                subject_type=HistorySubject.IDENTITY_CHECK,
                check_id="00000000-0000-0000-0000-000000000000",
            )
        with self.assertRaises(VerificationNotFound):
            decide_manual_check(
                staff=self.staff,
                case_id=self.case.pk,
                subject_type=HistorySubject.IDENTITY_CHECK,
                check_id="00000000-0000-0000-0000-000000000000",
                approved=True,
                valid_until=future(),
            )
        self.assertEqual(check.status, CheckStatus.PENDING)

    def test_business_verification_requires_professional_case(self):
        with self.assertRaises(VerificationValidationError):
            request_verification_check(
                staff=self.staff,
                case_id=self.case.pk,
                subject_type=HistorySubject.BUSINESS_VERIFICATION,
            )

        professional_host = create_host("biz-check-host@example.com")
        professional_case = create_reviewed_case(
            professional_host,
            self.staff,
            HostKind.PROFESSIONAL,
        )
        check = approve_check(
            staff=self.staff,
            case=professional_case,
            subject_type=HistorySubject.BUSINESS_VERIFICATION,
        )
        self.assertEqual(check.status, CheckStatus.VERIFIED)
        self.assertEqual(
            check.business_subject_key,
            professional_case.business_subject_key,
        )

    def test_duplicate_current_check_is_blocked(self):
        request_verification_check(
            staff=self.staff,
            case_id=self.case.pk,
            subject_type=HistorySubject.IDENTITY_CHECK,
        )
        with self.assertRaises(InvalidVerificationState):
            request_verification_check(
                staff=self.staff,
                case_id=self.case.pk,
                subject_type=HistorySubject.IDENTITY_CHECK,
            )

    def test_expired_current_check_is_closed_before_replacement(self):
        check = approve_check(
            staff=self.staff,
            case=self.case,
            subject_type=HistorySubject.IDENTITY_CHECK,
            valid_until=future(1),
        )
        IdentityVerificationCheck.objects.filter(pk=check.pk).update(
            decided_at=timezone.now() - timedelta(days=2),
            valid_until=timezone.now() - timedelta(days=1),
        )

        replacement = request_verification_check(
            staff=self.staff,
            case_id=self.case.pk,
            subject_type=HistorySubject.IDENTITY_CHECK,
        )
        check.refresh_from_db()
        self.assertEqual(check.status, CheckStatus.EXPIRED)
        self.assertEqual(replacement.attempt_number, 2)
        self.assertEqual(replacement.status, CheckStatus.PENDING)
        self.assertEqual(
            VerificationStatusHistory.objects.filter(
                case=self.case,
                identity_check=check,
                event_type=HistoryEvent.EXPIRED,
            ).count(),
            1,
        )

    def test_valid_current_check_cannot_be_replaced(self):
        approve_check(
            staff=self.staff,
            case=self.case,
            subject_type=HistorySubject.IDENTITY_CHECK,
        )
        with self.assertRaises(InvalidVerificationState):
            request_verification_check(
                staff=self.staff,
                case_id=self.case.pk,
                subject_type=HistorySubject.IDENTITY_CHECK,
            )

    def test_check_operations_require_case_in_review_and_reviewed_kind(self):
        draft_host = create_host("draft-check-host@example.com")
        draft_case = create_verification_case(
            host=draft_host,
            host_kind=HostKind.INDIVIDUAL,
        )
        with self.assertRaises(InvalidVerificationState):
            request_verification_check(
                staff=self.staff,
                case_id=draft_case.pk,
                subject_type=HistorySubject.IDENTITY_CHECK,
            )

        submit_verification_case(host=draft_host, case_id=draft_case.pk)
        start_case_review(staff=self.staff, case_id=draft_case.pk)
        with self.assertRaises(InvalidVerificationState):
            request_verification_check(
                staff=self.staff,
                case_id=draft_case.pk,
                subject_type=HistorySubject.IDENTITY_CHECK,
            )


class ListingAuthorizationServiceTests(TestCase):
    def setUp(self):
        self.host = create_host("listing-auth-host@example.com")
        self.other_host = create_host("other-listing-auth-host@example.com")
        self.staff = create_staff("listing-auth-staff@example.com")
        self.case = create_reviewed_case(self.host, self.staff)
        self.listing = Listing.objects.create(
            host=self.host,
            title="First listing",
        )
        self.second_listing = Listing.objects.create(
            host=self.host,
            title="Second listing",
        )

    def test_listing_authorization_validation_and_ownership(self):
        with self.assertRaises(VerificationValidationError):
            request_verification_check(
                staff=self.staff,
                case_id=self.case.pk,
                subject_type=HistorySubject.LISTING_AUTHORIZATION_CHECK,
                authority_basis=AuthorityBasis.OWNER,
            )
        with self.assertRaises(VerificationValidationError):
            request_verification_check(
                staff=self.staff,
                case_id=self.case.pk,
                subject_type=HistorySubject.LISTING_AUTHORIZATION_CHECK,
                listing_id=self.listing.pk,
                authority_basis="invalid",
            )
        with self.assertRaises(VerificationValidationError):
            request_verification_check(
                staff=self.staff,
                case_id=self.case.pk,
                subject_type=HistorySubject.IDENTITY_CHECK,
                listing_id=self.listing.pk,
            )
        with self.assertRaises(VerificationValidationError):
            request_verification_check(
                staff=self.staff,
                case_id=self.case.pk,
                subject_type=HistorySubject.IDENTITY_CHECK,
                authority_basis=AuthorityBasis.OWNER,
            )

        other_listing = Listing.objects.create(
            host=self.other_host,
            title="Other host listing",
        )
        with self.assertRaises(VerificationNotFound):
            request_verification_check(
                staff=self.staff,
                case_id=self.case.pk,
                subject_type=HistorySubject.LISTING_AUTHORIZATION_CHECK,
                listing_id=other_listing.pk,
                authority_basis=AuthorityBasis.OWNER,
            )

        archived = Listing.objects.create(
            host=self.host,
            title="Archived listing",
            archived_at=timezone.now(),
        )
        with self.assertRaises(VerificationNotFound):
            request_verification_check(
                staff=self.staff,
                case_id=self.case.pk,
                subject_type=HistorySubject.LISTING_AUTHORIZATION_CHECK,
                listing_id=archived.pk,
                authority_basis=AuthorityBasis.OWNER,
            )

    def test_authorization_checks_are_separate_per_listing(self):
        first = approve_check(
            staff=self.staff,
            case=self.case,
            subject_type=HistorySubject.LISTING_AUTHORIZATION_CHECK,
            listing=self.listing,
            authority_basis=AuthorityBasis.OWNER,
        )
        second = request_verification_check(
            staff=self.staff,
            case_id=self.case.pk,
            subject_type=HistorySubject.LISTING_AUTHORIZATION_CHECK,
            listing_id=self.second_listing.pk,
            authority_basis=AuthorityBasis.LEASEHOLDER,
        )
        self.assertEqual(first.listing, self.listing)
        self.assertEqual(second.listing, self.second_listing)
        self.assertEqual(second.status, CheckStatus.PENDING)
        self.assertEqual(second.host, self.host)

        with self.assertRaises(InvalidVerificationState):
            request_verification_check(
                staff=self.staff,
                case_id=self.case.pk,
                subject_type=HistorySubject.LISTING_AUTHORIZATION_CHECK,
                listing_id=self.listing.pk,
                authority_basis=AuthorityBasis.OWNER,
            )

    def test_verified_case_can_receive_new_listing_authorization(self):
        verify_both_contacts(self.host)
        approve_check(
            staff=self.staff,
            case=self.case,
            subject_type=HistorySubject.IDENTITY_CHECK,
        )
        approve_check(
            staff=self.staff,
            case=self.case,
            subject_type=HistorySubject.LISTING_AUTHORIZATION_CHECK,
            listing=self.listing,
            authority_basis=AuthorityBasis.OWNER,
        )
        approved_case = approve_verification_case(
            staff=self.staff,
            case_id=self.case.pk,
        )
        self.assertEqual(approved_case.status, CaseStatus.VERIFIED)

        check = approve_check(
            staff=self.staff,
            case=self.case,
            subject_type=HistorySubject.LISTING_AUTHORIZATION_CHECK,
            listing=self.second_listing,
            authority_basis=AuthorityBasis.OWNER,
        )
        self.assertEqual(check.status, CheckStatus.VERIFIED)
        self.assertTrue(
            is_listing_verification_valid(
                host_id=self.host.pk,
                listing_id=self.second_listing.pk,
            )
        )

    def test_authority_decision_rechecks_listing_lock_state(self):
        check = request_verification_check(
            staff=self.staff,
            case_id=self.case.pk,
            subject_type=HistorySubject.LISTING_AUTHORIZATION_CHECK,
            listing_id=self.listing.pk,
            authority_basis=AuthorityBasis.OWNER,
        )
        start_check_review(
            staff=self.staff,
            case_id=self.case.pk,
            subject_type=HistorySubject.LISTING_AUTHORIZATION_CHECK,
            check_id=check.pk,
        )
        Listing.objects.filter(pk=self.listing.pk).update(
            archived_at=timezone.now()
        )

        with self.assertRaises(InvalidVerificationState):
            decide_manual_check(
                staff=self.staff,
                case_id=self.case.pk,
                subject_type=HistorySubject.LISTING_AUTHORIZATION_CHECK,
                check_id=check.pk,
                approved=True,
                valid_until=future(),
            )
        check.refresh_from_db()
        self.assertEqual(check.status, CheckStatus.IN_REVIEW)

    def test_authority_revocation_requires_reason_and_unblocks_replacement(self):
        check = approve_check(
            staff=self.staff,
            case=self.case,
            subject_type=HistorySubject.LISTING_AUTHORIZATION_CHECK,
            listing=self.listing,
            authority_basis=AuthorityBasis.OWNER,
        )
        with self.assertRaises(VerificationValidationError):
            revoke_verification_check(
                staff=self.staff,
                case_id=self.case.pk,
                subject_type=HistorySubject.LISTING_AUTHORIZATION_CHECK,
                check_id=check.pk,
                reason_code=None,
            )

        revoked = revoke_verification_check(
            staff=self.staff,
            case_id=self.case.pk,
            subject_type=HistorySubject.LISTING_AUTHORIZATION_CHECK,
            check_id=check.pk,
            reason_code="authority_withdrawn",
        )
        self.assertEqual(revoked.status, CheckStatus.REVOKED)
        self.assertIsNone(revoked.valid_until)
        history = VerificationStatusHistory.objects.get(
            case=self.case,
            listing_authorization_check=check,
            event_type=HistoryEvent.REVOKED,
        )
        self.assertEqual(history.reason_code, "authority_withdrawn")

        with self.assertRaises(InvalidVerificationState):
            revoke_verification_check(
                staff=self.staff,
                case_id=self.case.pk,
                subject_type=HistorySubject.LISTING_AUTHORIZATION_CHECK,
                check_id=check.pk,
                reason_code="authority_withdrawn",
            )

        replacement = request_verification_check(
            staff=self.staff,
            case_id=self.case.pk,
            subject_type=HistorySubject.LISTING_AUTHORIZATION_CHECK,
            listing_id=self.listing.pk,
            authority_basis=AuthorityBasis.OWNER,
        )
        self.assertEqual(replacement.attempt_number, 2)
        self.assertEqual(replacement.status, CheckStatus.PENDING)


class ApprovalAndExpirationTests(TestCase):
    def setUp(self):
        self.host = create_host("approval-host@example.com")
        self.staff = create_staff("approval-staff@example.com")
        self.case = create_reviewed_case(self.host, self.staff)

    def _approve_identity(self, case=None):
        return approve_check(
            staff=self.staff,
            case=case or self.case,
            subject_type=HistorySubject.IDENTITY_CHECK,
        )

    def test_contact_verification_requirements_and_invalidation(self):
        self._approve_identity()
        with self.assertRaises(VerificationValidationError):
            approve_verification_case(
                staff=self.staff,
                case_id=self.case.pk,
            )

        verify_contact(
            self.host,
            ContactVerification.ContactType.EMAIL,
        )
        with self.assertRaises(VerificationValidationError):
            approve_verification_case(
                staff=self.staff,
                case_id=self.case.pk,
            )

        phone = verify_contact(
            self.host,
            ContactVerification.ContactType.PHONE,
        )
        update_user_email(self.host, "changed-approval-host@example.com")
        self.host.refresh_from_db()
        self.assertFalse(
            ContactVerification.objects.filter(
                user=self.host,
                contact_type=ContactVerification.ContactType.EMAIL,
                verified_at__isnull=False,
            ).exists()
        )
        with self.assertRaises(VerificationValidationError):
            approve_verification_case(
                staff=self.staff,
                case_id=self.case.pk,
            )

        verify_contact(
            self.host,
            ContactVerification.ContactType.EMAIL,
        )
        update_profile_phone(self.host, "+33698765432")
        phone.refresh_from_db()
        self.assertIsNone(phone.verified_at)
        with self.assertRaises(VerificationValidationError):
            approve_verification_case(
                staff=self.staff,
                case_id=self.case.pk,
            )

        verify_contact(
            self.host,
            ContactVerification.ContactType.PHONE,
        )
        approved = approve_verification_case(
            staff=self.staff,
            case_id=self.case.pk,
        )
        self.assertEqual(approved.status, CaseStatus.VERIFIED)

    def test_individual_approval_succeeds_with_identity_only(self):
        verify_both_contacts(self.host)
        identity = self._approve_identity()
        approved = approve_verification_case(
            staff=self.staff,
            case_id=self.case.pk,
        )
        self.assertEqual(approved.status, CaseStatus.VERIFIED)
        self.assertIsNotNone(approved.verified_at)
        self.assertIsNone(approved.closed_at)
        self.assertTrue(identity.valid_until > timezone.now())
        history = VerificationStatusHistory.objects.get(
            case=self.case,
            event_type=HistoryEvent.VERIFIED,
            subject_type=HistorySubject.CASE,
        )
        self.assertEqual(history.previous_status, CaseStatus.IN_REVIEW)
        self.assertEqual(history.new_status, CaseStatus.VERIFIED)

        with self.assertRaises(InvalidVerificationState):
            approve_verification_case(
                staff=self.staff,
                case_id=self.case.pk,
            )

    def test_approval_requires_valid_unexpired_identity_check(self):
        verify_both_contacts(self.host)
        with self.assertRaises(InvalidVerificationState):
            approve_verification_case(
                staff=self.staff,
                case_id=self.case.pk,
            )

        identity = self._approve_identity()
        IdentityVerificationCheck.objects.filter(pk=identity.pk).update(
            decided_at=timezone.now() - timedelta(days=2),
            valid_until=timezone.now() - timedelta(days=1),
        )
        with self.assertRaises(InvalidVerificationState):
            approve_verification_case(
                staff=self.staff,
                case_id=self.case.pk,
            )

    def test_professional_approval_requires_valid_business_check(self):
        professional_host = create_host("approval-biz-host@example.com")
        professional_case = create_reviewed_case(
            professional_host,
            self.staff,
            HostKind.PROFESSIONAL,
        )
        verify_both_contacts(professional_host)
        self._approve_identity(professional_case)
        with self.assertRaises(InvalidVerificationState):
            approve_verification_case(
                staff=self.staff,
                case_id=professional_case.pk,
            )

        business = approve_check(
            staff=self.staff,
            case=professional_case,
            subject_type=HistorySubject.BUSINESS_VERIFICATION,
        )
        BusinessVerification.objects.filter(pk=business.pk).update(
            decided_at=timezone.now() - timedelta(days=2),
            valid_until=timezone.now() - timedelta(days=1),
        )
        with self.assertRaises(InvalidVerificationState):
            approve_verification_case(
                staff=self.staff,
                case_id=professional_case.pk,
            )

        replacement = approve_check(
            staff=self.staff,
            case=professional_case,
            subject_type=HistorySubject.BUSINESS_VERIFICATION,
        )
        self.assertEqual(replacement.attempt_number, 2)
        approved = approve_verification_case(
            staff=self.staff,
            case_id=professional_case.pk,
        )
        self.assertEqual(approved.status, CaseStatus.VERIFIED)

    def test_revoke_case_requires_verified_state_and_reason(self):
        verify_both_contacts(self.host)
        self._approve_identity()
        with self.assertRaises(InvalidVerificationState):
            revoke_verification_case(
                staff=self.staff,
                case_id=self.case.pk,
                reason_code="revoked_reason",
            )

        approve_verification_case(staff=self.staff, case_id=self.case.pk)
        with self.assertRaises(VerificationValidationError):
            revoke_verification_case(
                staff=self.staff,
                case_id=self.case.pk,
                reason_code="",
            )

        revoked = revoke_verification_case(
            staff=self.staff,
            case_id=self.case.pk,
            reason_code="fraud_confirmed",
        )
        self.assertEqual(revoked.status, CaseStatus.REVOKED)
        self.assertIsNotNone(revoked.closed_at)
        history = VerificationStatusHistory.objects.get(
            case=self.case,
            event_type=HistoryEvent.REVOKED,
            subject_type=HistorySubject.CASE,
        )
        self.assertEqual(history.reason_code, "fraud_confirmed")

    def test_case_expiration_requires_invalid_required_check(self):
        verify_both_contacts(self.host)
        identity = self._approve_identity()
        approve_verification_case(staff=self.staff, case_id=self.case.pk)

        with self.assertRaises(InvalidVerificationState):
            expire_verification_case(
                staff=self.staff,
                case_id=self.case.pk,
            )

        IdentityVerificationCheck.objects.filter(pk=identity.pk).update(
            decided_at=timezone.now() - timedelta(days=2),
            valid_until=timezone.now() - timedelta(days=1),
        )
        expired = expire_verification_case(
            staff=self.staff,
            case_id=self.case.pk,
        )
        self.assertEqual(expired.status, CaseStatus.EXPIRED)
        self.assertIsNotNone(expired.closed_at)
        history = VerificationStatusHistory.objects.get(
            case=self.case,
            event_type=HistoryEvent.EXPIRED,
            subject_type=HistorySubject.CASE,
        )
        self.assertEqual(history.previous_status, CaseStatus.VERIFIED)
        self.assertEqual(history.new_status, CaseStatus.EXPIRED)

        with self.assertRaises(InvalidVerificationState):
            expire_verification_case(
                staff=self.staff,
                case_id=self.case.pk,
            )

    def test_professional_case_expires_when_business_check_expires(self):
        professional_host = create_host("expire-biz-host@example.com")
        professional_case = create_reviewed_case(
            professional_host,
            self.staff,
            HostKind.PROFESSIONAL,
        )
        verify_both_contacts(professional_host)
        self._approve_identity(professional_case)
        business = approve_check(
            staff=self.staff,
            case=professional_case,
            subject_type=HistorySubject.BUSINESS_VERIFICATION,
        )
        approve_verification_case(
            staff=self.staff,
            case_id=professional_case.pk,
        )
        BusinessVerification.objects.filter(pk=business.pk).update(
            decided_at=timezone.now() - timedelta(days=2),
            valid_until=timezone.now() - timedelta(days=1),
        )
        expired = expire_verification_case(
            staff=self.staff,
            case_id=professional_case.pk,
        )
        self.assertEqual(expired.status, CaseStatus.EXPIRED)


class SelectorEligibilityTests(TestCase):
    def setUp(self):
        (
            self.host,
            self.staff,
            self.case,
            self.listing,
        ) = create_eligible_listing_host(email="selector-host@example.com")

    def test_eligible_host_and_listing_return_true(self):
        self.assertTrue(
            is_listing_verification_valid(
                host_id=self.host.pk,
                listing_id=self.listing.pk,
            )
        )

    def test_eligibility_fails_closed_for_wrong_owner_or_archived_listing(self):
        other_host = create_host("selector-other-host@example.com")
        other_listing = Listing.objects.create(
            host=other_host,
            title="Other",
        )
        self.assertFalse(
            is_listing_verification_valid(
                host_id=self.host.pk,
                listing_id=other_listing.pk,
            )
        )
        Listing.objects.filter(pk=self.listing.pk).update(
            archived_at=timezone.now()
        )
        self.assertFalse(
            is_listing_verification_valid(
                host_id=self.host.pk,
                listing_id=self.listing.pk,
            )
        )

    def test_eligibility_requires_active_host_and_host_role(self):
        User.objects.filter(pk=self.host.pk).update(is_active=False)
        self.assertFalse(
            is_listing_verification_valid(
                host_id=self.host.pk,
                listing_id=self.listing.pk,
            )
        )
        User.objects.filter(pk=self.host.pk).update(is_active=True)
        UserRole.objects.filter(
            user=self.host,
            role=UserRole.Role.HOST,
        ).delete()
        self.assertFalse(
            is_listing_verification_valid(
                host_id=self.host.pk,
                listing_id=self.listing.pk,
            )
        )

    def test_eligibility_requires_current_contact_verification(self):
        update_user_email(self.host, "selector-changed-host@example.com")
        self.host.refresh_from_db()
        self.assertFalse(
            is_listing_verification_valid(
                host_id=self.host.pk,
                listing_id=self.listing.pk,
            )
        )

        ContactVerification.objects.filter(
            user=self.host,
            contact_type=ContactVerification.ContactType.EMAIL,
        ).update(verified_at=None)
        verify_contact(
            self.host,
            ContactVerification.ContactType.EMAIL,
        )
        ContactVerification.objects.filter(
            user=self.host,
            contact_type=ContactVerification.ContactType.PHONE,
        ).update(verified_at=None)
        self.assertFalse(
            is_listing_verification_valid(
                host_id=self.host.pk,
                listing_id=self.listing.pk,
            )
        )

    def test_eligibility_respects_expiry_boundary_and_revocation(self):
        identity = IdentityVerificationCheck.objects.get(case=self.case)
        authority = ListingAuthorizationCheck.objects.get(case=self.case)
        self.assertTrue(
            is_listing_verification_valid(
                host_id=self.host.pk,
                listing_id=self.listing.pk,
                at=identity.valid_until - timedelta(seconds=1),
            )
        )
        self.assertFalse(
            is_listing_verification_valid(
                host_id=self.host.pk,
                listing_id=self.listing.pk,
                at=identity.valid_until,
            )
        )
        self.assertFalse(
            is_listing_verification_valid(
                host_id=self.host.pk,
                listing_id=self.listing.pk,
                at=authority.valid_until,
            )
        )

        revoke_verification_check(
            staff=self.staff,
            case_id=self.case.pk,
            subject_type=HistorySubject.LISTING_AUTHORIZATION_CHECK,
            check_id=authority.pk,
            reason_code="revoked_for_test",
        )
        self.assertFalse(
            is_listing_verification_valid(
                host_id=self.host.pk,
                listing_id=self.listing.pk,
            )
        )

    def test_eligibility_respects_revoked_case(self):
        revoke_verification_case(
            staff=self.staff,
            case_id=self.case.pk,
            reason_code="revoked_for_test",
        )
        self.assertFalse(
            is_listing_verification_valid(
                host_id=self.host.pk,
                listing_id=self.listing.pk,
            )
        )

    def test_professional_requires_current_business_check(self):
        (
            host,
            _staff,
            case,
            listing,
        ) = create_eligible_listing_host(
            email="selector-professional@example.com",
            host_kind=HostKind.PROFESSIONAL,
        )
        self.assertTrue(
            is_listing_verification_valid(
                host_id=host.pk,
                listing_id=listing.pk,
            )
        )
        BusinessVerification.objects.filter(case=case).update(
            decided_at=timezone.now() - timedelta(days=2),
            valid_until=timezone.now() - timedelta(days=1),
        )
        self.assertFalse(
            is_listing_verification_valid(
                host_id=host.pk,
                listing_id=listing.pk,
            )
        )

    def test_case_selectors_return_host_cases(self):
        self.assertEqual(
            get_current_verification_case(host=self.host),
            self.case,
        )
        self.assertEqual(
            list(get_host_verification_cases(host=self.host)),
            [self.case],
        )
        revoke_verification_case(
            staff=self.staff,
            case_id=self.case.pk,
            reason_code="revoked_for_test",
        )
        self.assertIsNone(get_current_verification_case(host=self.host))
        self.assertEqual(
            list(get_host_verification_cases(host=self.host)),
            [self.case],
        )


class ListingsIntegrationTests(TestCase):
    def setUp(self):
        self.host = create_host("integration-host@example.com")
        self.staff = create_staff(
            "integration-staff@example.com",
            permissions=(
                STAFF_PERMISSION,
                MODERATE_LISTING_PERMISSION,
            ),
        )

    def test_listing_approval_stays_fail_closed_after_host_verification(self):
        verify_both_contacts(self.host)
        case = create_reviewed_case(self.host, self.staff)
        approve_check(
            staff=self.staff,
            case=case,
            subject_type=HistorySubject.IDENTITY_CHECK,
        )
        listing = Listing.objects.create(
            host=self.host,
            title="Pending stay",
            status=ListingStatus.PENDING_REVIEW,
        )
        approve_check(
            staff=self.staff,
            case=case,
            subject_type=HistorySubject.LISTING_AUTHORIZATION_CHECK,
            listing=listing,
            authority_basis=AuthorityBasis.OWNER,
        )
        approve_verification_case(staff=self.staff, case_id=case.pk)

        with self.assertRaises(ListingVerificationUnavailable):
            check_host_and_listing_verification(
                self.host.pk,
                listing.pk,
            )
        with self.assertRaises(ListingVerificationUnavailable):
            approve_listing(self.staff, listing.pk)

        listing.refresh_from_db()
        self.assertEqual(listing.status, ListingStatus.PENDING_REVIEW)
        self.assertFalse(
            ListingStatusHistory.objects.filter(
                listing=listing,
                action=ListingStatusHistory.Action.APPROVED,
            ).exists()
        )

    def test_unverified_host_listing_approval_is_blocked(self):
        listing = Listing.objects.create(
            host=self.host,
            title="Unverified stay",
            status=ListingStatus.PENDING_REVIEW,
        )
        with self.assertRaises(ListingVerificationUnavailable):
            approve_listing(self.staff, listing.pk)
        listing.refresh_from_db()
        self.assertEqual(listing.status, ListingStatus.PENDING_REVIEW)


class AuditHistoryImmutabilityServiceTests(TestCase):
    def setUp(self):
        self.host = create_host("audit-host@example.com")
        self.staff = create_staff("audit-staff@example.com")

    def test_service_transitions_append_ordered_history(self):
        case = create_reviewed_case(self.host, self.staff)
        verify_both_contacts(self.host)
        identity = approve_check(
            staff=self.staff,
            case=case,
            subject_type=HistorySubject.IDENTITY_CHECK,
        )
        approve_verification_case(staff=self.staff, case_id=case.pk)
        revoke_verification_case(
            staff=self.staff,
            case_id=case.pk,
            reason_code="audit_revoke",
        )

        events = list(
            VerificationStatusHistory.objects.filter(case=case)
            .order_by("created_at", "id")
            .values_list("event_type", "subject_type")
        )
        self.assertIn(
            (HistoryEvent.CASE_CREATED, HistorySubject.CASE),
            events,
        )
        self.assertIn(
            (HistoryEvent.CASE_SUBMITTED, HistorySubject.CASE),
            events,
        )
        self.assertIn(
            (HistoryEvent.REVIEW_STARTED, HistorySubject.CASE),
            events,
        )
        self.assertIn(
            (HistoryEvent.HOST_KIND_CONFIRMED, HistorySubject.CASE),
            events,
        )
        self.assertIn(
            (HistoryEvent.CHECK_REQUESTED, HistorySubject.IDENTITY_CHECK),
            events,
        )
        self.assertIn(
            (HistoryEvent.VERIFIED, HistorySubject.IDENTITY_CHECK),
            events,
        )
        self.assertIn(
            (HistoryEvent.VERIFIED, HistorySubject.CASE),
            events,
        )
        self.assertIn(
            (HistoryEvent.REVOKED, HistorySubject.CASE),
            events,
        )

        history = VerificationStatusHistory.objects.get(
            case=case,
            identity_check=identity,
            event_type=HistoryEvent.VERIFIED,
        )
        with self.assertRaises(TypeError):
            VerificationStatusHistory.objects.filter(pk=history.pk).update(
                reason_code="tampered"
            )
        with self.assertRaises(TypeError):
            history.delete()
        self.assertTrue(
            VerificationStatusHistory.objects.filter(pk=history.pk).exists()
        )

    def test_actor_and_reason_are_recorded_for_decisions(self):
        case = create_reviewed_case(self.host, self.staff)
        check = request_verification_check(
            staff=self.staff,
            case_id=case.pk,
            subject_type=HistorySubject.IDENTITY_CHECK,
        )
        start_check_review(
            staff=self.staff,
            case_id=case.pk,
            subject_type=HistorySubject.IDENTITY_CHECK,
            check_id=check.pk,
        )
        decide_manual_check(
            staff=self.staff,
            case_id=case.pk,
            subject_type=HistorySubject.IDENTITY_CHECK,
            check_id=check.pk,
            approved=False,
            reason_code="unreadable",
        )
        rejected_history = VerificationStatusHistory.objects.get(
            case=case,
            identity_check=check,
            event_type=HistoryEvent.REJECTED,
        )
        self.assertEqual(rejected_history.actor, self.staff)
        self.assertEqual(rejected_history.reason_code, "unreadable")
        self.assertEqual(rejected_history.previous_status, CheckStatus.IN_REVIEW)
        self.assertEqual(rejected_history.new_status, CheckStatus.REJECTED)


class TransactionRollbackTests(TransactionTestCase):
    def setUp(self):
        self.host = create_host("rollback-host@example.com")
        self.staff = create_staff("rollback-staff@example.com")
        self.case = create_reviewed_case(self.host, self.staff)

    def test_case_transition_rolls_back_when_history_fails(self):
        history_before = VerificationStatusHistory.objects.filter(
            case=self.case
        ).count()
        with patch(
            "apps.host_verification.services._record_case_history",
            side_effect=RuntimeError("audit failure"),
        ), self.assertRaises(RuntimeError):
            reject_verification_case(
                staff=self.staff,
                case_id=self.case.pk,
                reason_code="rollback_reason",
            )

        self.case.refresh_from_db()
        self.assertEqual(self.case.status, CaseStatus.IN_REVIEW)
        self.assertIsNone(self.case.closed_at)
        self.assertEqual(
            VerificationStatusHistory.objects.filter(case=self.case).count(),
            history_before,
        )

    def test_check_decision_rolls_back_when_history_fails(self):
        check = request_verification_check(
            staff=self.staff,
            case_id=self.case.pk,
            subject_type=HistorySubject.IDENTITY_CHECK,
        )
        start_check_review(
            staff=self.staff,
            case_id=self.case.pk,
            subject_type=HistorySubject.IDENTITY_CHECK,
            check_id=check.pk,
        )
        history_before = VerificationStatusHistory.objects.filter(
            case=self.case
        ).count()
        with patch(
            "apps.host_verification.checks._record_check_history",
            side_effect=RuntimeError("audit failure"),
        ), self.assertRaises(RuntimeError):
            decide_manual_check(
                staff=self.staff,
                case_id=self.case.pk,
                subject_type=HistorySubject.IDENTITY_CHECK,
                check_id=check.pk,
                approved=True,
                valid_until=future(),
            )

        check.refresh_from_db()
        self.assertEqual(check.status, CheckStatus.IN_REVIEW)
        self.assertIsNone(check.decided_at)
        self.assertIsNone(check.valid_until)
        self.assertEqual(
            VerificationStatusHistory.objects.filter(case=self.case).count(),
            history_before,
        )


@skipUnless(
    connection.vendor == "postgresql",
    "Row lock concurrency tests require PostgreSQL.",
)
class VerificationConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.host = create_host("race-host@example.com")
        self.staff_a = create_staff("race-staff-a@example.com")
        self.staff_b = create_staff("race-staff-b@example.com")

    def _run_parallel(self, first, second):
        barrier = Barrier(2)

        def run(operation):
            try:
                connections.close_all()
                barrier.wait(timeout=10)
                try:
                    return operation()
                except (
                    InvalidVerificationState,
                    VerificationNotFound,
                    VerificationAuthorizationError,
                    VerificationValidationError,
                ) as error:
                    return ("stale", type(error).__name__)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as executor:
            return list(executor.map(run, (first, second)))

    def test_concurrent_case_creation_allows_one_current_case(self):
        host_id = self.host.pk

        def create():
            actors = [
                User.objects.get(pk=host_id),
            ]
            case = create_verification_case(
                host=actors[0],
                host_kind=HostKind.INDIVIDUAL,
            )
            return ("created", case.pk)

        results = self._run_parallel(create, create)
        self.assertEqual(
            sum(result[0] == "created" for result in results),
            1,
        )
        self.assertEqual(
            HostVerificationCase.objects.filter(
                host=self.host,
                status__in=(
                    CaseStatus.DRAFT,
                    CaseStatus.SUBMITTED,
                    CaseStatus.IN_REVIEW,
                    CaseStatus.ACTION_REQUIRED,
                    CaseStatus.VERIFIED,
                ),
            ).count(),
            1,
        )
        self.assertEqual(
            VerificationStatusHistory.objects.filter(
                event_type=HistoryEvent.CASE_CREATED
            ).count(),
            1,
        )

    def test_concurrent_approve_and_reject_allow_only_one_transition(self):
        verify_both_contacts(self.host)
        case = create_reviewed_case(self.host, self.staff_a)
        approve_check(
            staff=self.staff_a,
            case=case,
            subject_type=HistorySubject.IDENTITY_CHECK,
        )
        case_id = case.pk
        staff_a_id = self.staff_a.pk
        staff_b_id = self.staff_b.pk

        def approve():
            staff = User.objects.get(pk=staff_a_id)
            return (
                "approved",
                approve_verification_case(
                    staff=staff,
                    case_id=case_id,
                ).status,
            )

        def reject():
            staff = User.objects.get(pk=staff_b_id)
            return (
                "rejected",
                reject_verification_case(
                    staff=staff,
                    case_id=case_id,
                    reason_code="race_reason",
                ).status,
            )

        results = self._run_parallel(approve, reject)
        self.assertEqual(
            sum(result[0] != "stale" for result in results),
            1,
        )
        case.refresh_from_db()
        self.assertIn(
            case.status,
            (CaseStatus.VERIFIED, CaseStatus.REJECTED),
        )
        terminal_events = VerificationStatusHistory.objects.filter(
            case=case,
            subject_type=HistorySubject.CASE,
            event_type__in=(HistoryEvent.VERIFIED, HistoryEvent.REJECTED),
        ).count()
        self.assertEqual(terminal_events, 1)

    def test_concurrent_check_requests_allow_one_current_check(self):
        case = create_reviewed_case(self.host, self.staff_a)
        case_id = case.pk
        staff_a_id = self.staff_a.pk
        staff_b_id = self.staff_b.pk

        def request(staff_id):
            staff = User.objects.get(pk=staff_id)
            return request_verification_check(
                staff=staff,
                case_id=case_id,
                subject_type=HistorySubject.IDENTITY_CHECK,
            ).attempt_number

        results = self._run_parallel(
            lambda: request(staff_a_id),
            lambda: request(staff_b_id),
        )
        self.assertEqual(
            sum(isinstance(result, int) for result in results),
            1,
        )
        self.assertEqual(
            sum(result == 1 for result in results),
            1,
        )
        self.assertEqual(
            IdentityVerificationCheck.objects.filter(case=case).count(),
            1,
        )
        self.assertEqual(
            VerificationStatusHistory.objects.filter(
                case=case,
                event_type=HistoryEvent.CHECK_REQUESTED,
            ).count(),
            1,
        )

    def test_concurrent_check_decisions_apply_once(self):
        case = create_reviewed_case(self.host, self.staff_a)
        check = request_verification_check(
            staff=self.staff_a,
            case_id=case.pk,
            subject_type=HistorySubject.IDENTITY_CHECK,
        )
        start_check_review(
            staff=self.staff_a,
            case_id=case.pk,
            subject_type=HistorySubject.IDENTITY_CHECK,
            check_id=check.pk,
        )
        case_id = case.pk
        check_id = check.pk
        staff_a_id = self.staff_a.pk
        staff_b_id = self.staff_b.pk
        valid_until = future()

        def decide(staff_id):
            staff = User.objects.get(pk=staff_id)
            return decide_manual_check(
                staff=staff,
                case_id=case_id,
                subject_type=HistorySubject.IDENTITY_CHECK,
                check_id=check_id,
                approved=True,
                valid_until=valid_until,
            ).status

        results = self._run_parallel(
            lambda: decide(staff_a_id),
            lambda: decide(staff_b_id),
        )
        self.assertEqual(
            sum(result == CheckStatus.VERIFIED for result in results),
            1,
        )
        check.refresh_from_db()
        self.assertEqual(check.status, CheckStatus.VERIFIED)
        self.assertEqual(
            VerificationStatusHistory.objects.filter(
                case=case,
                identity_check=check,
                event_type=HistoryEvent.VERIFIED,
            ).count(),
            1,
        )
