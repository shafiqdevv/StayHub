from datetime import timedelta
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth import authenticate
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import IntegrityError, connection, transaction
from django.test import TestCase, override_settings
from django.utils import timezone

from .backends import CaseInsensitiveEmailBackend
from .contact_verification import (
    MAX_ISSUES_PER_HOUR,
    issue_contact_verification,
    update_profile_phone,
    update_user_email,
    verify_contact_verification,
)
from .models import ContactVerification, User, UserProfile, UserRole
from .validators import validate_e164_phone, validate_object_storage_key

TEST_HMAC_KEY = "test-contact-verification-hmac-key-32-bytes"


class AccountModelTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="guest@example.com",
            password="test-password",
            first_name="Stay",
            last_name="Guest",
        )
        self.profile = self.user.profile

    def test_explicit_table_names(self):
        self.assertEqual(User._meta.db_table, "users")
        self.assertEqual(UserProfile._meta.db_table, "user_profiles")
        self.assertEqual(UserRole._meta.db_table, "user_roles")
        self.assertEqual(
            ContactVerification._meta.db_table,
            "contact_verifications",
        )

    def test_email_has_only_case_insensitive_database_uniqueness(self):
        email_field = User._meta.get_field("email")
        self.assertFalse(email_field.unique)
        self.assertEqual(
            [constraint.name for constraint in User._meta.constraints],
            ["accounts_user_email_ci_unique"],
        )

        duplicate = User(
            email="GUEST@example.com",
            first_name="Duplicate",
            last_name="Guest",
        )
        duplicate.set_password("test-password")
        with self.assertRaises(IntegrityError), transaction.atomic():
            duplicate.save_base(raw=True)

    def test_account_relationships_and_role_choices(self):
        profile_field = UserProfile._meta.get_field("user")
        role_user_field = UserRole._meta.get_field("user")
        verification_user_field = ContactVerification._meta.get_field("user")

        self.assertTrue(profile_field.one_to_one)
        self.assertFalse(profile_field.null)
        self.assertEqual(profile_field.remote_field.on_delete.__name__, "CASCADE")
        self.assertFalse(role_user_field.null)
        self.assertEqual(
            role_user_field.remote_field.on_delete.__name__,
            "CASCADE",
        )
        self.assertFalse(verification_user_field.null)
        self.assertEqual(
            verification_user_field.remote_field.on_delete.__name__,
            "CASCADE",
        )
        self.assertEqual(
            UserRole.Role.values,
            ["guest", "host"],
        )
        self.assertEqual(
            ContactVerification.ContactType.values,
            ["email", "phone"],
        )

    def test_create_user_creates_profile(self):
        self.assertEqual(self.profile.user_id, self.user.pk)

    def test_create_superuser_creates_profile(self):
        superuser = User.objects.create_superuser(
            email="admin@example.com",
            password="test-password",
            first_name="Stay",
            last_name="Admin",
        )

        self.assertTrue(superuser.is_staff)
        self.assertTrue(superuser.is_superuser)
        self.assertEqual(superuser.profile.user_id, superuser.pk)

    def test_profile_creation_failure_rolls_back_user_creation(self):
        with (
            patch.object(
                UserProfile,
                "save",
                side_effect=RuntimeError("profile creation failed"),
            ),
            self.assertRaisesMessage(
                RuntimeError,
                "profile creation failed",
            ),
        ):
            User.objects.create_user(
                email="rollback@example.com",
                password="test-password",
                first_name="Rollback",
                last_name="Test",
            )

        self.assertFalse(User.objects.filter(email="rollback@example.com").exists())

    def test_user_deletion_cascades_accounts_owned_records(self):
        role = UserRole.objects.create(
            user=self.user,
            role=UserRole.Role.GUEST,
        )
        verification = ContactVerification.objects.create(
            user=self.user,
            contact_type=ContactVerification.ContactType.EMAIL,
            expires_at=timezone.now() + timedelta(minutes=10),
        )
        profile_id = self.profile.pk
        role_id = role.pk
        verification_id = verification.pk

        self.user.delete()

        self.assertFalse(UserProfile.objects.filter(pk=profile_id).exists())
        self.assertFalse(UserRole.objects.filter(pk=role_id).exists())
        self.assertFalse(
            ContactVerification.objects.filter(pk=verification_id).exists(),
        )

    def test_profile_validators_accept_and_reject_expected_values(self):
        validate_e164_phone("+33123456789")
        for value in ("33123456789", "+012345", "+1234567890123456"):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                validate_e164_phone(value)

        validate_object_storage_key("users/profile/avatar-1.png")
        invalid_keys = (
            "",
            "https://cdn.example.com/avatar.png",
            "s3://bucket/avatar.png",
            "//bucket/avatar.png",
            "/absolute/avatar.png",
            "\\absolute\\avatar.png",
            "users/../avatar.png",
            "users/./avatar.png",
        )
        for value in invalid_keys:
            with self.subTest(value=value), self.assertRaises(ValidationError):
                validate_object_storage_key(value)

    def test_profile_field_limits_and_optionality(self):
        phone_field = UserProfile._meta.get_field("phone_number")
        photo_field = UserProfile._meta.get_field("profile_photo")
        language_field = UserProfile._meta.get_field("preferred_language")

        self.assertEqual(phone_field.max_length, 16)
        self.assertTrue(phone_field.null)
        self.assertTrue(phone_field.blank)
        self.assertEqual(photo_field.max_length, 512)
        self.assertTrue(photo_field.null)
        self.assertTrue(photo_field.blank)
        self.assertEqual(language_field.max_length, 10)
        self.assertEqual(language_field.default, "en")

    def test_profile_save_rejects_invalid_phone_and_photo_key(self):
        profile = self.profile
        profile.phone_number = "not-e164"
        with self.assertRaises(ValidationError):
            profile.save()

    def test_profile_owner_cannot_be_reassigned(self):
        another_user = User.objects.create_user(
            email="another@example.com",
            password="test-password",
            first_name="Another",
            last_name="User",
        )
        profile = self.profile
        profile.user = another_user

        with self.assertRaisesMessage(
            ValidationError,
            "Profile ownership is immutable.",
        ):
            profile.save()

        profile.refresh_from_db()
        self.assertEqual(profile.user_id, self.user.pk)

        profile.phone_number = "+33123456789"
        profile.profile_photo = "https://cdn.example.com/avatar.png"
        with self.assertRaises(ValidationError):
            profile.save()


class CaseInsensitiveEmailBackendTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="user@example.com",
            password="correct-password",
            first_name="Case",
            last_name="Insensitive",
        )
        self.backend = CaseInsensitiveEmailBackend()

    def test_authenticates_email_case_insensitively(self):
        authenticated = authenticate(
            None,
            username="USER@EXAMPLE.COM",
            password="correct-password",
        )
        self.assertEqual(authenticated, self.user)

    def test_rejects_wrong_password_and_inactive_user(self):
        self.assertIsNone(
            self.backend.authenticate(
                None,
                username="user@example.com",
                password="wrong-password",
            )
        )
        self.user.is_active = False
        self.user.save(update_fields=("is_active",))
        self.assertIsNone(
            authenticate(
                None,
                username="user@example.com",
                password="correct-password",
            )
        )


@override_settings(CONTACT_VERIFICATION_HMAC_KEY=TEST_HMAC_KEY)
class ContactVerificationTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="verify@example.com",
            password="test-password",
            first_name="Verify",
            last_name="User",
        )
        self.profile = update_profile_phone(self.user, "+33123456789")

    def test_successful_verification_consumes_challenge(self):
        verification_id, otp = issue_contact_verification(
            self.user,
            ContactVerification.ContactType.EMAIL,
        )
        verification = ContactVerification.objects.get(pk=verification_id)
        self.assertEqual(len(verification.challenge_digest), 32)
        self.assertNotEqual(verification.challenge_digest, otp.encode())

        self.assertTrue(verify_contact_verification(verification_id, otp))
        verification.refresh_from_db()
        self.assertIsNotNone(verification.verified_at)
        self.assertIsNone(verification.challenge_digest)
        self.assertFalse(verification.challenge_is_usable)
        self.assertFalse(verify_contact_verification(verification_id, otp))

    def test_expired_challenge_is_rejected_and_cleared(self):
        verification_id, otp = issue_contact_verification(
            self.user,
            ContactVerification.ContactType.EMAIL,
        )
        ContactVerification.objects.filter(pk=verification_id).update(
            expires_at=timezone.now() - timedelta(seconds=1),
        )

        self.assertFalse(verify_contact_verification(verification_id, otp))
        verification = ContactVerification.objects.get(pk=verification_id)
        self.assertIsNone(verification.challenge_digest)
        self.assertFalse(verification.challenge_is_usable)

    def test_fifth_failed_attempt_exhausts_challenge(self):
        with patch(
            "apps.accounts.contact_verification.secrets.choice",
            return_value="1",
        ):
            verification_id, _ = issue_contact_verification(
                self.user,
                ContactVerification.ContactType.EMAIL,
            )

        for attempt in range(5):
            self.assertFalse(
                verify_contact_verification(verification_id, "000000"),
                msg=f"Attempt {attempt + 1} unexpectedly succeeded.",
            )

        verification = ContactVerification.objects.get(pk=verification_id)
        self.assertEqual(verification.attempt_count, 5)
        self.assertIsNone(verification.challenge_digest)
        self.assertFalse(verification.challenge_is_usable)
        self.assertFalse(verify_contact_verification(verification_id, "000000"))

    def test_new_contact_value_invalidates_pending_and_verified_records(self):
        pending_id, _ = issue_contact_verification(
            self.user,
            ContactVerification.ContactType.EMAIL,
        )
        verified_id, otp = issue_contact_verification(
            self.user,
            ContactVerification.ContactType.PHONE,
        )
        self.assertTrue(verify_contact_verification(verified_id, otp))

        self.user.email = "changed@example.com"
        self.user.save()
        self.profile.phone_number = "+442071838750"
        self.profile.save()

        pending = ContactVerification.objects.get(pk=pending_id)
        verified = ContactVerification.objects.get(pk=verified_id)
        self.assertIsNone(pending.challenge_digest)
        self.assertIsNone(pending.verified_at)
        self.assertIsNone(verified.challenge_digest)
        self.assertIsNone(verified.verified_at)

    def test_contact_update_services_invalidate_verification(self):
        email_id, _ = issue_contact_verification(
            self.user,
            ContactVerification.ContactType.EMAIL,
        )
        update_user_email(self.user, "changed@example.com")
        email_verification = ContactVerification.objects.get(pk=email_id)
        self.assertIsNone(email_verification.challenge_digest)

        phone_id, otp = issue_contact_verification(
            self.user,
            ContactVerification.ContactType.PHONE,
        )
        self.assertTrue(verify_contact_verification(phone_id, otp))

        update_profile_phone(self.user, "+442071838750")
        phone_verification = ContactVerification.objects.get(pk=phone_id)
        self.assertIsNone(phone_verification.challenge_digest)
        self.assertIsNone(phone_verification.verified_at)

    def test_queryset_update_cannot_bypass_contact_invalidation(self):
        with self.assertRaisesMessage(
            TypeError,
            "Use the Accounts email update service.",
        ):
            User.objects.filter(pk=self.user.pk).update(
                email="bypass@example.com",
            )

        with self.assertRaisesMessage(
            TypeError,
            "Use the Accounts contact update service",
        ):
            UserProfile.objects.filter(pk=self.profile.pk).update(
                phone_number="+442071838750",
            )

        another_user = User.objects.create_user(
            email="another@example.com",
            password="test-password",
            first_name="Another",
            last_name="User",
        )
        with self.assertRaisesMessage(
            TypeError,
            "profile ownership is immutable.",
        ):
            UserProfile.objects.filter(pk=self.profile.pk).update(
                user=another_user,
            )

    def test_bulk_update_cannot_bypass_contact_invalidation(self):
        self.user.email = "bypass@example.com"
        with self.assertRaisesMessage(
            TypeError,
            "Use the Accounts email update service.",
        ):
            User.objects.bulk_update([self.user], ["email"])

        self.profile.phone_number = "+442071838750"
        with self.assertRaisesMessage(
            TypeError,
            "Use the Accounts contact update service",
        ):
            UserProfile.objects.bulk_update(
                [self.profile],
                ["phone_number"],
            )

        another_user = User.objects.create_user(
            email="another@example.com",
            password="test-password",
            first_name="Another",
            last_name="User",
        )
        self.profile.user = another_user
        with self.assertRaisesMessage(
            TypeError,
            "profile ownership is immutable.",
        ):
            UserProfile.objects.bulk_update([self.profile], ["user"])

    def test_profile_cannot_be_deleted_independently(self):
        verification_id, _ = issue_contact_verification(
            self.user,
            ContactVerification.ContactType.PHONE,
        )

        with self.assertRaisesMessage(
            ValidationError,
            "A user's profile cannot be deleted independently.",
        ):
            self.profile.delete()

        with self.assertRaisesMessage(
            ValidationError,
            "A user's profile cannot be deleted independently.",
        ):
            UserProfile.objects.filter(pk=self.profile.pk).delete()

        with self.assertRaisesMessage(
            ValidationError,
            "A user's profile cannot be deleted independently.",
        ):
            UserProfile._base_manager.filter(pk=self.profile.pk).delete()

        self.assertTrue(
            UserProfile.objects.filter(pk=self.profile.pk).exists(),
        )
        verification = ContactVerification.objects.get(pk=verification_id)
        self.assertIsNotNone(verification.challenge_digest)

    @skipUnless(
        connection.vendor == "postgresql",
        "The digest-length database check is PostgreSQL-specific.",
    )
    def test_digest_must_be_null_or_exactly_32_bytes(self):
        for digest in (b"x" * 31, b"x" * 33):
            with (
                self.subTest(length=len(digest)),
                self.assertRaises(IntegrityError),
                transaction.atomic(),
            ):
                ContactVerification.objects.create(
                    user=self.user,
                    contact_type=ContactVerification.ContactType.EMAIL,
                    challenge_digest=digest,
                    expires_at=timezone.now() + timedelta(minutes=10),
                )

    def test_issue_rate_limit_is_per_user_and_contact_type(self):
        now = timezone.now()
        with patch("apps.accounts.contact_verification.timezone.now") as mock_now:
            for issue_number in range(MAX_ISSUES_PER_HOUR):
                mock_now.return_value = now + timedelta(
                    seconds=61 * issue_number,
                )
                issue_contact_verification(
                    self.user,
                    ContactVerification.ContactType.EMAIL,
                )
            mock_now.return_value = now + timedelta(
                seconds=61 * MAX_ISSUES_PER_HOUR,
            )
            with self.assertRaises(ValidationError):
                issue_contact_verification(
                    self.user,
                    ContactVerification.ContactType.EMAIL,
                )

    def test_replacement_challenge_invalidates_the_previous_one(self):
        start = timezone.now()
        with patch("apps.accounts.contact_verification.timezone.now") as mock_now:
            mock_now.return_value = start
            previous_id, previous_otp = issue_contact_verification(
                self.user,
                ContactVerification.ContactType.EMAIL,
            )
            mock_now.return_value = start + timedelta(seconds=61)
            replacement_id, replacement_otp = issue_contact_verification(
                self.user,
                ContactVerification.ContactType.EMAIL,
            )

        self.assertIsNone(
            ContactVerification.objects.get(pk=previous_id).challenge_digest,
        )
        self.assertFalse(
            verify_contact_verification(previous_id, previous_otp),
        )
        self.assertTrue(
            verify_contact_verification(replacement_id, replacement_otp),
        )

    @override_settings(CONTACT_VERIFICATION_HMAC_KEY="")
    def test_missing_hmac_key_fails_closed(self):
        with self.assertRaises(ImproperlyConfigured):
            issue_contact_verification(
                self.user,
                ContactVerification.ContactType.EMAIL,
            )
