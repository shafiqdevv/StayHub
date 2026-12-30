from decimal import Decimal
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth.models import Permission
from django.middleware.csrf import get_token
from django.test import RequestFactory
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from apps.accounts.models import User, UserRole
from apps.listings.models import (
    Listing,
    ListingAddress,
    ListingPhoto,
    ListingRules,
    ListingStatus,
)
from apps.listings.services import (
    create_draft_listing,
    submit_listing_for_review,
)
from apps.listings.verification import VerificationResult


def _complete_listing(host, status_value=ListingStatus.DRAFT):
    listing = create_draft_listing(
        host,
        {
            "title": "API Test Stay",
            "description": "A test accommodation.",
            "accommodation_type": "apartment",
            "booking_mode": "request",
            "max_guests": 3,
            "bedrooms": 1,
            "beds": 2,
            "bathrooms": Decimal("1.0"),
            "nightly_price": Decimal("100.00"),
            "currency": "EUR",
            "cancellation_policy": "moderate",
        },
    )
    ListingAddress.objects.create(
        listing=listing,
        country="FR",
        city="Paris",
        postal_code="75001",
        street_address="12 Private Rue",
        latitude=Decimal("48.856600"),
        longitude=Decimal("2.352200"),
    )
    ListingRules.objects.create(listing=listing)
    for number in range(5):
        ListingPhoto.objects.create(
            listing=listing,
            storage_key=f"private/{listing.pk}/{number}.jpg",
            is_cover=number == 0,
            mime_type="image/jpeg",
            byte_size=1000,
            width=640,
            height=480,
        )
    if status_value != ListingStatus.DRAFT:
        Listing.objects.filter(pk=listing.pk).update(status=status_value)
        listing.status = status_value
    return listing


