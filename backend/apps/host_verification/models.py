import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.db.models.lookups import Exact
from django.utils import timezone

from apps.accounts.validators import validate_object_storage_key


class HostKind(models.TextChoices):
    INDIVIDUAL = "individual", "Individual"
    PROFESSIONAL = "professional", "Professional"


class CaseStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    SUBMITTED = "submitted", "Submitted"
    IN_REVIEW = "in_review", "In review"
    ACTION_REQUIRED = "action_required", "Action required"
    VERIFIED = "verified", "Verified"
    REJECTED = "rejected", "Rejected"
    EXPIRED = "expired", "Expired"
    REVOKED = "revoked", "Revoked"
    WITHDRAWN = "withdrawn", "Withdrawn"


class CheckStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    IN_REVIEW = "in_review", "In review"
    ACTION_REQUIRED = "action_required", "Action required"
    VERIFIED = "verified", "Verified"
    REJECTED = "rejected", "Rejected"
    EXPIRED = "expired", "Expired"
    REVOKED = "revoked", "Revoked"
    FAILED = "failed", "Failed"
    SUPERSEDED = "superseded", "Superseded"


class DecisionSource(models.TextChoices):
    PROVIDER = "provider", "Provider"
    MANUAL = "manual", "Manual"


class AuthorityBasis(models.TextChoices):
    OWNER = "owner", "Owner"
    LEASEHOLDER = "leaseholder", "Leaseholder"
    MANAGEMENT_MANDATE = "management_mandate", "Management mandate"
    BUSINESS_AUTHORIZATION = "business_authorization", "Business authorization"
    OTHER = "other", "Other"


class DocumentPurpose(models.TextChoices):
    IDENTITY = "identity", "Identity"
    BUSINESS = "business", "Business"
    LISTING_AUTHORITY = "listing_authority", "Listing authority"
    SUPPORTING = "supporting", "Supporting"


class DocumentStatus(models.TextChoices):
    UPLOADED = "uploaded", "Uploaded"
    QUARANTINED = "quarantined", "Quarantined"
    ACCEPTED = "accepted", "Accepted"
    REJECTED = "rejected", "Rejected"
    DELETED = "deleted", "Deleted"


class HistorySubject(models.TextChoices):
    CASE = "case", "Case"
    IDENTITY_CHECK = "identity_check", "Identity check"
    BUSINESS_VERIFICATION = "business_verification", "Business verification"
    LISTING_AUTHORIZATION_CHECK = (
        "listing_authorization_check",
        "Listing authorization check",
    )
    DOCUMENT = "document", "Document"


class HistoryEvent(models.TextChoices):
    CASE_CREATED = "case_created", "Case created"
    CASE_SUBMITTED = "case_submitted", "Case submitted"
    REVIEW_STARTED = "review_started", "Review started"
    ACTION_REQUIRED = "action_required", "Action required"
    VERIFIED = "verified", "Verified"
    REJECTED = "rejected", "Rejected"
    EXPIRED = "expired", "Expired"
    REVOKED = "revoked", "Revoked"
    WITHDRAWN = "withdrawn", "Withdrawn"
    CHECK_REQUESTED = "check_requested", "Check requested"
    CHECK_FAILED = "check_failed", "Check failed"
    CHECK_SUPERSEDED = "check_superseded", "Check superseded"
    DOCUMENT_UPLOADED = "document_uploaded", "Document uploaded"
    DOCUMENT_QUARANTINED = "document_quarantined", "Document quarantined"
    DOCUMENT_ACCEPTED = "document_accepted", "Document accepted"
    DOCUMENT_REJECTED = "document_rejected", "Document rejected"
    DOCUMENT_DELETED = "document_deleted", "Document deleted"
    HOST_KIND_CONFIRMED = "host_kind_confirmed", "Host kind confirmed"


