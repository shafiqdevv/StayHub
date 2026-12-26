import uuid

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.core.exceptions import ValidationError
from django.core.validators import MinLengthValidator
from django.db import models, router, transaction
from django.db.models.functions import Lower
from django.db.models.lookups import Exact
from django.utils import timezone

from .normalization import normalize_email
from .validators import validate_e164_phone, validate_object_storage_key

MAX_CONTACT_VERIFICATION_ATTEMPTS = 5


class UserQuerySet(models.QuerySet):
    """Keep email changes on the invalidation-aware service path.

    These ORM guards do not protect direct SQL writes. No database trigger is
    installed, so deployments must not change contact columns outside the
    Accounts service layer.
    """

    def update(self, **kwargs):
        if "email" in kwargs:
            raise TypeError("Use the Accounts email update service.")
        return super().update(**kwargs)

    def bulk_update(self, objs, fields, batch_size=None):
        fields = tuple(fields)
        if "email" in fields:
            raise TypeError("Use the Accounts email update service.")
        return super().bulk_update(objs, fields, batch_size=batch_size)


class UserProfileQuerySet(models.QuerySet):
    """Guard contact and ownership writes that bypass model save hooks.

    Direct SQL bypasses these ORM guards. No database trigger is installed, so
    deployments must not mutate profile contact or ownership columns directly.
    """

    _protected_fields = frozenset({"phone_number", "user", "user_id"})

    def update(self, **kwargs):
        if self._protected_fields.intersection(kwargs):
            raise TypeError(
                "Use the Accounts contact update service; profile ownership "
                "is immutable."
            )
        return super().update(**kwargs)

    def bulk_update(self, objs, fields, batch_size=None):
        fields = tuple(fields)
        if self._protected_fields.intersection(fields):
            raise TypeError(
                "Use the Accounts contact update service; profile ownership "
                "is immutable."
            )
        return super().bulk_update(objs, fields, batch_size=batch_size)

    def delete(self):
        raise ValidationError(
            "A user's profile cannot be deleted independently.",
            code="profile_required",
        )


