from django.urls import path

from .views import (
    ArchiveListingView,
    ListingAddressView,
    ListingCollectionView,
    ListingDetailView,
    ListingPhotoCollectionView,
    ListingPhotoDetailView,
    ListingRouteNotFoundView,
    ListingRulesView,
    SubmitListingView,
)

app_name = "listings-api"

urlpatterns = [
    path("", ListingCollectionView.as_view(), name="listing-collection"),
    path("<uuid:listing_id>/", ListingDetailView.as_view(), name="listing-detail"),
    path(
        "<uuid:listing_id>/address/",
        ListingAddressView.as_view(),
        name="listing-address",
    ),
    path(
        "<uuid:listing_id>/rules/",
        ListingRulesView.as_view(),
        name="listing-rules",
    ),
    path(
        "<uuid:listing_id>/photos/",
        ListingPhotoCollectionView.as_view(),
        name="listing-photo-collection",
    ),
    path(
        "<uuid:listing_id>/photos/<uuid:photo_id>/",
        ListingPhotoDetailView.as_view(),
        name="listing-photo-detail",
    ),
    path(
        "<uuid:listing_id>/submit/",
        SubmitListingView.as_view(),
        name="listing-submit",
    ),
    path(
        "<uuid:listing_id>/archive/",
        ArchiveListingView.as_view(),
        name="listing-archive",
    ),
    path(
        "<path:invalid_path>",
        ListingRouteNotFoundView.as_view(),
        name="not-found",
    ),
]