_CURRENT_CASE_STATUSES = (
    CaseStatus.DRAFT,
    CaseStatus.SUBMITTED,
    CaseStatus.IN_REVIEW,
    CaseStatus.ACTION_REQUIRED,
    CaseStatus.VERIFIED,
)
_CURRENT_CHECK_STATUSES = (
    CheckStatus.PENDING,
    CheckStatus.IN_REVIEW,
    CheckStatus.ACTION_REQUIRED,
    CheckStatus.VERIFIED,
)
_TERMINAL_CASE_STATUSES = (
    CaseStatus.REJECTED,
    CaseStatus.EXPIRED,
    CaseStatus.REVOKED,
    CaseStatus.WITHDRAWN,
)


class HostVerificationCase(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    host = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="host_verification_cases",
        db_index=False,
    )
    host_kind = models.CharField(max_length=16, choices=HostKind.choices)
    business_subject_key = models.UUIDField(null=True, blank=True, editable=False)
    host_kind_reviewed_at = models.DateTimeField(null=True, blank=True)
    host_kind_reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="host_kind_reviews",
        null=True,
        blank=True,
    )
    status = models.CharField(
        max_length=24,
        choices=CaseStatus.choices,
        default=CaseStatus.DRAFT,
    )
    submitted_at = models.DateTimeField(null=True, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "host_verification_cases"
        constraints = (
            models.CheckConstraint(
                condition=Q(status__in=CaseStatus.values),
                name="hv_case_status_valid",
            ),
            models.CheckConstraint(
                condition=Q(host_kind__in=HostKind.values),
                name="hv_case_kind_valid",
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        host_kind=HostKind.INDIVIDUAL,
                        business_subject_key__isnull=True,
                    )
                    | Q(
                        host_kind=HostKind.PROFESSIONAL,
                        business_subject_key__isnull=False,
                    )
                ),
                name="hv_case_business_key",
            ),
            models.CheckConstraint(
                condition=(
                    (
                        Q(status=CaseStatus.DRAFT)
                        & Q(submitted_at__isnull=True)
                    )
                    | Q(status=CaseStatus.WITHDRAWN)
                    | (
                        ~Q(status__in=(CaseStatus.DRAFT, CaseStatus.WITHDRAWN))
                        & Q(submitted_at__isnull=False)
                    )
                ),
                name="hv_case_submitted_at",
            ),
            models.CheckConstraint(
                condition=(
                    ~Q(status=CaseStatus.VERIFIED)
                    | (
                        Q(verified_at__isnull=False)
                        & Q(host_kind_reviewed_at__isnull=False)
                    )
                ),
                name="hv_case_verified_at",
            ),
            models.CheckConstraint(
                condition=(
                    (
                        Q(status__in=_TERMINAL_CASE_STATUSES)
                        & Q(closed_at__isnull=False)
                    )
                    | (
                        ~Q(status__in=_TERMINAL_CASE_STATUSES)
                        & Q(closed_at__isnull=True)
                    )
                ),
                name="hv_case_closed_at",
            ),
            models.UniqueConstraint(
                fields=("host",),
                condition=Q(status__in=_CURRENT_CASE_STATUSES),
                name="hv_case_host_current_uq",
            ),
            models.UniqueConstraint(
                fields=("id", "host"),
                name="hv_case_id_host_uq",
            ),
            models.UniqueConstraint(
                fields=("id", "business_subject_key"),
                name="hv_case_id_business_uq",
            ),
        )
        indexes = (
            models.Index(
                fields=("host", "status", "updated_at"),
                name="hv_case_host_status_idx",
            ),
        )

    def clean(self):
        super().clean()
        if self.host_kind == HostKind.INDIVIDUAL and self.business_subject_key:
            raise ValidationError(
                {"business_subject_key": "Individuals cannot have a business key."}
            )
        if (
            self.host_kind == HostKind.PROFESSIONAL
            and self.business_subject_key is None
        ):
            raise ValidationError(
                {"business_subject_key": "Professional cases require a business key."}
            )
        if self.status == CaseStatus.VERIFIED and self.host_kind_reviewed_at is None:
            raise ValidationError(
                {"host_kind_reviewed_at": "Host classification must be confirmed."}
            )

    def __str__(self):
        return f"Host verification case {self.pk}"


