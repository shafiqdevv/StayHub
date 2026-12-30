import uuid
from datetime import timedelta
from unittest import skipUnless

from django.contrib import admin
from django.core.exceptions import ValidationError
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from apps.accounts.models import User, UserRole
from apps.listings.models import Listing

from .models import (
    AuthorityBasis,
    BusinessVerification,
    CaseStatus,
    CheckStatus,
    DecisionSource,
    DocumentPurpose,
    DocumentStatus,
    HistoryEvent,
    HistorySubject,
    HostKind,
    HostVerificationCase,
    IdentityVerificationCheck,
    ListingAuthorizationCheck,
    VerificationDocument,
    VerificationStatusHistory,
)


def create_host(email):
    user = User.objects.create_user(
        email=email,
        password="test-password",
        first_name="Verification",
        last_name="Host",
    )
    UserRole.objects.create(user=user, role=UserRole.Role.HOST)
    return user


def create_case(host, host_kind=HostKind.INDIVIDUAL):
    return HostVerificationCase.objects.create(
        host=host,
        host_kind=host_kind,
        business_subject_key=(
            uuid.uuid4() if host_kind == HostKind.PROFESSIONAL else None
        ),
    )


def create_verified_fields(**extra):
    now = timezone.now()
    return {
        "status": CheckStatus.VERIFIED,
        "decision_source": DecisionSource.MANUAL,
        "decided_at": now,
        "valid_until": now + timedelta(days=1),
        **extra,
    }


class HostVerificationModelTests(TestCase):
    def setUp(self):
        self.host = create_host("model-host@example.com")
        self.case = create_case(self.host)

    def test_exact_table_names_uuid_keys_and_foreign_key_policies(self):
        expected_tables = {
            HostVerificationCase: "host_verification_cases",
            IdentityVerificationCheck: "identity_verification_checks",
            BusinessVerification: "business_verifications",
            VerificationDocument: "verification_documents",
            ListingAuthorizationCheck: "listing_authorization_checks",
            VerificationStatusHistory: "verification_status_history",
        }
        for model, table_name in expected_tables.items():
            with self.subTest(model=model.__name__):
                self.assertEqual(model._meta.db_table, table_name)
                self.assertEqual(model._meta.pk.get_internal_type(), "UUIDField")

        self.assertEqual(
            HostVerificationCase._meta.get_field("host").remote_field.on_delete.__name__,
            "PROTECT",
        )
        self.assertEqual(
            IdentityVerificationCheck._meta.get_field(
                "case"
            ).remote_field.on_delete.__name__,
            "PROTECT",
        )
        self.assertEqual(
            ListingAuthorizationCheck._meta.get_field(
                "listing"
            ).remote_field.on_delete.__name__,
            "PROTECT",
        )
        self.assertEqual(
            VerificationStatusHistory._meta.get_field(
                "actor"
            ).remote_field.on_delete.__name__,
            "DO_NOTHING",
        )

    def test_host_kind_and_case_status_timestamp_constraints(self):
        with self.assertRaises(ValidationError):
            HostVerificationCase(
                host=self.host,
                host_kind=HostKind.INDIVIDUAL,
                business_subject_key=uuid.uuid4(),
            ).full_clean()

        professional_case = HostVerificationCase(
            host=self.host,
            host_kind=HostKind.PROFESSIONAL,
        )
        with self.assertRaises(ValidationError):
            professional_case.full_clean()

        with self.assertRaises(IntegrityError), transaction.atomic():
            HostVerificationCase.objects.create(
                host=self.host,
                host_kind=HostKind.INDIVIDUAL,
                status=CaseStatus.VERIFIED,
            )

    def test_business_attempts_are_bound_to_one_professional_case_subject(self):
        professional_host = create_host("professional-host@example.com")
        professional_case = create_case(
            professional_host,
            HostKind.PROFESSIONAL,
        )
        check = BusinessVerification(
            case=professional_case,
            business_subject_key=professional_case.business_subject_key,
            attempt_number=1,
        )
        check.full_clean()

        check.business_subject_key = uuid.uuid4()
        with self.assertRaises(ValidationError):
            check.full_clean()

        with self.assertRaises(IntegrityError), transaction.atomic():
            BusinessVerification.objects.create(
                case=self.case,
                business_subject_key=uuid.uuid4(),
                attempt_number=1,
            )

    def test_document_key_and_deletion_metadata_validation(self):
        document = VerificationDocument(
            case=self.case,
            purpose=DocumentPurpose.IDENTITY,
            storage_key="https://example.invalid/document",
            media_type="application/pdf",
            byte_size=100,
        )
        with self.assertRaises(ValidationError):
            document.full_clean()

        with self.assertRaises(IntegrityError), transaction.atomic():
            VerificationDocument.objects.create(
                case=self.case,
                purpose=DocumentPurpose.IDENTITY,
                status=DocumentStatus.DELETED,
                storage_key=None,
                deleted_at=None,
                media_type="application/pdf",
                byte_size=100,
            )

    def test_history_subject_must_match_exactly_one_case_child(self):
        check = IdentityVerificationCheck.objects.create(
            case=self.case,
            attempt_number=1,
        )
        history = VerificationStatusHistory(
            case=self.case,
            subject_type=HistorySubject.IDENTITY_CHECK,
            identity_check=check,
            event_type=HistoryEvent.CHECK_REQUESTED,
            new_status=CheckStatus.PENDING,
        )
        history.full_clean()

        history.business_verification = BusinessVerification(
            case=self.case,
            business_subject_key=uuid.uuid4(),
            attempt_number=1,
        )
        with self.assertRaises(ValidationError):
            history.full_clean()

    def test_status_history_manager_rejects_application_updates_and_deletes(self):
        history = VerificationStatusHistory.objects.create(
            case=self.case,
            subject_type=HistorySubject.CASE,
            event_type=HistoryEvent.CASE_CREATED,
            new_status=CaseStatus.DRAFT,
        )
        with self.assertRaises(TypeError):
            VerificationStatusHistory.objects.filter(pk=history.pk).update(
                reason_code="changed"
            )
        with self.assertRaises(TypeError):
            VerificationStatusHistory.objects.filter(pk=history.pk).delete()
        with self.assertRaises(TypeError):
            history.delete()


