from django.db.models import Prefetch

from .models import (
    Listing,
    ListingPhoto,
    ListingStatus,
)


def _listing_details():
    return Listing.objects.select_related("address", "rules").prefetch_related(
        Prefetch(
            "photos",
            queryset=ListingPhoto.objects.order_by("display_order", "pk"),
        )
    )


def host_listings(actor):
    return _listing_details().filter(host_id=actor.pk).order_by("-updated_at", "pk")


def host_listing(actor, listing_id):
    return host_listings(actor).filter(pk=listing_id).first()


def pending_review_listings():
    return (
        _listing_details()
        .filter(
            status=ListingStatus.PENDING_REVIEW,
            archived_at__isnull=True,
        )
        .order_by("created_at", "pk")
    )


def listing_details(listing_id):
    return _listing_details().filter(pk=listing_id).first()
