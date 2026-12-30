
from django.contrib import admin

from .models import ListingStatusHistory


@admin.register(ListingStatusHistory)
class ListingStatusHistoryAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "listing",
        "actor",
        "action",
        "previous_status",
        "new_status",
        "created_at",
    )
    list_filter = ("action", "previous_status", "new_status")
    ordering = ("-created_at",)
    readonly_fields = (
        "id",
        "listing",
        "actor",
        "action",
        "previous_status",
        "new_status",
        "reason",
        "created_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