@skipUnless(
    connection.vendor == "postgresql",
    "Host Verification constraints require PostgreSQL.",
)
class HostVerificationPostgreSQLTests(TestCase):
    def setUp(self):
        self.host = create_host("postgres-host@example.com")
        self.case = create_case(self.host)
        self.listing = Listing.objects.create(host=self.host, title="Private stay")

    def test_only_one_current_case_per_host_but_terminal_history_is_preserved(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            create_case(self.host)

        now = timezone.now()
        HostVerificationCase.objects.filter(pk=self.case.pk).update(
            status=CaseStatus.WITHDRAWN,
            submitted_at=now,
            closed_at=now,
        )
        replacement = create_case(self.host)
        self.assertNotEqual(replacement.pk, self.case.pk)
        self.assertTrue(
            HostVerificationCase.objects.filter(pk=self.case.pk).exists()
        )

    def test_only_one_current_check_per_case_and_attempt_history_is_retained(self):
        IdentityVerificationCheck.objects.create(
            case=self.case,
            attempt_number=1,
            **create_verified_fields(),
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            IdentityVerificationCheck.objects.create(
                case=self.case,
                attempt_number=2,
            )

        now = timezone.now()
        IdentityVerificationCheck.objects.filter(
            case=self.case,
            attempt_number=1,
        ).update(
            status=CheckStatus.EXPIRED,
            valid_until=now - timedelta(seconds=1),
            decided_at=now,
        )
        replacement = IdentityVerificationCheck.objects.create(
            case=self.case,
            attempt_number=2,
        )
        self.assertEqual(replacement.attempt_number, 2)
        self.assertEqual(
            IdentityVerificationCheck.objects.filter(case=self.case).count(),
            2,
        )

    def test_expired_authority_must_leave_active_index_before_replacement(self):
        now = timezone.now()
        expired = ListingAuthorizationCheck.objects.create(
            case=self.case,
            listing=self.listing,
            host=self.host,
            authority_basis=AuthorityBasis.OWNER,
            attempt_number=1,
            status=CheckStatus.VERIFIED,
            decision_source=DecisionSource.MANUAL,
            decided_at=now - timedelta(days=2),
            valid_until=now - timedelta(days=1),
        )
        self.assertLessEqual(expired.valid_until, timezone.now())

        with self.assertRaises(IntegrityError), transaction.atomic():
            ListingAuthorizationCheck.objects.create(
                case=self.case,
                listing=self.listing,
                host=self.host,
                authority_basis=AuthorityBasis.OWNER,
                attempt_number=2,
            )

        ListingAuthorizationCheck.objects.filter(pk=expired.pk).update(
            status=CheckStatus.EXPIRED,
            decided_at=now,
        )
        replacement = ListingAuthorizationCheck.objects.create(
            case=self.case,
            listing=self.listing,
            host=self.host,
            authority_basis=AuthorityBasis.OWNER,
            attempt_number=2,
        )
        self.assertEqual(replacement.status, CheckStatus.PENDING)
        self.assertTrue(
            ListingAuthorizationCheck.objects.filter(pk=expired.pk).exists()
        )

    def test_revoked_authority_does_not_block_replacement(self):
        now = timezone.now()
        revoked = ListingAuthorizationCheck.objects.create(
            case=self.case,
            listing=self.listing,
            host=self.host,
            authority_basis=AuthorityBasis.OWNER,
            attempt_number=1,
            status=CheckStatus.REVOKED,
            decision_source=DecisionSource.MANUAL,
            decided_at=now,
            valid_until=now + timedelta(days=1),
        )
        replacement = ListingAuthorizationCheck.objects.create(
            case=self.case,
            listing=self.listing,
            host=self.host,
            authority_basis=AuthorityBasis.OWNER,
            attempt_number=2,
        )
        self.assertNotEqual(revoked.pk, replacement.pk)

    def test_database_rejects_case_host_and_listing_host_mismatches(self):
        other_host = create_host("other-postgres-host@example.com")
        other_listing = Listing.objects.create(host=other_host, title="Other stay")

        with self.assertRaises(IntegrityError), transaction.atomic():
            ListingAuthorizationCheck.objects.create(
                case=self.case,
                listing=self.listing,
                host=other_host,
                authority_basis=AuthorityBasis.OWNER,
                attempt_number=1,
            )

        with self.assertRaises(IntegrityError), transaction.atomic():
            ListingAuthorizationCheck.objects.create(
                case=self.case,
                listing=other_listing,
                host=other_host,
                authority_basis=AuthorityBasis.OWNER,
                attempt_number=1,
            )

    def test_history_composite_foreign_key_rejects_cross_case_subject(self):
        HostVerificationCase.objects.filter(pk=self.case.pk).update(
            status=CaseStatus.WITHDRAWN,
            closed_at=timezone.now(),
        )
        other_case = create_case(self.host)
        identity_check = IdentityVerificationCheck.objects.create(
            case=other_case,
            attempt_number=1,
        )

        with self.assertRaises(IntegrityError), transaction.atomic():
            VerificationStatusHistory.objects.create(
                case=self.case,
                subject_type=HistorySubject.IDENTITY_CHECK,
                identity_check=identity_check,
                event_type=HistoryEvent.CHECK_REQUESTED,
                new_status=CheckStatus.PENDING,
            )

    def test_history_update_delete_and_direct_actor_erasure_fail(self):
        actor = User.objects.create_user(
            email="history-actor@example.com",
            password="test-password",
            first_name="Audit",
            last_name="Actor",
            is_staff=True,
        )
        history = VerificationStatusHistory.objects.create(
            case=self.case,
            subject_type=HistorySubject.CASE,
            actor=actor,
            event_type=HistoryEvent.CASE_CREATED,
            new_status=CaseStatus.DRAFT,
        )

        for sql, params in (
            (
                "UPDATE verification_status_history SET reason_code = %s WHERE id = %s",
                ["tampered", history.pk],
            ),
            (
                "UPDATE verification_status_history SET actor_id = NULL WHERE id = %s",
                [history.pk],
            ),
            (
                "DELETE FROM verification_status_history WHERE id = %s",
                [history.pk],
            ),
        ):
            with (
                self.assertRaises(DatabaseError),
                transaction.atomic(),
                connection.cursor() as cursor,
            ):
                cursor.execute(sql, params)

        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT confdeltype FROM pg_constraint WHERE conname = %s",
                ["hv_hist_actor_user_fk"],
            )
            self.assertEqual(cursor.fetchone()[0], "n")

        actor.delete()
        history.refresh_from_db()
        self.assertIsNone(history.actor_id)
        self.assertTrue(
            VerificationStatusHistory.objects.filter(pk=history.pk).exists()
        )

    def test_history_is_append_only_in_admin(self):
        from .admin import (
            VerificationDocumentAdmin,
            VerificationStatusHistoryAdmin,
        )

        model_admin = VerificationStatusHistoryAdmin(
            VerificationStatusHistory,
            admin.site,
        )
        request = type("Request", (), {"user": self.host})()
        self.assertFalse(model_admin.has_add_permission(request))
        self.assertFalse(model_admin.has_change_permission(request))
        self.assertFalse(model_admin.has_delete_permission(request))

        document_admin = VerificationDocumentAdmin(
            VerificationDocument,
            admin.site,
        )
        document_fields = document_admin.get_readonly_fields(request)
        self.assertNotIn("storage_key", document_fields)
        self.assertNotIn("content_digest", document_fields)


@skipUnless(
    connection.vendor == "postgresql",
    "Migration rollback/reapplication test requires PostgreSQL.",
)
class HostVerificationMigrationTests(TransactionTestCase):
    def test_integrity_migration_can_be_reversed_and_reapplied(self):
        executor = MigrationExecutor(connection)
        executor.migrate([("host_verification", "0001_initial")])

        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT count(*) FROM pg_trigger "
                "WHERE tgrelid = 'verification_status_history'::regclass "
                "AND tgname = 'hv_status_history_immutable'"
            )
            self.assertEqual(cursor.fetchone()[0], 0)

        MigrationExecutor(connection).migrate(
            [
                (
                    "host_verification",
                    "0005_remove_businessverification_hv_biz_valid_until_and_more",
                )
            ]
        )
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT count(*) FROM pg_trigger "
                "WHERE tgrelid = 'verification_status_history'::regclass "
                "AND tgname = 'hv_status_history_immutable'"
            )
            self.assertEqual(cursor.fetchone()[0], 1)
            cursor.execute(
                "SELECT confdeltype FROM pg_constraint WHERE conname = %s",
                ["hv_hist_actor_user_fk"],
            )
            self.assertEqual(cursor.fetchone()[0], "n")
