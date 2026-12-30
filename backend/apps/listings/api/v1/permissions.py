from rest_framework.permissions import BasePermission


class StaffListingPermission(BasePermission):
    permission_name = None

    def has_permission(self, request, view):
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and user.is_staff
            and self.permission_name
            and user.has_perm(self.permission_name)
        )


class CanModerateListings(StaffListingPermission):
    permission_name = "listings.moderate_listing"


class CanSuspendListings(StaffListingPermission):
    permission_name = "listings.suspend_listing"


class CanViewListingModeration(StaffListingPermission):
    def has_permission(self, request, view):
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and user.is_staff
            and (
                user.has_perm("listings.moderate_listing")
                or user.has_perm("listings.suspend_listing")
            )
        )
