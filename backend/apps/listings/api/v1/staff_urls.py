from django.urls import path

from .views import (
    ApproveListingView,
    ListingRouteNotFoundView,
    PendingReviewListingsView,
    ReinstateListingView,
    RejectListingView,
    StaffListingDetailView,
    SuspendListingView,
)

app_name = "listings-staff-api"

urlpatterns = [
    path("", PendingReviewListingsView.as_view(), name="pending-review-list"),
    path("<uuid:listing_id>/", StaffListingDetailView.as_view(), name="detail"),
    path("<uuid:listing_id>/approve/", ApproveListingView.as_view(), name="approve"),
    path("<uuid:listing_id>/reject/", RejectListingView.as_view(), name="reject"),
    path("<uuid:listing_id>/suspend/", SuspendListingView.as_view(), name="suspend"),
    path(
        "<uuid:listing_id>/reinstate/",
        ReinstateListingView.as_view(),
        name="reinstate",
    ),
    path(
        "<path:invalid_path>",
        ListingRouteNotFoundView.as_view(),
        name="not-found",
    ),
]