class VerificationCheckFields(models.Model):
    attempt_number = models.PositiveSmallIntegerField()
    status = models.CharField(
        max_length=16,
        choices=CheckStatus.choices,
        default=CheckStatus.PENDING,
    )
    decision_source = models.CharField(
        max_length=12,
        choices=DecisionSource.choices,
        null=True,
        blank=True,
    )
    provider_code = models.CharField(max_length=64, null=True, blank=True)
    provider_reference = models.CharField(max_length=255, null=True, blank=True)
    provider_last_event_id = models.CharField(max_length=255, null=True, blank=True)
    provider_last_sequence = models.PositiveBigIntegerField(null=True, blank=True)
    outcome_code = models.CharField(max_length=64, null=True, blank=True)
    failure_code = models.CharField(max_length=64, null=True, blank=True)
    requested_at = models.DateTimeField(default=timezone.now)
    decided_at = models.DateTimeField(null=True, blank=True)
    valid_until = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="%(app_label)s_%(class)s_reviews",
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


def _check_constraints(prefix):
    return (
        models.CheckConstraint(
            condition=Q(status__in=CheckStatus.values),
            name=f"{prefix}_status_valid",
        ),
        models.CheckConstraint(
            condition=Q(attempt_number__gt=0),
            name=f"{prefix}_attempt_pos",
        ),
        models.CheckConstraint(
            condition=(
                Q(decision_source__isnull=True)
                | Q(decision_source__in=DecisionSource.values)
            ),
            name=f"{prefix}_source_valid",
        ),
        models.CheckConstraint(
            condition=(
                Q(provider_code__isnull=False)
                | (
                    Q(provider_reference__isnull=True)
                    & Q(provider_last_event_id__isnull=True)
                    & Q(provider_last_sequence__isnull=True)
                )
            ),
            name=f"{prefix}_provider_fields",
        ),
        models.CheckConstraint(
            condition=(
                ~Q(decision_source=DecisionSource.PROVIDER)
                | (
                    Q(provider_code__isnull=False)
                    & Q(provider_reference__isnull=False)
                )
            ),
            name=f"{prefix}_provider_decision",
        ),
        models.CheckConstraint(
            condition=(
                ~Q(decision_source=DecisionSource.MANUAL)
                | (
                    Q(provider_code__isnull=True)
                    & Q(provider_reference__isnull=True)
                )
            ),
            name=f"{prefix}_manual_decision",
        ),
        models.CheckConstraint(
            condition=(
                ~Q(status=CheckStatus.VERIFIED)
                | (
                    Q(decision_source__isnull=False)
                    & Q(decided_at__isnull=False)
                    & Q(valid_until__isnull=False)
                )
            ),
            name=f"{prefix}_verified_fields",
        ),
        models.CheckConstraint(
            condition=(
                Q(valid_until__isnull=True)
                | Q(status=CheckStatus.EXPIRED)
                | Q(decided_at__isnull=False, valid_until__gt=models.F("decided_at"))
            ),
            name=f"{prefix}_valid_until",
        ),
        models.CheckConstraint(
            condition=(
                ~Q(status=CheckStatus.FAILED)
                | Q(failure_code__isnull=False, decided_at__isnull=False)
            ),
            name=f"{prefix}_failed_fields",
        ),
        models.CheckConstraint(
            condition=(
                ~Q(status__in=(CheckStatus.REJECTED, CheckStatus.REVOKED))
                | Q(decision_source__isnull=False, decided_at__isnull=False)
            ),
            name=f"{prefix}_final_fields",
        ),
        models.CheckConstraint(
            condition=(
                ~Q(status=CheckStatus.EXPIRED)
                | (
                    Q(decided_at__isnull=False)
                    & Q(valid_until__isnull=False)
                    & Q(valid_until__lte=models.F("decided_at"))
                )
            ),
            name=f"{prefix}_expired_fields",
        ),
        models.CheckConstraint(
            condition=(
                ~Q(status=CheckStatus.SUPERSEDED)
                | Q(decided_at__isnull=False)
            ),
            name=f"{prefix}_superseded_fields",
        ),
    )


