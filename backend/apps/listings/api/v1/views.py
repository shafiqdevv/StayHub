from http.client import responses as HTTP_RESPONSES

from django.http import Http404
from rest_framework import serializers, status
from rest_framework.exceptions import APIException
from rest_framework.generics import GenericAPIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.listings.exceptions import (
    InvalidListingState,
    ListingAuthorizationError,
    ListingNotFound,
    ListingValidationError,
    ListingVerificationRequired,
    ListingVerificationUnavailable,
)
from apps.listings.selectors import (
    host_listing,
    host_listings,
    listing_details,
    pending_review_listings,
)
from apps.listings.services import (
    add_listing_photo,
    approve_listing,
    archive_listing,
    create_draft_listing,
    reinstate_listing,
    reject_listing,
    remove_listing_photo,
    submit_listing_for_review,
    suspend_listing,
    update_listing,
    update_listing_address,
    update_listing_photo,
    update_listing_rules,
)

from .pagination import ListingPageNumberPagination
from .permissions import (
    CanModerateListings,
    CanSuspendListings,
    CanViewListingModeration,
)
from .serializers import (
    AddressWriteSerializer,
    ListingReadSerializer,
    ListingWriteSerializer,
    OptionalReasonSerializer,
    PhotoWriteSerializer,
    ReasonSerializer,
    RulesWriteSerializer,
    StrictInputSerializer,
)


class _DomainAPIException(APIException):
    status_code = status.HTTP_400_BAD_REQUEST
    default_code = "listing_error"


class _Forbidden(_DomainAPIException):
    status_code = status.HTTP_403_FORBIDDEN
    default_code = "listing_forbidden"


class _NotFound(_DomainAPIException):
    status_code = status.HTTP_404_NOT_FOUND
    default_code = "listing_not_found"


class _Conflict(_DomainAPIException):
    status_code = status.HTTP_409_CONFLICT
    default_code = "listing_conflict"