class ListingHostAPITests(APITestCase):
    def setUp(self):
        self.host = User.objects.create_user(
            email="api-host@example.com",
            password="test-password",
            first_name="API",
            last_name="Host",
        )
        UserRole.objects.create(user=self.host, role=UserRole.Role.HOST)
        self.client.force_authenticate(self.host)

    def test_create_draft_and_reject_unknown_or_protected_fields(self):
        response = self.client.post(
            "/api/v1/listings/",
            {"title": "Starter Draft"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["status"], ListingStatus.DRAFT)
        self.assertNotIn("host", response.data)
        self.assertNotIn("host_id", response.data)
        self.assertNotIn("identity_verification", response.data)

        for field in ("host_id", "status", "archived_at"):
            with self.subTest(field=field):
                rejected = self.client.post(
                    "/api/v1/listings/",
                    {field: "private-sensitive-value"},
                    format="json",
                )
                self.assertEqual(rejected.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn(field, rejected.data["errors"])
                self.assertNotIn("private-sensitive-value", str(rejected.data))

    def test_create_requires_host_role(self):
        guest = User.objects.create_user(
            email="api-guest@example.com",
            password="test-password",
            first_name="API",
            last_name="Guest",
        )
        self.client.force_authenticate(guest)

        response = self.client.post("/api/v1/listings/", {}, format="json")

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(response.data["status"], status.HTTP_403_FORBIDDEN)

    def test_anonymous_requests_require_authentication(self):
        self.client.force_authenticate(None)

        response = self.client.get("/api/v1/listings/")

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(response.data["status"], status.HTTP_403_FORBIDDEN)

    def test_session_authentication_enforces_csrf_for_unsafe_requests(self):
        client = APIClient(enforce_csrf_checks=True)
        client.force_login(self.host)
        listing = create_draft_listing(self.host)
        photo = ListingPhoto.objects.create(
            listing=listing,
            storage_key="private/csrf-test.jpg",
        )

        missing_token = client.post(
            "/api/v1/listings/",
            {"title": "Missing CSRF"},
            format="json",
        )
        self.assertEqual(missing_token.status_code, status.HTTP_403_FORBIDDEN)
        missing_patch_token = client.patch(
            f"/api/v1/listings/{listing.pk}/",
            {"title": "Blocked without CSRF"},
            format="json",
        )
        self.assertEqual(
            missing_patch_token.status_code,
            status.HTTP_403_FORBIDDEN,
        )
        missing_delete_token = client.delete(
            f"/api/v1/listings/{listing.pk}/photos/{photo.pk}/"
        )
        self.assertEqual(
            missing_delete_token.status_code,
            status.HTTP_403_FORBIDDEN,
        )

        csrf_request = RequestFactory().get("/")
        valid_token = get_token(csrf_request)
        client.cookies[settings.CSRF_COOKIE_NAME] = csrf_request.META["CSRF_COOKIE"]

        invalid_token = client.post(
            "/api/v1/listings/",
            {"title": "Invalid CSRF"},
            format="json",
            HTTP_X_CSRFTOKEN="invalid-token",
        )
        self.assertEqual(invalid_token.status_code, status.HTTP_403_FORBIDDEN)
        invalid_patch_token = client.patch(
            f"/api/v1/listings/{listing.pk}/",
            {"title": "Blocked with invalid CSRF"},
            format="json",
            HTTP_X_CSRFTOKEN="invalid-token",
        )
        self.assertEqual(
            invalid_patch_token.status_code,
            status.HTTP_403_FORBIDDEN,
        )

        valid_request = client.post(
            "/api/v1/listings/",
            {"title": "Valid CSRF"},
            format="json",
            HTTP_X_CSRFTOKEN=valid_token,
        )
        self.assertEqual(valid_request.status_code, status.HTTP_201_CREATED)
        valid_patch = client.patch(
            f"/api/v1/listings/{listing.pk}/",
            {"title": "Allowed with CSRF"},
            format="json",
            HTTP_X_CSRFTOKEN=valid_token,
        )
        self.assertEqual(valid_patch.status_code, status.HTTP_200_OK)
        valid_delete = client.delete(
            f"/api/v1/listings/{listing.pk}/photos/{photo.pk}/",
            HTTP_X_CSRFTOKEN=valid_token,
        )
        self.assertEqual(valid_delete.status_code, status.HTTP_204_NO_CONTENT)

    def test_host_collection_is_paginated_and_isolated(self):
        for number in range(23):
            Listing.objects.create(host=self.host, title=f"Owned {number}")
        other_host = User.objects.create_user(
            email="api-other-host@example.com",
            password="test-password",
            first_name="Other",
            last_name="Host",
        )
        Listing.objects.create(host=other_host, title="Not owned")

        response = self.client.get("/api/v1/listings/?page_size=2")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 23)
        self.assertEqual(len(response.data["results"]), 2)
        self.assertNotIn(
            "Not owned",
            [listing["title"] for listing in response.data["results"]],
        )

        capped_page = self.client.get("/api/v1/listings/?page_size=100000")
        self.assertEqual(capped_page.status_code, status.HTTP_200_OK)
        self.assertEqual(len(capped_page.data["results"]), 23)

        malformed_page = self.client.get("/api/v1/listings/?page=not-a-number")
        self.assertEqual(malformed_page.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(
            malformed_page["Content-Type"],
            "application/problem+json",
        )

    def test_host_detail_and_patch_are_owner_scoped(self):
        listing = _complete_listing(self.host)
        other_host = User.objects.create_user(
            email="api-another-host@example.com",
            password="test-password",
            first_name="Another",
            last_name="Host",
        )
        UserRole.objects.create(user=other_host, role=UserRole.Role.HOST)
        self.client.force_authenticate(other_host)

        response = self.client.get(f"/api/v1/listings/{listing.pk}/")
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

        response = self.client.patch(
            f"/api/v1/listings/{listing.pk}/",
            {"title": "Unauthorized edit"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        listing.refresh_from_db()
        self.assertEqual(listing.title, "API Test Stay")

    def test_address_rules_and_listing_updates_use_services(self):
        listing = _complete_listing(self.host)

        response = self.client.patch(
            f"/api/v1/listings/{listing.pk}/",
            {"title": "Updated by host"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["title"], "Updated by host")

        response = self.client.patch(
            f"/api/v1/listings/{listing.pk}/address/",
            {"city": "Lyon"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["address"]["city"], "Lyon")

        response = self.client.patch(
            f"/api/v1/listings/{listing.pk}/rules/",
            {"min_nights": 3},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["rules"]["min_nights"], 3)

    def test_photo_operations_never_return_storage_keys(self):
        listing = create_draft_listing(self.host)
        response = self.client.post(
            f"/api/v1/listings/{listing.pk}/photos/",
            {"storage_key": "private/new-photo.jpg", "is_cover": True},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        photo = response.data["photos"][0]
        self.assertNotIn("storage_key", photo)
        self.assertNotIn("url", photo)
        photo_id = photo["id"]

        response = self.client.patch(
            f"/api/v1/listings/{listing.pk}/photos/{photo_id}/",
            {"caption": "Kitchen"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertNotIn("storage_key", response.data["photos"][0])

        response = self.client.delete(
            f"/api/v1/listings/{listing.pk}/photos/{photo_id}/"
        )
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)

    def test_private_address_is_not_visible_to_other_hosts(self):
        listing = _complete_listing(self.host)
        other_user = User.objects.create_user(
            email="api-private-viewer@example.com",
            password="test-password",
            first_name="Private",
            last_name="Viewer",
        )
        self.client.force_authenticate(other_user)

        response = self.client.get(f"/api/v1/listings/{listing.pk}/")

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertNotIn("12 Private Rue", str(response.data))

    def test_other_host_cannot_change_listing_or_photo_by_uuid(self):
        foreign_listing = _complete_listing(self.host)
        foreign_photo = foreign_listing.photos.first()
        other_host = User.objects.create_user(
            email="api-photo-attacker@example.com",
            password="test-password",
            first_name="Photo",
            last_name="Attacker",
        )
        UserRole.objects.create(user=other_host, role=UserRole.Role.HOST)
        self.client.force_authenticate(other_host)

        response = self.client.patch(
            f"/api/v1/listings/{foreign_listing.pk}/photos/{foreign_photo.pk}/",
            {"caption": "Unauthorized"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        response = self.client.delete(
            f"/api/v1/listings/{foreign_listing.pk}/photos/{foreign_photo.pk}/"
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        response = self.client.patch(
            f"/api/v1/listings/{foreign_listing.pk}/address/",
            {"city": "Attacker City"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        owned_listing = create_draft_listing(other_host)
        response = self.client.patch(
            f"/api/v1/listings/{owned_listing.pk}/photos/{foreign_photo.pk}/",
            {"caption": "Cross-listing photo ID"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

        foreign_photo.refresh_from_db()
        self.assertNotEqual(foreign_photo.caption, "Unauthorized")
        self.assertTrue(
            ListingAddress.objects.filter(
                listing=foreign_listing,
                city="Paris",
            ).exists()
        )

    def test_malformed_listing_uuid_is_a_problem_details_not_found(self):
        response = self.client.get("/api/v1/listings/not-a-uuid/")

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(response["Content-Type"], "application/problem+json")

    def test_invalid_payload_and_domain_state_use_problem_details(self):
        listing = _complete_listing(self.host, ListingStatus.APPROVED)
        response = self.client.patch(
            f"/api/v1/listings/{listing.pk}/",
            {"status": ListingStatus.DRAFT},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data["type"], "about:blank")
        self.assertIn("errors", response.data)
        self.assertNotIn("private-sensitive-value", str(response.data))
        self.assertNotIn("host_id", response.data)

        response = self.client.post(
            f"/api/v1/listings/{listing.pk}/submit/",
            {},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(response.data["status"], status.HTTP_409_CONFLICT)
        self.assertNotIn("storage_key", str(response.data))

        unsupported_method = self.client.post(
            f"/api/v1/listings/{listing.pk}/",
            {},
            format="json",
        )
        self.assertEqual(
            unsupported_method.status_code,
            status.HTTP_405_METHOD_NOT_ALLOWED,
        )
        self.assertEqual(
            unsupported_method["Content-Type"],
            "application/problem+json",
        )

    def test_submit_and_archive_listing(self):
        listing = _complete_listing(self.host)
        response = self.client.post(
            f"/api/v1/listings/{listing.pk}/submit/",
            {},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["status"], ListingStatus.PENDING_REVIEW)

        draft = create_draft_listing(self.host)
        response = self.client.post(
            f"/api/v1/listings/{draft.pk}/archive/",
            {"reason": "No longer offered"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIsNotNone(response.data["archived_at"])

        response = self.client.patch(
            f"/api/v1/listings/{draft.pk}/",
            {"title": "Cannot update"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)

        response = self.client.post(
            f"/api/v1/listings/{draft.pk}/photos/",
            {"storage_key": "private/archived.jpg"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)


class ListingStaffAPITests(APITestCase):
    def setUp(self):
        self.host = User.objects.create_user(
            email="staff-api-host@example.com",
            password="test-password",
            first_name="Staff API",
            last_name="Host",
        )
        UserRole.objects.create(user=self.host, role=UserRole.Role.HOST)
        self.moderator = self._staff_user(
            "listing-moderator@example.com",
            "moderate_listing",
        )
        self.suspension_staff = self._staff_user(
            "listing-suspender@example.com",
            "suspend_listing",
        )
        self.listing = _complete_listing(
            self.host,
            ListingStatus.PENDING_REVIEW,
        )

    def _staff_user(self, email, codename):
        user = User.objects.create_user(
            email=email,
            password="test-password",
            first_name="Staff",
            last_name="User",
            is_staff=True,
        )
        permission = Permission.objects.get(
            content_type__app_label="listings",
            codename=codename,
        )
        user.user_permissions.add(permission)
        return user

    def test_pending_collection_and_moderation_detail_require_permissions(self):
        client = APIClient()
        client.force_authenticate(self.host)
        response = client.get("/api/v1/staff/listings/")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        staff_without_permission = User.objects.create_user(
            email="listing-no-permission@example.com",
            password="test-password",
            first_name="Staff",
            last_name="Unprivileged",
            is_staff=True,
        )
        client.force_authenticate(staff_without_permission)
        response = client.get("/api/v1/staff/listings/")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        non_staff_with_permission = User.objects.create_user(
            email="listing-permission-nonstaff@example.com",
            password="test-password",
            first_name="Non-staff",
            last_name="Moderator",
            is_staff=False,
        )
        non_staff_with_permission.user_permissions.add(
            Permission.objects.get(
                content_type__app_label="listings",
                codename="moderate_listing",
            )
        )
        client.force_authenticate(non_staff_with_permission)
        response = client.get("/api/v1/staff/listings/")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        client.force_authenticate(self.moderator)
        response = client.get("/api/v1/staff/listings/?page_size=1")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 1)

        response = client.get(f"/api/v1/staff/listings/{self.listing.pk}/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.data["address"]["street_address"],
            "12 Private Rue",
        )
        self.assertNotIn("storage_key", str(response.data))
        self.assertNotIn("identity_verification", str(response.data))

    def test_approval_is_fail_closed_and_maps_verification_errors(self):
        client = APIClient()
        client.force_authenticate(self.moderator)

        response = client.post(
            f"/api/v1/staff/listings/{self.listing.pk}/approve/",
            {},
            format="json",
        )
        self.assertEqual(
            response.status_code,
            status.HTTP_503_SERVICE_UNAVAILABLE,
        )
        self.assertEqual(response.data["status"], status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertEqual(response.data["type"], "about:blank")
        self.assertNotIn(
            "check_host_and_listing_verification",
            str(response.data),
        )
        self.assertNotIn("VerificationResult", str(response.data))
        self.listing.refresh_from_db()
        self.assertEqual(self.listing.status, ListingStatus.PENDING_REVIEW)

        with patch(
            "apps.listings.services.check_host_and_listing_verification",
            return_value=VerificationResult(False, True),
        ):
            response = client.post(
                f"/api/v1/staff/listings/{self.listing.pk}/approve/",
                {},
                format="json",
            )
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertNotIn("identity_verified", str(response.data))
        self.listing.refresh_from_db()
        self.assertEqual(self.listing.status, ListingStatus.PENDING_REVIEW)

        with patch(
            "apps.listings.services.check_host_and_listing_verification",
            return_value=VerificationResult(True, True),
        ):
            response = client.post(
                f"/api/v1/staff/listings/{self.listing.pk}/approve/",
                {},
                format="json",
            )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["status"], ListingStatus.APPROVED)

    def test_reject_suspend_and_reinstate_permissions_and_reasons(self):
        client = APIClient()
        client.force_authenticate(self.moderator)

        response = client.post(
            f"/api/v1/staff/listings/{self.listing.pk}/reject/",
            {},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("reason", response.data["errors"])

        for reason in ("   ", "x" * 2001):
            with self.subTest(reason_length=len(reason)):
                response = client.post(
                    f"/api/v1/staff/listings/{self.listing.pk}/reject/",
                    {"reason": reason},
                    format="json",
                )
                self.assertEqual(
                    response.status_code,
                    status.HTTP_400_BAD_REQUEST,
                )

        response = client.post(
            f"/api/v1/staff/listings/{self.listing.pk}/reject/",
            {"reason": "Missing details"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["status"], ListingStatus.REJECTED)

        # Re-submit the rejected listing through the existing host service.
        submit_listing_for_review(self.host, self.listing.pk)
        with patch(
            "apps.listings.services.check_host_and_listing_verification",
            return_value=VerificationResult(True, True),
        ):
            client.post(
                f"/api/v1/staff/listings/{self.listing.pk}/approve/",
                {},
                format="json",
            )

        response = client.post(
            f"/api/v1/staff/listings/{self.listing.pk}/suspend/",
            {"reason": "Policy violation"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        client.force_authenticate(self.suspension_staff)
        for reason in ("   ", "x" * 2001):
            with self.subTest(suspension_reason_length=len(reason)):
                response = client.post(
                    f"/api/v1/staff/listings/{self.listing.pk}/suspend/",
                    {"reason": reason},
                    format="json",
                )
                self.assertEqual(
                    response.status_code,
                    status.HTTP_400_BAD_REQUEST,
                )

        response = client.post(
            f"/api/v1/staff/listings/{self.listing.pk}/suspend/",
            {"reason": "Policy violation"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["status"], ListingStatus.SUSPENDED)

        response = client.post(
            f"/api/v1/staff/listings/{self.listing.pk}/reinstate/",
            {},
            format="json",
        )
        self.assertEqual(
            response.status_code,
            status.HTTP_503_SERVICE_UNAVAILABLE,
        )
        self.assertNotIn(
            "check_host_and_listing_verification",
            str(response.data),
        )
        self.listing.refresh_from_db()
        self.assertEqual(self.listing.status, ListingStatus.SUSPENDED)

        with patch(
            "apps.listings.services.check_host_and_listing_verification",
            return_value=VerificationResult(False, True),
        ):
            response = client.post(
                f"/api/v1/staff/listings/{self.listing.pk}/reinstate/",
                {},
                format="json",
            )
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.listing.refresh_from_db()
        self.assertEqual(self.listing.status, ListingStatus.SUSPENDED)

        with patch(
            "apps.listings.services.check_host_and_listing_verification",
            return_value=VerificationResult(True, True),
        ):
            response = client.post(
                f"/api/v1/staff/listings/{self.listing.pk}/reinstate/",
                {},
                format="json",
            )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["status"], ListingStatus.APPROVED)
