from django.contrib import admin

from .models import (
    BusinessVerification,
    HostVerificationCase,
    IdentityVerificationCheck,
    ListingAuthorizationCheck,
    VerificationDocument,
    VerificationStatusHistory,
)


class ReadOnlyVerificationAdmin(admin.ModelAdmin):
    list_per_page = 50

    def get_readonly_fields(self, request, obj=None):
        del request, obj
        if self.readonly_fields:
            return self.readonly_fields
        return tuple(field.name for field in self.model._meta.fields)

    def has_add_permission(self, request):
        del request
        return False

    def has_change_permission(self, request, obj=None):
        del request, obj
        return False

    def has_delete_permission(self, request, obj=None):
        del request, obj
        return False


@admin.register(HostVerificationCase)
class HostVerificationCaseAdmin(ReadOnlyVerificationAdmin):
    list_display = (
        "id",
        "host",
        "host_kind",
        "status",
        "created_at",
        "updated_at",
    )
    list_filter = ("host_kind", "status")
    search_fields = ("=id", "=host_id")
    ordering = ("-updated_at",)


@admin.register(IdentityVerificationCheck)
class IdentityVerificationCheckAdmin(ReadOnlyVerificationAdmin):
    list_display = (
        "id",
        "case",
        "attempt_number",
        "status",
        "decision_source",
        "valid_until",
        "created_at",
    )
    list_filter = ("status", "decision_source")
    search_fields = ("=id", "=case_id")
    ordering = ("-created_at",)


@admin.register(BusinessVerification)
class BusinessVerificationAdmin(ReadOnlyVerificationAdmin):
    list_display = (
        "id",
        "case",
        "attempt_number",
        "status",
        "decision_source",
        "valid_until",
        "created_at",
    )
    list_filter = ("status", "decision_source")
    search_fields = ("=id", "=case_id")
    ordering = ("-created_at",)


@admin.register(VerificationDocument)
class VerificationDocumentAdmin(ReadOnlyVerificationAdmin):
    list_display = (
        "id",
        "case",
        "purpose",
        "status",
        "media_type",
        "byte_size",
        "uploaded_at",
    )
    list_filter = ("purpose", "status", "media_type")
    search_fields = ("=id", "=case_id")
    ordering = ("-uploaded_at",)
    readonly_fields = (
        "id",
        "case",
        "uploaded_by",
        "purpose",
        "status",
        "media_type",
        "byte_size",
        "uploaded_at",
        "reviewed_at",
        "retention_until",
        "deleted_at",
        "created_at",
        "updated_at",
    )
    fields = readonly_fields

    def has_view_permission(self, request, obj=None):
        del obj
        user = request.user
        return bool(
            user.is_active
            and user.is_staff
            and user.has_perm("host_verification.view_verification_document")
        )


@admin.register(ListingAuthorizationCheck)
class ListingAuthorizationCheckAdmin(ReadOnlyVerificationAdmin):
    list_display = (
        "id",
        "listing",
        "case",
        "authority_basis",
        "status",
        "valid_until",
        "created_at",
    )
    list_filter = ("authority_basis", "status", "decision_source")
    search_fields = ("=id", "=case_id", "=listing_id")
    ordering = ("-created_at",)


@admin.register(VerificationStatusHistory)
class VerificationStatusHistoryAdmin(ReadOnlyVerificationAdmin):
    list_display = (
        "id",
        "case",
        "subject_type",
        "event_type",
        "previous_status",
        "new_status",
        "actor",
        "created_at",
    )
    list_filter = ("subject_type", "event_type", "new_status")
    search_fields = ("=id", "=case_id", "reason_code")
    ordering = ("-created_at",)