def _provider_reference_constraint(name):
    return models.UniqueConstraint(
        fields=("provider_code", "provider_reference"),
        condition=(
            Q(provider_code__isnull=False)
            & Q(provider_reference__isnull=False)
        ),
        name=name,
    )


def _provider_event_constraint(name):
    return models.UniqueConstraint(
        fields=("provider_code", "provider_last_event_id"),
        condition=(
            Q(provider_code__isnull=False)
            & Q(provider_last_event_id__isnull=False)
        ),
        name=name,
    )


class IdentityVerificationCheck(VerificationCheckFields):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    case = models.ForeignKey(
        HostVerificationCase,
        on_delete=models.PROTECT,
        related_name="identity_checks",
    )

    class Meta:
        db_table = "identity_verification_checks"
        constraints = (
            *_check_constraints("hv_ident"),
            models.UniqueConstraint(
                fields=("case", "attempt_number"),
                name="hv_ident_attempt_uq",
            ),
            models.UniqueConstraint(
                fields=("case", "id"),
                name="hv_ident_case_id_uq",
            ),
            models.UniqueConstraint(
                fields=("case",),
                condition=Q(status__in=_CURRENT_CHECK_STATUSES),
                name="hv_ident_current_uq",
            ),
            _provider_reference_constraint("hv_ident_provider_ref_uq"),
            _provider_event_constraint("hv_ident_provider_event_uq"),
        )
        indexes = (
            models.Index(
                fields=("case", "status", "created_at"),
                name="hv_ident_case_status_idx",
            ),
            models.Index(
                fields=("status", "valid_until"),
                name="hv_ident_validity_idx",
            ),
        )


class BusinessVerification(VerificationCheckFields):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    case = models.ForeignKey(
        HostVerificationCase,
        on_delete=models.PROTECT,
        related_name="business_checks",
    )
    business_subject_key = models.UUIDField(editable=False)

    class Meta:
        db_table = "business_verifications"
        constraints = (
            *_check_constraints("hv_biz"),
            models.UniqueConstraint(
                fields=("case", "attempt_number"),
                name="hv_biz_attempt_uq",
            ),
            models.UniqueConstraint(
                fields=("case", "id"),
                name="hv_biz_case_id_uq",
            ),
            models.UniqueConstraint(
                fields=("case",),
                condition=Q(status__in=_CURRENT_CHECK_STATUSES),
                name="hv_biz_current_uq",
            ),
            _provider_reference_constraint("hv_biz_provider_ref_uq"),
            _provider_event_constraint("hv_biz_provider_event_uq"),
        )
        indexes = (
            models.Index(
                fields=("case", "status", "created_at"),
                name="hv_biz_case_status_idx",
            ),
            models.Index(
                fields=("status", "valid_until"),
                name="hv_biz_validity_idx",
            ),
        )

    def clean(self):
        super().clean()
        if self.case_id and self.business_subject_key:
            case_subject = (
                HostVerificationCase.objects.filter(pk=self.case_id)
                .values_list("business_subject_key", flat=True)
                .first()
            )
            if case_subject != self.business_subject_key:
                raise ValidationError(
                    {
                        "business_subject_key": (
                            "Business checks must use the case's business subject."
                        )
                    }
                )