class _VerificationUnavailable(_DomainAPIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_code = "verification_unavailable"


class EmptyInputSerializer(StrictInputSerializer):
    pass


class ListingsAPIView(GenericAPIView):
    def handle_exception(self, exc):
        if isinstance(exc, ListingValidationError):
            exc = serializers.ValidationError(exc.errors)
        elif isinstance(exc, ListingNotFound):
            exc = _NotFound(str(exc))
        elif isinstance(exc, ListingAuthorizationError):
            exc = _Forbidden(str(exc))
        elif isinstance(exc, (InvalidListingState, ListingVerificationRequired)):
            exc = _Conflict(str(exc))
        elif isinstance(exc, ListingVerificationUnavailable):
            exc = _VerificationUnavailable(str(exc))
        elif isinstance(exc, Http404):
            exc = _NotFound("The requested listing resource was not found.")

        response = super().handle_exception(exc)
        if response is None:
            return None

        status_code = response.status_code
        data = response.data
        errors = None
        detail = None
        if isinstance(data, dict):
            errors = {key: value for key, value in data.items() if key != "detail"}
            raw_detail = data.get("detail")
            if raw_detail is not None:
                detail = str(raw_detail)
        elif isinstance(data, list):
            errors = {"non_field_errors": data}
        else:
            detail = str(data)

        response.data = {
            "type": "about:blank",
            "title": HTTP_RESPONSES.get(status_code, "Error"),
            "status": status_code,
            "detail": detail or "The request could not be completed.",
            "instance": self.request.path,
        }
        if errors:
            response.data["errors"] = errors
        response.content_type = "application/problem+json"
        return response

    def listing_data(self, listing):
        detailed_listing = listing_details(listing.pk) or listing
        return ListingReadSerializer(detailed_listing).data

    def validate_request(self, serializer_class, request, *, partial=False):
        serializer = serializer_class(
            data=request.data,
            partial=partial,
            context=self.get_serializer_context(),
        )
        serializer.is_valid(raise_exception=True)
        return serializer.validated_data

    def validate_empty_request(self, request):
        self.validate_request(EmptyInputSerializer, request)


class ListingRouteNotFoundView(ListingsAPIView):
    permission_classes = ()

    def _not_found(self, request, version=None, invalid_path=None):
        raise ListingNotFound("The requested Listings API resource was not found.")

    get = _not_found
    post = _not_found
    put = _not_found
    patch = _not_found
    delete = _not_found
    head = _not_found
    options = _not_found


class ListingCollectionView(ListingsAPIView):
    permission_classes = (IsAuthenticated,)
    pagination_class = ListingPageNumberPagination

    def get(self, request, version=None):
        listings = host_listings(request.user)
        page = self.paginate_queryset(listings)
        data = ListingReadSerializer(page, many=True).data
        return self.get_paginated_response(data)

    def post(self, request, version=None):
        fields = self.validate_request(ListingWriteSerializer, request)
        listing = create_draft_listing(request.user, fields)
        return Response(
            self.listing_data(listing),
            status=status.HTTP_201_CREATED,
        )


class ListingDetailView(ListingsAPIView):
    permission_classes = (IsAuthenticated,)

    def get(self, request, listing_id, version=None):
        listing = host_listing(request.user, listing_id)
        if listing is None:
            raise ListingNotFound("Listing does not exist.")
        return Response(ListingReadSerializer(listing).data)

    def patch(self, request, listing_id, version=None):
        changes = self.validate_request(
            ListingWriteSerializer,
            request,
            partial=True,
        )
        listing = update_listing(request.user, listing_id, changes)
        return Response(self.listing_data(listing))


class ListingAddressView(ListingsAPIView):
    permission_classes = (IsAuthenticated,)

    def patch(self, request, listing_id, version=None):
        changes = self.validate_request(
            AddressWriteSerializer,
            request,
            partial=True,
        )
        update_listing_address(request.user, listing_id, changes)
        listing = listing_details(listing_id)
        if listing is None:
            raise ListingNotFound("Listing does not exist.")
        return Response(ListingReadSerializer(listing).data)


class ListingRulesView(ListingsAPIView):
    permission_classes = (IsAuthenticated,)

    def patch(self, request, listing_id, version=None):
        changes = self.validate_request(
            RulesWriteSerializer,
            request,
            partial=True,
        )
        update_listing_rules(request.user, listing_id, changes)
        listing = listing_details(listing_id)
        if listing is None:
            raise ListingNotFound("Listing does not exist.")
        return Response(ListingReadSerializer(listing).data)


class ListingPhotoCollectionView(ListingsAPIView):
    permission_classes = (IsAuthenticated,)

    def post(self, request, listing_id, version=None):
        fields = self.validate_request(PhotoWriteSerializer, request)
        photo = add_listing_photo(request.user, listing_id, fields)
        return Response(
            self.listing_data(photo.listing),
            status=status.HTTP_201_CREATED,
        )


class ListingPhotoDetailView(ListingsAPIView):
    permission_classes = (IsAuthenticated,)

    def patch(self, request, listing_id, photo_id, version=None):
        changes = self.validate_request(
            PhotoWriteSerializer,
            request,
            partial=True,
        )
        photo = update_listing_photo(
            request.user,
            listing_id,
            photo_id,
            changes,
        )
        return Response(self.listing_data(photo.listing))

    def delete(self, request, listing_id, photo_id, version=None):
        remove_listing_photo(request.user, listing_id, photo_id)
        return Response(status=status.HTTP_204_NO_CONTENT)


class SubmitListingView(ListingsAPIView):
    permission_classes = (IsAuthenticated,)

    def post(self, request, listing_id, version=None):
        self.validate_empty_request(request)
        listing = submit_listing_for_review(request.user, listing_id)
        return Response(self.listing_data(listing))


class ArchiveListingView(ListingsAPIView):
    permission_classes = (IsAuthenticated,)

    def post(self, request, listing_id, version=None):
        values = self.validate_request(OptionalReasonSerializer, request)
        listing = archive_listing(
            request.user,
            listing_id,
            values.get("reason"),
        )
        return Response(self.listing_data(listing))


class PendingReviewListingsView(ListingsAPIView):
    permission_classes = (CanModerateListings,)
    pagination_class = ListingPageNumberPagination

    def get(self, request, version=None):
        listings = pending_review_listings()
        page = self.paginate_queryset(listings)
        data = ListingReadSerializer(page, many=True).data
        return self.get_paginated_response(data)


class StaffListingDetailView(ListingsAPIView):
    permission_classes = (CanViewListingModeration,)

    def get(self, request, listing_id, version=None):
        listing = listing_details(listing_id)
        if listing is None:
            raise ListingNotFound("Listing does not exist.")
        return Response(ListingReadSerializer(listing).data)


class ApproveListingView(ListingsAPIView):
    permission_classes = (CanModerateListings,)

    def post(self, request, listing_id, version=None):
        self.validate_empty_request(request)
        listing = approve_listing(request.user, listing_id)
        return Response(self.listing_data(listing))


class RejectListingView(ListingsAPIView):
    permission_classes = (CanModerateListings,)

    def post(self, request, listing_id, version=None):
        values = self.validate_request(ReasonSerializer, request)
        listing = reject_listing(request.user, listing_id, values["reason"])
        return Response(self.listing_data(listing))


class SuspendListingView(ListingsAPIView):
    permission_classes = (CanSuspendListings,)

    def post(self, request, listing_id, version=None):
        values = self.validate_request(ReasonSerializer, request)
        listing = suspend_listing(request.user, listing_id, values["reason"])
        return Response(self.listing_data(listing))


class ReinstateListingView(ListingsAPIView):
    permission_classes = (CanSuspendListings,)

    def post(self, request, listing_id, version=None):
        self.validate_empty_request(request)
        listing = reinstate_listing(request.user, listing_id)
        return Response(self.listing_data(listing))
