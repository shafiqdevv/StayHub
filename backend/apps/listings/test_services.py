from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth.models import Permission
from django.db import (
    DatabaseError,
    IntegrityError,
    close_old_connections,
    connection,
    connections,
    transaction,
)
from django.test import TestCase, TransactionTestCase

from apps.accounts.models import User, UserRole

from .exceptions import (
    InvalidListingState,
    ListingAuthorizationError,
    ListingValidationError,
    ListingVerificationRequired,
    ListingVerificationUnavailable,
)
from .models import (
    Listing,
    ListingAddress,
    ListingPhoto,
    ListingRules,
    ListingStatus,
    ListingStatusHistory,
)
from .services import (
    add_listing_photo,
    approve_listing,
    archive_listing,
    create_draft_listing,
    reinstate_listing,
    reject_listing,
    remove_listing_photo,
    submit_listing_for_review,
    suspend_listing,
    update_listing,
    update_listing_address,
    update_listing_photo,
    update_listing_rules,
)
from .validators import validate_publication_completeness
from .verification import VerificationResult


def _listing_fields():
    return {
        "title": "Quiet City Apartment",
        "description": "A comfortable place for a short stay.",
        "accommodation_type": "apartment",
        "booking_mode": "request",
        "max_guests": 4,
        "bedrooms": 2,
        "beds": 2,
        "bathrooms": Decimal("1.5"),
        "nightly_price": Decimal("125.00"),
        "currency": "EUR",
        "cancellation_policy": "moderate",
    }


def _complete_listing(host, create_service=False):
    fields = _listing_fields()
    if create_service:
        listing = create_draft_listing(host, fields)
    else:
        listing = Listing.objects.create(host=host, **fields)
    ListingAddress.objects.create(
        listing=listing,
        country="FR",
        city="Paris",
        postal_code="75001",
        street_address="1 Rue Exemple",
    )
    ListingRules.objects.create(listing=listing)
    for photo_number in range(5):
        ListingPhoto.objects.create(
            listing=listing,
            storage_key=f"listings/{listing.pk}/{photo_number}.jpg",
            is_cover=photo_number == 0,
        )
    return listing