class VerificationDocument(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    case = models.ForeignKey(
        HostVerificationCase,
        on_delete=models.PROTECT,
        related_name="documents",
    )
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="host_verification_documents",
        null=True,
        blank=True,
    )
    purpose = models.CharField(max_length=24, choices=DocumentPurpose.choices)
    status = models.CharField(
        max_length=16,
        choices=DocumentStatus.choices,
        default=DocumentStatus.UPLOADED,
    )
    storage_key = models.CharField(max_length=512, null=True, blank=True)
    content_digest = models.BinaryField(max_length=32, null=True, blank=True)
    media_type = models.CharField(max_length=127)
    byte_size = models.PositiveBigIntegerField()
    uploaded_at = models.DateTimeField(default=timezone.now)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    retention_until = models.DateTimeField(null=True, blank=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "verification_documents"
        constraints = (
            models.CheckConstraint(
                condition=Q(purpose__in=DocumentPurpose.values),
                name="hv_doc_purpose_valid",
            ),
            models.CheckConstraint(
                condition=Q(status__in=DocumentStatus.values),
                name="hv_doc_status_valid",
            ),
            models.CheckConstraint(
                condition=Q(byte_size__gt=0),
                name="hv_doc_size_positive",
            ),
            models.CheckConstraint(
                condition=(
                    Q(content_digest__isnull=True)
                    | Exact(
                        models.Func(
                            "content_digest",
                            function="OCTET_LENGTH",
                            output_field=models.IntegerField(),
                        ),
                        32,
                    )
                ),
                name="hv_doc_digest_length",
            ),
            models.CheckConstraint(
                condition=(
                    (
                        Q(status=DocumentStatus.DELETED)
                        & Q(storage_key__isnull=True)
                        & Q(deleted_at__isnull=False)
                    )
                    | (
                        ~Q(status=DocumentStatus.DELETED)
                        & Q(storage_key__isnull=False)
                        & Q(deleted_at__isnull=True)
                    )
                ),
                name="hv_doc_deleted_storage",
            ),
            models.UniqueConstraint(
                fields=("case", "id"),
                name="hv_doc_case_id_uq",
            ),
            models.UniqueConstraint(
                fields=("storage_key",),
                condition=Q(storage_key__isnull=False),
                name="hv_doc_storage_key_uq",
            ),
        )
        indexes = (
            models.Index(
                fields=("case", "purpose", "status", "uploaded_at"),
                name="hv_doc_case_purpose_idx",
            ),
        )
        permissions = (
            (
                "view_verification_document",
                "Can view verification document metadata",
            ),
        )

    def clean(self):
        super().clean()
        if self.storage_key:
            validate_object_storage_key(self.storage_key)
        if self.status == DocumentStatus.DELETED:
            if self.storage_key is not None or self.deleted_at is None:
                raise ValidationError(
                    "Deleted documents must have no storage key and a deletion time."
                )
        elif self.storage_key is None:
            raise ValidationError("Non-deleted documents require a storage key.")


class ListingAuthorizationCheck(VerificationCheckFields):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    case = models.ForeignKey(
        HostVerificationCase,
        on_delete=models.PROTECT,
        related_name="listing_authorization_checks",
        db_constraint=False,
    )
    listing = models.ForeignKey(
        "listings.Listing",
        on_delete=models.PROTECT,
        related_name="authorization_checks",
        db_constraint=False,
    )
    host = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="listing_authorization_checks",
        db_constraint=False,
        db_index=False,
    )
    authority_basis = models.CharField(
        max_length=32,
        choices=AuthorityBasis.choices,
    )

    class Meta:
        db_table = "listing_authorization_checks"
        constraints = (
            *_check_constraints("hv_auth"),
            models.CheckConstraint(
                condition=Q(authority_basis__in=AuthorityBasis.values),
                name="hv_auth_basis_valid",
            ),
            models.UniqueConstraint(
                fields=("case", "attempt_number"),
                name="hv_auth_attempt_uq",
            ),
            models.UniqueConstraint(
                fields=("case", "id"),
                name="hv_auth_case_id_uq",
            ),
            models.UniqueConstraint(
                fields=("listing",),
                condition=Q(status__in=_CURRENT_CHECK_STATUSES),
                name="hv_auth_listing_current_uq",
            ),
            _provider_reference_constraint("hv_auth_provider_ref_uq"),
            _provider_event_constraint("hv_auth_provider_event_uq"),
        )
        indexes = (
            models.Index(
                fields=("case", "listing", "status"),
                name="hv_auth_case_listing_idx",
            ),
            models.Index(
                fields=("listing", "status", "valid_until"),
                name="hv_auth_listing_valid_idx",
            ),
        )

    def clean(self):
        super().clean()
        if self.case_id and self.listing_id:
            case_host_id = (
                HostVerificationCase.objects.filter(pk=self.case_id)
                .values_list("host_id", flat=True)
                .first()
            )
            from apps.listings.models import Listing

            listing_host_id = (
                Listing.objects.filter(pk=self.listing_id)
                .values_list("host_id", flat=True)
                .first()
            )
            if not case_host_id or case_host_id != listing_host_id:
                raise ValidationError(
                    "The case host and listing host must be the same."
                )
            if self.host_id != case_host_id:
                raise ValidationError(
                    {"host": "The check host must match its case and listing."}
                )