class UserManager(BaseUserManager.from_queryset(UserQuerySet)):
    use_in_migrations = True

    def _create_user(self, email, password, **extra_fields):
        if not email:
            raise ValueError("An email address is required.")

        user = self.model(
            email=normalize_email(email),
            **extra_fields,
        )
        user.set_password(password)
        using = self._db or router.db_for_write(self.model)
        with transaction.atomic(using=using):
            user.save(using=using)
            UserProfile.objects.using(using).create(user=user)
        return user

    def create_user(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("is_active", True)

        if extra_fields["is_staff"] is not True:
            raise ValueError("A superuser must have is_staff=True.")
        if extra_fields["is_superuser"] is not True:
            raise ValueError("A superuser must have is_superuser=True.")

        return self._create_user(email, password, **extra_fields)


class UserProfileManager(models.Manager.from_queryset(UserProfileQuerySet)):
    pass


def _invalidate_contact_verifications(user_id, contact_type, using):
    user_ids = user_id if isinstance(user_id, (tuple, list, set)) else (user_id,)
    ContactVerification.objects.using(using).filter(
        user_id__in=user_ids,
        contact_type=contact_type,
    ).update(
        challenge_digest=None,
        verified_at=None,
    )


class User(AbstractBaseUser, PermissionsMixin):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(max_length=254)
    first_name = models.CharField(max_length=150)
    last_name = models.CharField(max_length=150)
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    date_joined = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ("first_name", "last_name")

    class Meta:
        db_table = "users"
        constraints = (
            models.UniqueConstraint(
                Lower("email"),
                name="accounts_user_email_ci_unique",
            ),
        )

    def __str__(self):
        return self.email

    def save(self, *args, **kwargs):
        self.email = normalize_email(self.email)
        update_fields = kwargs.get("update_fields")
        if update_fields is not None and "email" not in update_fields:
            return super().save(*args, **kwargs)

        using = kwargs.get("using") or router.db_for_write(
            type(self),
            instance=self,
        )
        with transaction.atomic(using=using):
            previous_email = None
            if not self._state.adding:
                previous_email = (
                    type(self)
                    ._default_manager.using(using)
                    .select_for_update()
                    .filter(pk=self.pk)
                    .values_list("email", flat=True)
                    .first()
                )
            result = super().save(*args, **kwargs)
            if (
                previous_email is not None
                and normalize_email(previous_email) != self.email
            ):
                _invalidate_contact_verifications(
                    self.pk,
                    ContactVerification.ContactType.EMAIL,
                    using,
                )
            return result


class UserProfile(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name="profile",
    )
    phone_number = models.CharField(
        max_length=16,
        null=True,
        blank=True,
        validators=[validate_e164_phone],
    )
    profile_photo = models.CharField(
        max_length=512,
        null=True,
        blank=True,
        validators=[validate_object_storage_key],
    )
    preferred_language = models.CharField(max_length=10, default="en")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = UserProfileManager()

    class Meta:
        db_table = "user_profiles"
        base_manager_name = "objects"

    def save(self, *args, **kwargs):
        update_fields = kwargs.get("update_fields")
        if update_fields is None:
            fields_to_validate = {"phone_number", "profile_photo"}
        else:
            fields_to_validate = set(update_fields) & {
                "phone_number",
                "profile_photo",
            }

        if "phone_number" in fields_to_validate and self.phone_number:
            validate_e164_phone(self.phone_number)
        if "profile_photo" in fields_to_validate and self.profile_photo:
            validate_object_storage_key(self.profile_photo)

        using = kwargs.get("using") or router.db_for_write(
            type(self),
            instance=self,
        )
        with transaction.atomic(using=using):
            previous = None
            if not self._state.adding:
                previous = (
                    type(self)
                    ._base_manager.using(using)
                    .filter(pk=self.pk)
                    .values("user_id", "phone_number")
                    .first()
                )

            if previous is not None and self.user_id != previous["user_id"]:
                raise ValidationError(
                    "Profile ownership is immutable.",
                    code="immutable_profile_owner",
                )

            owner_id = previous["user_id"] if previous else self.user_id
            User.objects.using(using).select_for_update().get(pk=owner_id)

            if not self._state.adding:
                previous = (
                    type(self)
                    ._base_manager.using(using)
                    .select_for_update()
                    .filter(pk=self.pk)
                    .values("user_id", "phone_number")
                    .first()
                )
                if previous is None:
                    raise ValidationError(
                        "The profile no longer exists.",
                        code="profile_missing",
                    )
                if self.user_id != previous["user_id"]:
                    raise ValidationError(
                        "Profile ownership is immutable.",
                        code="immutable_profile_owner",
                    )

            result = super().save(*args, **kwargs)
            previous_phone = previous["phone_number"] if previous else None
            if previous_phone != self.phone_number:
                _invalidate_contact_verifications(
                    owner_id,
                    ContactVerification.ContactType.PHONE,
                    using,
                )
            return result

    def delete(self, using=None, keep_parents=False):
        del keep_parents
        using = using or self._state.db
        return (
            type(self)
            ._default_manager.db_manager(using)
            .filter(
                pk=self.pk,
            )
            .delete()
        )


class UserRole(models.Model):
    class Role(models.TextChoices):
        GUEST = "guest", "Guest"
        HOST = "host", "Host"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="roles",
        db_index=False,
    )
    role = models.CharField(max_length=5, choices=Role.choices)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "user_roles"
        constraints = (
            models.UniqueConstraint(
                fields=("user", "role"),
                name="accounts_userrole_user_role_unique",
            ),
            models.CheckConstraint(
                condition=models.Q(role__in=("guest", "host")),
                name="accounts_userrole_role_valid",
            ),
        )


class ContactVerification(models.Model):
    class ContactType(models.TextChoices):
        EMAIL = "email", "Email"
        PHONE = "phone", "Phone"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="contact_verifications",
        db_index=False,
    )
    contact_type = models.CharField(max_length=5, choices=ContactType.choices)
    challenge_digest = models.BinaryField(
        max_length=32,
        null=True,
        blank=True,
        editable=False,
        validators=[MinLengthValidator(32)],
    )
    expires_at = models.DateTimeField()
    attempt_count = models.PositiveIntegerField(default=0)
    verified_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "contact_verifications"
        constraints = (
            models.CheckConstraint(
                condition=models.Q(contact_type__in=("email", "phone")),
                name="accounts_contactverification_type_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(verified_at__isnull=True)
                    | models.Q(challenge_digest__isnull=True)
                ),
                name="accounts_contactverification_consumed_digest_empty",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    attempt_count__lte=MAX_CONTACT_VERIFICATION_ATTEMPTS,
                ),
                name="accounts_contactverification_attempt_limit",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        attempt_count__lt=MAX_CONTACT_VERIFICATION_ATTEMPTS,
                    )
                    | models.Q(challenge_digest__isnull=True)
                ),
                name="accounts_contactverification_exhausted_digest_empty",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(challenge_digest__isnull=True)
                    | models.Q(
                        Exact(
                            models.Func(
                                "challenge_digest",
                                function="OCTET_LENGTH",
                                output_field=models.IntegerField(),
                            ),
                            32,
                        ),
                    )
                ),
                name="accounts_contactverification_digest_length",
            ),
        )
        indexes = (
            models.Index(
                fields=("user", "contact_type", "created_at"),
                name="acct_cv_issue_idx",
            ),
        )

    @property
    def challenge_is_usable(self):
        return (
            self.challenge_digest is not None
            and self.verified_at is None
            and self.attempt_count < MAX_CONTACT_VERIFICATION_ATTEMPTS
            and self.expires_at > timezone.now()
        )