class ListingServiceTests(TestCase):
    def setUp(self):
        self.host = User.objects.create_user(
            email="service-host@example.com",
            password="test-password",
            first_name="Service",
            last_name="Host",
        )
        UserRole.objects.create(user=self.host, role=UserRole.Role.HOST)
        self.staff = self._make_staff("moderator@example.com", "moderate_listing")
        self.suspension_staff = self._make_staff(
            "suspension@example.com",
            "suspend_listing",
        )

    def _make_staff(self, email, codename):
        staff = User.objects.create_user(
            email=email,
            password="test-password",
            first_name="Staff",
            last_name="Member",
            is_staff=True,
        )
        permission = Permission.objects.get(
            content_type__app_label="listings",
            codename=codename,
        )
        staff.user_permissions.add(permission)
        return staff

    def test_create_draft_requires_host_role_and_records_creation(self):
        listing = create_draft_listing(self.host)

        self.assertEqual(listing.status, ListingStatus.DRAFT)
        self.assertEqual(listing.host_id, self.host.pk)
        self.assertEqual(
            listing.status_history.get().action,
            ListingStatusHistory.Action.CREATED,
        )
        self.assertIsNone(listing.status_history.get().previous_status)

        guest = User.objects.create_user(
            email="service-guest@example.com",
            password="test-password",
            first_name="Service",
            last_name="Guest",
        )
        with self.assertRaises(ListingAuthorizationError):
            create_draft_listing(guest)
        with self.assertRaises(ListingValidationError):
            create_draft_listing(self.host, {"host": guest})

    def test_host_can_edit_own_draft_and_rejected_listing(self):
        listing = create_draft_listing(self.host)
        updated = update_listing(self.host, listing.pk, {"title": "Updated"})
        self.assertEqual(updated.title, "Updated")

        listing.status = ListingStatus.REJECTED
        listing.save(update_fields=("status",))
        updated = update_listing(self.host, listing.pk, {"title": "Revised"})
        self.assertEqual(updated.status, ListingStatus.REJECTED)
        self.assertEqual(updated.title, "Revised")

    def test_editing_enforces_owner_state_archive_and_field_allowlist(self):
        listing = create_draft_listing(self.host)
        other_host = User.objects.create_user(
            email="other-service-host@example.com",
            password="test-password",
            first_name="Other",
            last_name="Host",
        )
        UserRole.objects.create(user=other_host, role=UserRole.Role.HOST)
        with self.assertRaises(ListingAuthorizationError):
            update_listing(other_host, listing.pk, {"title": "No access"})
        with self.assertRaises(ListingValidationError):
            update_listing(self.host, listing.pk, {"status": ListingStatus.APPROVED})

        for status in (
            ListingStatus.PENDING_REVIEW,
            ListingStatus.APPROVED,
            ListingStatus.SUSPENDED,
        ):
            listing.status = status
            listing.save(update_fields=("status",))
            with self.subTest(status=status), self.assertRaises(InvalidListingState):
                update_listing(self.host, listing.pk, {"title": "Blocked"})

        listing.status = ListingStatus.DRAFT
        listing.save(update_fields=("status",))
        archive_listing(self.host, listing.pk)
        with self.assertRaises(InvalidListingState):
            update_listing(self.host, listing.pk, {"title": "Archived"})

    def test_related_content_services_share_owner_and_state_rules(self):
        listing = create_draft_listing(self.host)
        address = update_listing_address(
            self.host,
            listing.pk,
            {"city": "Lyon", "country": "FR"},
        )
        rules = update_listing_rules(
            self.host,
            listing.pk,
            {"min_nights": 2},
        )
        photo = add_listing_photo(
            self.host,
            listing.pk,
            {"storage_key": "listings/service/photo.jpg", "is_cover": True},
        )
        self.assertEqual(address.city, "Lyon")
        self.assertEqual(rules.min_nights, 2)
        self.assertTrue(photo.is_cover)

        replacement = add_listing_photo(
            self.host,
            listing.pk,
            {"storage_key": "listings/service/new-cover.jpg", "is_cover": True},
        )
        photo.refresh_from_db()
        self.assertFalse(photo.is_cover)
        self.assertTrue(replacement.is_cover)
        updated = update_listing_photo(
            self.host,
            listing.pk,
            replacement.pk,
            {"caption": "Main room"},
        )
        self.assertEqual(updated.caption, "Main room")
        remove_listing_photo(self.host, listing.pk, replacement.pk)
        self.assertFalse(ListingPhoto.objects.filter(pk=replacement.pk).exists())

    def test_listing_address_and_price_updates_validate_domain_fields(self):
        listing = create_draft_listing(self.host)
        with self.assertRaises(ListingValidationError):
            update_listing(self.host, listing.pk, {"nightly_price": Decimal(-1)})
        with self.assertRaises(ListingValidationError):
            update_listing_address(self.host, listing.pk, {"country": "fr"})

    def test_submission_checks_required_listing_address_rules_and_photos(self):
        listing = _complete_listing(self.host)
        submitted = submit_listing_for_review(self.host, listing.pk)
        self.assertEqual(submitted.status, ListingStatus.PENDING_REVIEW)
        history = listing.status_history.get(action=ListingStatusHistory.Action.SUBMITTED)
        self.assertEqual(history.previous_status, ListingStatus.DRAFT)
        self.assertEqual(history.new_status, ListingStatus.PENDING_REVIEW)

    def test_submission_reports_missing_content_without_transition(self):
        listing = create_draft_listing(self.host)
        with self.assertRaises(ListingValidationError) as raised:
            submit_listing_for_review(self.host, listing.pk)
        self.assertIn("address", raised.exception.errors)
        self.assertIn("rules", raised.exception.errors)
        self.assertIn("photos", raised.exception.errors)
        listing.refresh_from_db()
        self.assertEqual(listing.status, ListingStatus.DRAFT)

    def test_submission_checks_price_address_and_cover_requirements(self):
        listing = _complete_listing(self.host)
        listing.nightly_price = None
        listing.save(update_fields=("nightly_price",))
        address = listing.address
        address.street_address = None
        address.save(update_fields=("street_address", "updated_at"))
        ListingPhoto.objects.filter(listing=listing, is_cover=True).update(
            is_cover=False
        )
        with self.assertRaises(ListingValidationError) as raised:
            submit_listing_for_review(self.host, listing.pk)
        self.assertIn("nightly_price", raised.exception.errors)
        self.assertIn("address.street_address", raised.exception.errors)
        self.assertIn("photos.cover", raised.exception.errors)

    def test_submission_requires_positive_nightly_price(self):
        zero_price_listing = _complete_listing(self.host)
        zero_price_listing.nightly_price = Decimal(0)
        zero_price_listing.save(update_fields=("nightly_price",))
        with self.assertRaises(ListingValidationError) as raised:
            submit_listing_for_review(self.host, zero_price_listing.pk)
        self.assertIn("nightly_price", raised.exception.errors)

        negative_price_listing = _complete_listing(self.host)
        negative_price_listing.nightly_price = Decimal(-1)
        with self.assertRaises(ListingValidationError) as raised:
            validate_publication_completeness(negative_price_listing)
        self.assertIn("nightly_price", raised.exception.errors)

        positive_price_listing = _complete_listing(self.host)
        submitted = submit_listing_for_review(
            self.host,
            positive_price_listing.pk,
        )
        self.assertEqual(submitted.status, ListingStatus.PENDING_REVIEW)

    def test_submission_accepts_only_configured_publication_currency(self):
        listing = _complete_listing(self.host)
        listing.currency = "USD"
        listing.save(update_fields=("currency",))

        with self.assertRaises(ListingValidationError) as raised:
            submit_listing_for_review(self.host, listing.pk)
        self.assertIn("currency", raised.exception.errors)

        listing.currency = "EUR"
        listing.save(update_fields=("currency",))
        submitted = submit_listing_for_review(self.host, listing.pk)
        self.assertEqual(submitted.status, ListingStatus.PENDING_REVIEW)

    def test_zero_accommodation_counts_are_valid_when_present(self):
        listing = _complete_listing(self.host)
        listing.bedrooms = 0
        listing.beds = 0
        listing.bathrooms = Decimal(0)
        listing.save(update_fields=("bedrooms", "beds", "bathrooms"))

        submitted = submit_listing_for_review(self.host, listing.pk)
        self.assertEqual(submitted.status, ListingStatus.PENDING_REVIEW)

    def test_submission_rejects_fewer_than_five_photos(self):
        listing = _complete_listing(self.host)
        listing.photos.order_by("pk").last().delete()
        with self.assertRaises(ListingValidationError) as raised:
            submit_listing_for_review(self.host, listing.pk)
        self.assertIn("photos", raised.exception.errors)

    def test_rejected_listing_can_be_resubmitted_after_completeness_validation(self):
        listing = _complete_listing(self.host)
        listing.status = ListingStatus.REJECTED
        listing.save(update_fields=("status",))
        submitted = submit_listing_for_review(self.host, listing.pk)
        self.assertEqual(submitted.status, ListingStatus.PENDING_REVIEW)

    def test_forbidden_transition_sources_are_rejected(self):
        listing = create_draft_listing(self.host)
        with self.assertRaises(InvalidListingState):
            approve_listing(self.staff, listing.pk)
        with self.assertRaises(InvalidListingState):
            reject_listing(self.staff, listing.pk, "Needs changes")
        with self.assertRaises(InvalidListingState):
            suspend_listing(self.suspension_staff, listing.pk, "Policy")
        with self.assertRaises(InvalidListingState):
            reinstate_listing(self.suspension_staff, listing.pk)
        listing.status = ListingStatus.APPROVED
        listing.save(update_fields=("status",))
        with self.assertRaises(InvalidListingState):
            submit_listing_for_review(self.host, listing.pk)

    def test_approval_requires_staff_permission_and_both_verification_checks(self):
        listing = _complete_listing(self.host)
        listing.status = ListingStatus.PENDING_REVIEW
        listing.save(update_fields=("status",))

        with self.assertRaises(ListingAuthorizationError):
            approve_listing(self.host, listing.pk)

        with patch(
            "apps.listings.services.check_host_and_listing_verification",
            return_value=VerificationResult(True, False),
        ), self.assertRaises(ListingVerificationRequired):
            approve_listing(self.staff, listing.pk)

        with patch(
            "apps.listings.services.check_host_and_listing_verification",
            side_effect=ListingVerificationUnavailable("Unavailable"),
        ), self.assertRaises(ListingVerificationUnavailable):
            approve_listing(self.staff, listing.pk)

        with patch(
            "apps.listings.services.check_host_and_listing_verification",
            return_value=None,
        ), self.assertRaises(ListingVerificationRequired):
            approve_listing(self.staff, listing.pk)

        with patch(
            "apps.listings.services.check_host_and_listing_verification",
            return_value=VerificationResult(True, True),
        ):
            approved = approve_listing(self.staff, listing.pk)
        self.assertEqual(approved.status, ListingStatus.APPROVED)
        self.assertEqual(
            listing.status_history.get(action=ListingStatusHistory.Action.APPROVED).actor,
            self.staff,
        )

    def test_rejection_requires_staff_permission_pending_state_and_reason(self):
        listing = _complete_listing(self.host)
        listing.status = ListingStatus.PENDING_REVIEW
        listing.save(update_fields=("status",))

        with self.assertRaises(ListingValidationError):
            reject_listing(self.staff, listing.pk, "  ")
        with self.assertRaises(ListingAuthorizationError):
            reject_listing(self.suspension_staff, listing.pk, "Needs changes")

        rejected = reject_listing(self.staff, listing.pk, " Missing details ")
        self.assertEqual(rejected.status, ListingStatus.REJECTED)
        self.assertEqual(
            listing.status_history.get(action=ListingStatusHistory.Action.REJECTED).reason,
            "Missing details",
        )
        with self.assertRaises(InvalidListingState):
            reject_listing(self.staff, listing.pk, "Again")

    def test_suspend_and_reinstate_require_permissions_reasons_and_verification(self):
        listing = _complete_listing(self.host)
        listing.status = ListingStatus.APPROVED
        listing.save(update_fields=("status",))

        with self.assertRaises(ListingValidationError):
            suspend_listing(self.suspension_staff, listing.pk, "  ")
        with self.assertRaises(ListingAuthorizationError):
            suspend_listing(self.staff, listing.pk, "Policy")

        suspended = suspend_listing(
            self.suspension_staff,
            listing.pk,
            "Policy violation",
        )
        self.assertEqual(suspended.status, ListingStatus.SUSPENDED)
        with patch(
            "apps.listings.services.check_host_and_listing_verification",
            return_value=VerificationResult(True, False),
        ), self.assertRaises(ListingVerificationRequired):
            reinstate_listing(self.suspension_staff, listing.pk)
        with patch(
            "apps.listings.services.check_host_and_listing_verification",
            return_value=VerificationResult(True, True),
        ):
            reinstated = reinstate_listing(self.suspension_staff, listing.pk)
        self.assertEqual(reinstated.status, ListingStatus.APPROVED)

    def test_archive_only_allows_host_owned_draft_or_rejected_listings(self):
        listing = create_draft_listing(self.host)
        archived = archive_listing(self.host, listing.pk, "No longer offered")
        self.assertEqual(archived.status, ListingStatus.DRAFT)
        self.assertIsNotNone(archived.archived_at)
        history = listing.status_history.get(action=ListingStatusHistory.Action.ARCHIVED)
        self.assertEqual(history.previous_status, ListingStatus.DRAFT)
        self.assertEqual(history.new_status, ListingStatus.DRAFT)
        self.assertEqual(history.reason, "No longer offered")
        with self.assertRaises(InvalidListingState):
            submit_listing_for_review(self.host, listing.pk)

        rejected = create_draft_listing(self.host)
        rejected.status = ListingStatus.REJECTED
        rejected.save(update_fields=("status",))
        archived_rejected = archive_listing(self.host, rejected.pk)
        self.assertIsNotNone(archived_rejected.archived_at)

        for status in (
            ListingStatus.PENDING_REVIEW,
            ListingStatus.APPROVED,
            ListingStatus.SUSPENDED,
        ):
            blocked = Listing.objects.create(host=self.host, status=status)
            with self.subTest(status=status), self.assertRaises(InvalidListingState):
                archive_listing(self.host, blocked.pk)

    def test_status_history_is_append_only_and_actor_deletion_preserves_record(self):
        listing = create_draft_listing(self.host)
        history = listing.status_history.get()
        history.reason = "changed"
        with self.assertRaises(TypeError):
            history.save()
        with self.assertRaises(TypeError):
            history.delete()
        with self.assertRaises(TypeError):
            ListingStatusHistory.objects.filter(pk=history.pk).update(
                reason="changed"
            )
        with self.assertRaises(TypeError):
            ListingStatusHistory.objects.filter(pk=history.pk).update(
                actor=None
            )
        with self.assertRaises(TypeError):
            ListingStatusHistory.objects.filter(pk=history.pk).delete()

        staff_history = ListingStatusHistory.objects.create(
            listing=listing,
            actor=self.staff,
            action=ListingStatusHistory.Action.SUBMITTED,
            previous_status=ListingStatus.DRAFT,
            new_status=ListingStatus.PENDING_REVIEW,
        )
        original_created_at = staff_history.created_at
        self.staff.delete()
        staff_history.refresh_from_db()
        self.assertIsNone(staff_history.actor_id)
        self.assertEqual(staff_history.action, ListingStatusHistory.Action.SUBMITTED)
        self.assertEqual(staff_history.created_at, original_created_at)

    def test_transition_and_history_creation_roll_back_together(self):
        listing = _complete_listing(self.host)
        with patch(
            "apps.listings.services._append_history",
            side_effect=RuntimeError("history write failed"),
        ), self.assertRaisesMessage(RuntimeError, "history write failed"):
            submit_listing_for_review(self.host, listing.pk)
        listing.refresh_from_db()
        self.assertEqual(listing.status, ListingStatus.DRAFT)
        self.assertFalse(
            listing.status_history.filter(
                action=ListingStatusHistory.Action.SUBMITTED
            ).exists()
        )

    @skipUnless(
        connection.vendor == "postgresql",
        "History constraints are validated against PostgreSQL.",
    )
    def test_history_database_constraints_and_indexes(self):
        listing = create_draft_listing(self.host)
        with self.assertRaises(IntegrityError), transaction.atomic():
            ListingStatusHistory.objects.create(
                listing=listing,
                action="unknown",
                previous_status=ListingStatus.DRAFT,
                new_status=ListingStatus.PENDING_REVIEW,
            )
        with self.assertRaises(IntegrityError), transaction.atomic():
            ListingStatusHistory.objects.create(
                listing=listing,
                action=ListingStatusHistory.Action.REJECTED,
                previous_status=ListingStatus.PENDING_REVIEW,
                new_status=ListingStatus.REJECTED,
            )
        with self.assertRaises(IntegrityError), transaction.atomic():
            ListingStatusHistory.objects.create(
                listing=listing,
                action=ListingStatusHistory.Action.SUBMITTED,
                previous_status=ListingStatus.APPROVED,
                new_status=ListingStatus.PENDING_REVIEW,
            )
        self.assertEqual(
            {tuple(index.fields) for index in ListingStatusHistory._meta.indexes},
            {("listing", "created_at"), ("action", "created_at")},
        )

    @skipUnless(
        connection.vendor == "postgresql",
        "Audit immutability trigger requires PostgreSQL.",
    )
    def test_database_trigger_rejects_history_updates_and_deletes(self):
        listing = create_draft_listing(self.host)
        history = listing.status_history.get()

        with (
            self.assertRaises(DatabaseError),
            transaction.atomic(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                "UPDATE listing_status_history "
                "SET reason = %s WHERE id = %s",
                ["tampered", history.pk],
            )

        with (
            self.assertRaises(DatabaseError),
            transaction.atomic(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                "UPDATE listing_status_history "
                "SET actor_id = NULL WHERE id = %s",
                [history.pk],
            )

        with (
            self.assertRaises(DatabaseError),
            transaction.atomic(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                "DELETE FROM listing_status_history WHERE id = %s",
                [history.pk],
            )

        self.assertTrue(
            ListingStatusHistory.objects.filter(pk=history.pk).exists()
        )

        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT confdeltype FROM pg_constraint "
                "WHERE conname = %s",
                ["listing_status_history_actor_id_df40f22b_fk_users_id"],
            )
            self.assertEqual(cursor.fetchone()[0], "n")


class ListingConcurrencyTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        self.host = User.objects.create_user(
            email="concurrent-host@example.com",
            password="test-password",
            first_name="Concurrent",
            last_name="Host",
        )
        UserRole.objects.create(user=self.host, role=UserRole.Role.HOST)
        self.staff = User.objects.create_user(
            email="concurrent-staff@example.com",
            password="test-password",
            first_name="Concurrent",
            last_name="Staff",
            is_staff=True,
        )
        permission = Permission.objects.get(
            content_type__app_label="listings",
            codename="moderate_listing",
        )
        self.staff.user_permissions.add(permission)
        self.listing = create_draft_listing(self.host)
        self.listing.status = ListingStatus.PENDING_REVIEW
        self.listing.save(update_fields=("status",))

    @skipUnless(
        connection.vendor == "postgresql",
        "select_for_update concurrency requires PostgreSQL.",
    )
    def test_concurrent_approval_and_rejection_allow_only_one_transition(self):
        start = Barrier(2)

        def approve():
            try:
                close_old_connections()
                actor = User.objects.get(pk=self.staff.pk)
                start.wait(timeout=10)
                try:
                    approve_listing(actor, self.listing.pk)
                    return "approved"
                except InvalidListingState:
                    return "stale"
            finally:
                connections.close_all()

        def reject():
            try:
                close_old_connections()
                actor = User.objects.get(pk=self.staff.pk)
                start.wait(timeout=10)
                try:
                    reject_listing(actor, self.listing.pk, "Needs changes")
                    return "rejected"
                except InvalidListingState:
                    return "stale"
            finally:
                connections.close_all()

        with patch(
            "apps.listings.services.check_host_and_listing_verification",
            return_value=VerificationResult(True, True),
        ), ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda fn: fn(), (approve, reject)))

        self.listing.refresh_from_db()
        self.assertEqual(sum(result != "stale" for result in results), 1)
        self.assertIn(
            self.listing.status,
            (ListingStatus.APPROVED, ListingStatus.REJECTED),
        )
        self.assertEqual(
            self.listing.status_history.filter(
                action__in=(
                    ListingStatusHistory.Action.APPROVED,
                    ListingStatusHistory.Action.REJECTED,
                )
            ).count(),
            1,
        )