class AppendOnlyQuerySet(models.QuerySet):
    def update(self, **kwargs):
        del kwargs
        raise TypeError("Verification status history is append-only.")

    def bulk_update(self, objs, fields, batch_size=None):
        del objs, fields, batch_size
        raise TypeError("Verification status history is append-only.")

    def delete(self):
        raise TypeError("Verification status history cannot be deleted.")


class VerificationStatusHistoryManager(models.Manager.from_queryset(AppendOnlyQuerySet)):
    pass


class VerificationStatusHistory(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    case = models.ForeignKey(
        HostVerificationCase,
        on_delete=models.PROTECT,
        related_name="status_history",
    )
    subject_type = models.CharField(max_length=32, choices=HistorySubject.choices)
    identity_check = models.ForeignKey(
        IdentityVerificationCheck,
        on_delete=models.PROTECT,
        related_name="status_history",
        null=True,
        blank=True,
        db_constraint=False,
    )
    business_verification = models.ForeignKey(
        BusinessVerification,
        on_delete=models.PROTECT,
        related_name="status_history",
        null=True,
        blank=True,
        db_constraint=False,
    )
    listing_authorization_check = models.ForeignKey(
        ListingAuthorizationCheck,
        on_delete=models.PROTECT,
        related_name="status_history",
        null=True,
        blank=True,
        db_constraint=False,
    )
    document = models.ForeignKey(
        VerificationDocument,
        on_delete=models.PROTECT,
        related_name="status_history",
        null=True,
        blank=True,
        db_constraint=False,
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.DO_NOTHING,
        related_name="host_verification_actions",
        null=True,
        blank=True,
        db_constraint=False,
    )
    event_type = models.CharField(max_length=32, choices=HistoryEvent.choices)
    previous_status = models.CharField(max_length=24, null=True, blank=True)
    new_status = models.CharField(max_length=24)
    reason_code = models.CharField(max_length=64, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = VerificationStatusHistoryManager()

    class Meta:
        db_table = "verification_status_history"
        constraints = (
            models.CheckConstraint(
                condition=Q(subject_type__in=HistorySubject.values),
                name="hv_hist_subject_valid",
            ),
            models.CheckConstraint(
                condition=Q(event_type__in=HistoryEvent.values),
                name="hv_hist_event_valid",
            ),
            models.CheckConstraint(
                condition=(
                    (
                        Q(subject_type=HistorySubject.CASE)
                        & Q(identity_check__isnull=True)
                        & Q(business_verification__isnull=True)
                        & Q(listing_authorization_check__isnull=True)
                        & Q(document__isnull=True)
                    )
                    | (
                        Q(subject_type=HistorySubject.IDENTITY_CHECK)
                        & Q(identity_check__isnull=False)
                        & Q(business_verification__isnull=True)
                        & Q(listing_authorization_check__isnull=True)
                        & Q(document__isnull=True)
                    )
                    | (
                        Q(subject_type=HistorySubject.BUSINESS_VERIFICATION)
                        & Q(identity_check__isnull=True)
                        & Q(business_verification__isnull=False)
                        & Q(listing_authorization_check__isnull=True)
                        & Q(document__isnull=True)
                    )
                    | (
                        Q(subject_type=HistorySubject.LISTING_AUTHORIZATION_CHECK)
                        & Q(identity_check__isnull=True)
                        & Q(business_verification__isnull=True)
                        & Q(listing_authorization_check__isnull=False)
                        & Q(document__isnull=True)
                    )
                    | (
                        Q(subject_type=HistorySubject.DOCUMENT)
                        & Q(identity_check__isnull=True)
                        & Q(business_verification__isnull=True)
                        & Q(listing_authorization_check__isnull=True)
                        & Q(document__isnull=False)
                    )
                ),
                name="hv_hist_subject_ref",
            ),
            models.CheckConstraint(
                condition=(
                    ~Q(new_status__in=(CaseStatus.REJECTED, CheckStatus.REJECTED))
                    | Q(reason_code__isnull=False)
                ),
                name="hv_hist_reject_reason",
            ),
            models.CheckConstraint(
                condition=(
                    ~Q(new_status__in=(CaseStatus.REVOKED, CheckStatus.REVOKED))
                    | Q(reason_code__isnull=False)
                ),
                name="hv_hist_revoke_reason",
            ),
            models.CheckConstraint(
                condition=(
                    Q(previous_status__isnull=True)
                    | Q(
                        previous_status__in=(
                            *CaseStatus.values,
                            *CheckStatus.values,
                            *DocumentStatus.values,
                        )
                    )
                ),
                name="hv_hist_previous_valid",
            ),
            models.CheckConstraint(
                condition=Q(
                    new_status__in=(
                        *CaseStatus.values,
                        *CheckStatus.values,
                        *DocumentStatus.values,
                    )
                ),
                name="hv_hist_new_valid",
            ),
        )
        indexes = (
            models.Index(
                fields=("case", "created_at", "id"),
                name="hv_hist_case_created_idx",
            ),
            models.Index(
                fields=("actor", "created_at"),
                name="hv_hist_actor_created_idx",
            ),
        )

    def clean(self):
        super().clean()
        targets = {
            HistorySubject.IDENTITY_CHECK: self.identity_check,
            HistorySubject.BUSINESS_VERIFICATION: self.business_verification,
            HistorySubject.LISTING_AUTHORIZATION_CHECK: (
                self.listing_authorization_check
            ),
            HistorySubject.DOCUMENT: self.document,
        }
        selected = [target for target in targets.values() if target is not None]
        if self.subject_type == HistorySubject.CASE:
            if selected:
                raise ValidationError("Case history cannot reference a child record.")
        elif len(selected) != 1 or targets.get(self.subject_type) is None:
            raise ValidationError("History subject must match exactly one target.")
        elif targets[self.subject_type].case_id != self.case_id:
            raise ValidationError("History subject must belong to the same case.")
        if (
            self.new_status in (CaseStatus.REJECTED, CheckStatus.REJECTED)
            and not self.reason_code
        ):
            raise ValidationError({"reason_code": "A rejection code is required."})
        if (
            self.new_status in (CaseStatus.REVOKED, CheckStatus.REVOKED)
            and not self.reason_code
        ):
            raise ValidationError({"reason_code": "A revocation code is required."})

    def delete(self, using=None, keep_parents=False):
        del using, keep_parents
        raise TypeError("Verification status history cannot be deleted.")

    def __str__(self):
        return f"Verification history {self.pk}"
