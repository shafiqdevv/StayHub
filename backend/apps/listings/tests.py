
import uuid
from datetime import date, time
from decimal import Decimal
from unittest import skipUnless

from django.core.exceptions import ValidationError
from django.db import DataError, IntegrityError, connection, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase
from django.utils import timezone

from apps.accounts.models import User

from .models import (
    AccommodationType,
    Amenity,
    AvailabilityBlock,
    BookingMode,
    CancellationPolicy,
    Listing,
    ListingAddress,
    ListingAmenity,
    ListingPhoto,
    ListingRules,
    ListingStatus,
)


class ListingModelTests(TestCase):
    def setUp(self):
        self.host = User.objects.create_user(
            email="host@example.com",
            password="test-password",
            first_name="Stay",
            last_name="Host",
        )

    def test_minimal_draft_creation(self):
        listing = Listing.objects.create(host=self.host)

        self.assertEqual(listing.host, self.host)
        self.assertIsNone(listing.title)
        self.assertIsNone(listing.description)
        self.assertIsNone(listing.accommodation_type)
        self.assertIsNone(listing.booking_mode)
        self.assertIsNone(listing.max_guests)
        self.assertIsNone(listing.bedrooms)
        self.assertIsNone(listing.beds)
        self.assertIsNone(listing.bathrooms)
        self.assertIsNone(listing.nightly_price)
        self.assertIsNone(listing.cancellation_policy)
        self.assertIsNone(listing.archived_at)

    def test_uuid_generation_and_default_values(self):
        listing = Listing.objects.create(host=self.host)

        self.assertIsInstance(listing.pk, uuid.UUID)
        self.assertEqual(listing.status, ListingStatus.DRAFT)
        self.assertEqual(listing.currency, "EUR")

    def test_decimal_precision_and_field_types(self):
        listing = Listing.objects.create(
            host=self.host,
            bathrooms=Decimal("1.5"),
            nightly_price=Decimal("123.456789"),
        )

        listing.refresh_from_db()
        bathrooms_field = Listing._meta.get_field("bathrooms")
        price_field = Listing._meta.get_field("nightly_price")

        self.assertEqual(bathrooms_field.max_digits, 4)
        self.assertEqual(bathrooms_field.decimal_places, 1)
        self.assertEqual(price_field.max_digits, 20)
        self.assertEqual(price_field.decimal_places, 6)
        self.assertEqual(listing.bathrooms, Decimal("1.5"))
        self.assertEqual(listing.nightly_price, Decimal("123.456789"))

    def test_all_enum_values(self):
        self.assertEqual(
            AccommodationType.values,
            [
                "apartment",
                "house",
                "villa",
                "private_room",
                "shared_room",
                "cabin",
                "guesthouse",
                "unique_stays",
            ],
        )
        self.assertEqual(
            ListingStatus.values,
            ["draft", "pending_review", "approved", "rejected", "suspended"],
        )
        self.assertEqual(BookingMode.values, ["instant", "request"])
        self.assertEqual(
            CancellationPolicy.values,
            ["flexible", "moderate", "strict"],
        )

    def test_clean_normalizes_empty_optional_text_to_null(self):
        listing = Listing(
            host=self.host,
            title="   ",
            description=" ",
        )
        listing.clean()

        self.assertIsNone(listing.title)
        self.assertIsNone(listing.description)

    @skipUnless(
        connection.vendor == "postgresql",
        "PostgreSQL constraints require PostgreSQL.",
    )
    def test_database_rejects_empty_optional_text_on_update_and_bulk_create(self):
        listing = Listing.objects.create(host=self.host)

        with (
            self.assertRaises(IntegrityError),
            transaction.atomic(),
        ):
            Listing.objects.filter(pk=listing.pk).update(title="")

        with (
            self.assertRaises(IntegrityError),
            transaction.atomic(),
        ):
            Listing.objects.bulk_create(
                [Listing(host=self.host, description="   ")],
            )

    def test_full_clean_accepts_half_increment_bathrooms(self):
        listing = Listing(
            host=self.host,
            bathrooms=Decimal("2.5"),
        )
        listing.full_clean()

    def test_full_clean_rejects_invalid_bathrooms(self):
        for value in (Decimal("-0.5"), Decimal("1.3"), Decimal("NaN")):
            with self.subTest(value=value):
                listing = Listing(host=self.host, bathrooms=value)
                with self.assertRaises(ValidationError):
                    listing.clean()

    def test_archived_at_is_nullable(self):
        listing = Listing.objects.create(host=self.host)
        self.assertIsNone(listing.archived_at)

        now = timezone.now()
        listing.archived_at = now
        listing.save(update_fields=["archived_at", "updated_at"])
        listing.refresh_from_db()
        self.assertEqual(listing.archived_at, now)

    def test_created_at_and_updated_at_are_populated(self):
        listing = Listing.objects.create(host=self.host)

        self.assertIsNotNone(listing.created_at)
        self.assertIsNotNone(listing.updated_at)

        previous_updated_at = listing.updated_at
        listing.title = "Updated title"
        listing.save(update_fields=["title", "updated_at"])
        listing.refresh_from_db()

        self.assertGreaterEqual(listing.updated_at, previous_updated_at)

    def test_duplicate_titles_are_allowed(self):
        Listing.objects.create(host=self.host, title="Seaside Home")
        Listing.objects.create(host=self.host, title="Seaside Home")

        self.assertEqual(
            Listing.objects.filter(title="Seaside Home").count(),
            2,
        )

    def test_host_foreign_key_protects_host_deletion(self):
        Listing.objects.create(host=self.host)

        with self.assertRaises(ProtectedError):
            self.host.delete()

    def test_correct_table_constraints_and_indexes(self):
        self.assertEqual(Listing._meta.db_table, "listings")
        self.assertEqual(
            {constraint.name for constraint in Listing._meta.constraints},
            {
                "listings_status_valid",
                "listings_title_nonempty",
                "listings_description_nonempty",
                "listings_accommodation_type_valid",
                "listings_booking_mode_valid",
                "listings_cancellation_policy_valid",
                "listings_currency_shape_valid",
                "listings_max_guests_positive",
                "listings_bedrooms_nonnegative",
                "listings_beds_nonnegative",
                "listings_bathrooms_nonnegative",
                "listings_nightly_price_nonnegative",
                "listings_id_host_uq",
            },
        )
        self.assertEqual(
            {(tuple(index.fields), index.name) for index in Listing._meta.indexes},
            {
                (("host", "status"), "listings_host_status_idx"),
                (("status", "created_at"), "listings_status_created_idx"),
            },
        )

        host_field = Listing._meta.get_field("host")
        self.assertFalse(host_field.db_index)
        self.assertEqual(host_field.remote_field.on_delete.__name__, "PROTECT")

    @skipUnless(
        connection.vendor == "postgresql",
        "PostgreSQL constraint tests require PostgreSQL.",
    )
    def test_invalid_status_rejected_at_database(self):
        with (
            self.assertRaises(IntegrityError),
            transaction.atomic(),
        ):
            Listing.objects.create(host=self.host, status="published")

    @skipUnless(
        connection.vendor == "postgresql",
        "PostgreSQL constraint tests require PostgreSQL.",
    )
    def test_invalid_optional_enum_values_rejected_at_database(self):
        invalid_values = (
            {"accommodation_type": "studio"},
            {"booking_mode": "request_to_book"},
            {"cancellation_policy": "firm"},
        )
        for field_values in invalid_values:
            with (
                self.subTest(field_values=field_values),
                self.assertRaises((IntegrityError, DataError)),
                transaction.atomic(),
            ):
                Listing.objects.create(host=self.host, **field_values)

    @skipUnless(
        connection.vendor == "postgresql",
        "PostgreSQL constraint tests require PostgreSQL.",
    )
    def test_currency_shape_rejected_at_database(self):
        for currency in ("eur", "EURO", "€", "EU", "EU\n"):
            with (
                self.subTest(currency=currency),
                self.assertRaises((IntegrityError, DataError)),
                transaction.atomic(),
            ):
                Listing.objects.create(host=self.host, currency=currency)

    @skipUnless(
        connection.vendor == "postgresql",
        "PostgreSQL constraint tests require PostgreSQL.",
    )
    def test_null_optional_values_accepted_at_database(self):
        listing = Listing.objects.create(
            host=self.host,
            accommodation_type=None,
            booking_mode=None,
            cancellation_policy=None,
            currency=None,
            max_guests=None,
            bedrooms=None,
            beds=None,
            bathrooms=None,
            nightly_price=None,
        )
        self.assertIsNone(listing.currency)

    @skipUnless(
        connection.vendor == "postgresql",
        "PostgreSQL constraint tests require PostgreSQL.",
    )
    def test_negative_numeric_values_rejected_at_database(self):
        invalid_values = (
            {"max_guests": 0},
            {"bedrooms": -1},
            {"beds": -1},
            {"bathrooms": Decimal("-0.5")},
            {"nightly_price": Decimal("-0.01")},
        )
        for field_values in invalid_values:
            with (
                self.subTest(field_values=field_values),
                self.assertRaises((IntegrityError, DataError)),
                transaction.atomic(),
            ):
                Listing.objects.create(host=self.host, **field_values)

    @skipUnless(
        connection.vendor == "postgresql",
        "PostgreSQL constraint tests require PostgreSQL.",
    )
    def test_zero_numeric_values_accepted_at_database(self):
        listing = Listing.objects.create(
            host=self.host,
            bedrooms=0,
            beds=0,
            bathrooms=Decimal("0.0"),
            nightly_price=Decimal("0.000000"),
        )
        listing.refresh_from_db()

        self.assertEqual(listing.bedrooms, 0)
        self.assertEqual(listing.beds, 0)
        self.assertEqual(listing.bathrooms, Decimal("0.0"))
        self.assertEqual(listing.nightly_price, Decimal("0.000000"))

    @skipUnless(
        connection.vendor == "postgresql",
        "PostgreSQL constraint tests require PostgreSQL.",
    )
    def test_bathroom_increment_rejected_at_database(self):
        with (
            self.assertRaises(IntegrityError),
            transaction.atomic(),
        ):
            Listing.objects.create(
                host=self.host,
                bathrooms=Decimal("1.3"),
            )

    @skipUnless(
        connection.vendor == "postgresql",
        "PostgreSQL constraint tests require PostgreSQL.",
    )
    def test_nonfinite_numeric_values_rejected_at_database(self):
        for field_name in ("bathrooms", "nightly_price"):
            for value in (
                Decimal("NaN"),
                Decimal("Infinity"),
                Decimal("-Infinity"),
            ):
                with (
                    self.subTest(field_name=field_name, value=value),
                    self.assertRaises((IntegrityError, DataError)),
                    transaction.atomic(),
                    connection.cursor() as cursor,
                ):
                    cursor.execute(
                        'INSERT INTO listings '
                        '(id, host_id, status, created_at, updated_at, '
                        f'"{field_name}") '
                        "VALUES (%s, %s, 'draft', NOW(), NOW(), %s)",
                        [uuid.uuid4(), self.host.pk, value],
                    )


class RelatedListingsModelTests(TestCase):
    def setUp(self):
        self.host = User.objects.create_user(
            email="related-host@example.com",
            password="test-password",
            first_name="Related",
            last_name="Host",
        )
        self.listing = Listing.objects.create(host=self.host)

    def test_uuid_primary_keys(self):
        address = ListingAddress.objects.create(
            listing=self.listing,
            country="FR",
        )
        amenity = Amenity.objects.create(
            name="Fast Wi-Fi",
            slug="fast-wifi",
            category="internet",
        )
        photo = ListingPhoto.objects.create(
            listing=self.listing,
            storage_key="listings/photo.jpg",
        )
        listing_amenity = ListingAmenity.objects.create(
            listing=self.listing,
            amenity=amenity,
        )
        block = AvailabilityBlock.objects.create(
            listing=self.listing,
            start_date=date(2026, 7, 1),
            end_date=date(2026, 7, 3),
        )
        rules = ListingRules.objects.create(listing=self.listing)

        for instance in (
            address,
            photo,
            amenity,
            listing_amenity,
            block,
            rules,
        ):
            self.assertIsInstance(instance.pk, uuid.UUID)

    def test_address_one_to_one_and_nullable_draft_fields(self):
        address = ListingAddress.objects.create(listing=self.listing)
        self.assertEqual(address.country, "FR")
        self.assertIsNone(address.city)
        self.assertIsNone(address.postal_code)
        self.assertIsNone(address.street_address)
        self.assertIsNone(address.latitude)
        self.assertIsNone(address.longitude)

        with self.assertRaises(IntegrityError), transaction.atomic():
            ListingAddress.objects.create(
                listing=self.listing,
                country="DE",
            )

    def test_address_clean_normalizes_optional_text(self):
        address = ListingAddress(
            listing=self.listing,
            city=" ",
            postal_code="\t",
            street_address=" 12 Rue Test ",
        )
        address.clean()
        self.assertIsNone(address.city)
        self.assertIsNone(address.postal_code)
        self.assertEqual(address.street_address, "12 Rue Test")

    def test_address_clean_requires_paired_coordinates(self):
        address = ListingAddress(
            listing=self.listing,
            latitude=Decimal("48.856613"),
        )
        with self.assertRaises(ValidationError):
            address.clean()

    @skipUnless(
        connection.vendor == "postgresql",
        "PostgreSQL constraints require PostgreSQL.",
    )
    def test_address_database_constraints(self):
        invalid_values = (
            {"country": "fra"},
            {"country": "Fr"},
            {"country": "F1"},
            {"country": "F\n"},
            {"latitude": Decimal("-90.000001")},
            {"longitude": Decimal("180.000001")},
            {"latitude": Decimal("48.856613")},
            {"city": " "},
        )
        for field_values in invalid_values:
            with (
                self.subTest(field_values=field_values),
                self.assertRaises((IntegrityError, DataError)),
                transaction.atomic(),
            ):
                ListingAddress.objects.create(
                    listing=Listing.objects.create(host=self.host),
                    **field_values,
                )

    def test_address_listing_deletion_is_cascaded(self):
        address = ListingAddress.objects.create(
            listing=self.listing,
            country="FR",
        )
        address_id = address.pk
        self.listing.delete()
        self.assertFalse(ListingAddress.objects.filter(pk=address_id).exists())

    def test_photo_creation_and_optional_metadata(self):
        photo = ListingPhoto.objects.create(
            listing=self.listing,
            storage_key="listings/1/main.jpg",
            mime_type="image/jpeg",
            byte_size=12345,
            width=1920,
            height=1080,
        )
        self.assertEqual(photo.display_order, 0)
        self.assertFalse(photo.is_cover)
        self.assertIsNotNone(photo.created_at)
        self.assertIsNotNone(photo.updated_at)

    def test_photo_storage_key_validation(self):
        invalid_keys = (
            "",
            "https://cdn.example.com/photo.jpg",
            "mailto:photo.jpg",
            "C:photo.jpg",
            "/absolute/photo.jpg",
            "listings\\photo.jpg",
            "listings/../photo.jpg",
            "listings/./photo.jpg",
            "listings/photo name.jpg",
            "listings//photo.jpg",
        )
        for storage_key in invalid_keys:
            with self.subTest(storage_key=storage_key):
                photo = ListingPhoto(
                    listing=self.listing,
                    storage_key=storage_key,
                )
                with self.assertRaises(ValidationError):
                    photo.clean()

    @skipUnless(
        connection.vendor == "postgresql",
        "PostgreSQL constraints require PostgreSQL.",
    )
    def test_photo_database_constraints(self):
        invalid_values = (
            {"storage_key": "", "mime_type": "image/jpeg"},
            {"storage_key": "/absolute/photo.jpg"},
            {"storage_key": "listings/../photo.jpg"},
            {"storage_key": "listings/./photo.jpg"},
            {"storage_key": "mailto:photo.jpg"},
            {"storage_key": "C:photo.jpg"},
            {"storage_key": "listings/photo name.jpg"},
            {"storage_key": "listings//photo.jpg"},
            {"storage_key": "listings/photo.jpg", "caption": " "},
            {"storage_key": "listings/photo.jpg", "mime_type": " "},
            {"storage_key": "listings/photo.jpg", "byte_size": -1},
            {"storage_key": "listings/photo.jpg", "width": 0},
            {"storage_key": "listings/photo.jpg", "height": 0},
        )
        for field_values in invalid_values:
            with (
                self.subTest(field_values=field_values),
                self.assertRaises(IntegrityError),
                transaction.atomic(),
            ):
                ListingPhoto.objects.create(
                    listing=Listing.objects.create(host=self.host),
                    **field_values,
                )

        listing = Listing.objects.create(host=self.host)
        with (
            self.assertRaises(IntegrityError),
            transaction.atomic(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                'INSERT INTO listing_photos '
                '(id, listing_id, storage_key, display_order, is_cover, '
                'created_at, updated_at) '
                'VALUES (%s, %s, %s, 0, false, NOW(), NOW())',
                [uuid.uuid4(), listing.pk, "listings\\photo.jpg"],
            )

    @skipUnless(
        connection.vendor == "postgresql",
        "PostgreSQL constraints require PostgreSQL.",
    )
    def test_only_one_cover_photo_per_listing(self):
        ListingPhoto.objects.create(
            listing=self.listing,
            storage_key="listings/one.jpg",
            is_cover=True,
        )
        with (
            self.assertRaises(IntegrityError),
            transaction.atomic(),
        ):
            ListingPhoto.objects.create(
                listing=self.listing,
                storage_key="listings/two.jpg",
                is_cover=True,
            )

    def test_photo_listing_deletion_is_cascaded(self):
        photo = ListingPhoto.objects.create(
            listing=self.listing,
            storage_key="listings/photo.jpg",
        )
        photo_id = photo.pk
        self.listing.delete()
        self.assertFalse(ListingPhoto.objects.filter(pk=photo_id).exists())

    def test_amenity_creation_deactivation_and_normalization(self):
        amenity = Amenity.objects.create(
            name="Fast Wi-Fi",
            slug="fast-wifi",
            category="Internet",
        )
        amenity.is_active = False
        amenity.save(update_fields=["is_active", "updated_at"])
        amenity.refresh_from_db()
        self.assertFalse(amenity.is_active)

    @skipUnless(
        connection.vendor == "postgresql",
        "PostgreSQL constraints require PostgreSQL.",
    )
    def test_amenity_required_text_and_unique_fields(self):
        for field_values in (
            {"name": " ", "slug": "one", "category": "internet"},
            {"name": "Pool", "slug": " ", "category": "leisure"},
            {"name": "Gym", "slug": "gym", "category": " "},
            {"name": "Roof", "slug": "Upper-Slug", "category": "facility"},
        ):
            with (
                self.subTest(field_values=field_values),
                self.assertRaises(IntegrityError),
                transaction.atomic(),
            ):
                Amenity.objects.create(**field_values)

        Amenity.objects.create(
            name="Parking",
            slug="parking",
            category="facility",
        )
        with (
            self.assertRaises(IntegrityError),
            transaction.atomic(),
        ):
            Amenity.objects.create(
                name="Parking",
                slug="parking-two",
                category="facility",
            )

    def test_listing_amenity_deletion_and_protection(self):
        amenity = Amenity.objects.create(
            name="Kitchen",
            slug="kitchen",
            category="property",
        )
        listing_amenity = ListingAmenity.objects.create(
            listing=self.listing,
            amenity=amenity,
        )
        with self.assertRaises(ProtectedError):
            amenity.delete()

        listing_amenity_id = listing_amenity.pk
        self.listing.delete()
        self.assertFalse(
            ListingAmenity.objects.filter(pk=listing_amenity_id).exists()
        )

    @skipUnless(
        connection.vendor == "postgresql",
        "PostgreSQL constraints require PostgreSQL.",
    )
    def test_duplicate_listing_amenity_rejected(self):
        amenity = Amenity.objects.create(
            name="Air Conditioning",
            slug="air-conditioning",
            category="comfort",
        )
        ListingAmenity.objects.create(
            listing=self.listing,
            amenity=amenity,
        )
        with (
            self.assertRaises(IntegrityError),
            transaction.atomic(),
        ):
            ListingAmenity.objects.create(
                listing=self.listing,
                amenity=amenity,
            )

    def test_availability_interval_and_adjacent_blocks(self):
        AvailabilityBlock.objects.create(
            listing=self.listing,
            start_date=date(2026, 8, 1),
            end_date=date(2026, 8, 3),
        )
        adjacent = AvailabilityBlock.objects.create(
            listing=self.listing,
            start_date=date(2026, 8, 3),
            end_date=date(2026, 8, 5),
        )
        self.assertEqual(adjacent.start_date, date(2026, 8, 3))

    @skipUnless(
        connection.vendor == "postgresql",
        "PostgreSQL constraints require PostgreSQL.",
    )
    def test_availability_invalid_and_overlapping_blocks_rejected(self):
        with (
            self.assertRaises(IntegrityError),
            transaction.atomic(),
        ):
            AvailabilityBlock.objects.create(
                listing=self.listing,
                start_date=date(2026, 9, 5),
                end_date=date(2026, 9, 5),
            )

        AvailabilityBlock.objects.create(
            listing=self.listing,
            start_date=date(2026, 10, 1),
            end_date=date(2026, 10, 5),
        )
        with (
            self.assertRaises(IntegrityError),
            transaction.atomic(),
        ):
            AvailabilityBlock.objects.create(
                listing=self.listing,
                start_date=date(2026, 10, 4),
                end_date=date(2026, 10, 8),
            )

    def test_availability_listing_deletion_is_cascaded(self):
        block = AvailabilityBlock.objects.create(
            listing=self.listing,
            start_date=date(2026, 11, 1),
            end_date=date(2026, 11, 3),
        )
        block_id = block.pk
        self.listing.delete()
        self.assertFalse(
            AvailabilityBlock.objects.filter(pk=block_id).exists()
        )

    def test_listing_rules_creation_defaults_and_text_normalization(self):
        rules = ListingRules.objects.create(
            listing=self.listing,
            additional_rules="  No shoes inside.  ",
        )
        rules.clean()
        self.assertEqual(rules.min_nights, 1)
        self.assertFalse(rules.pets_allowed)
        self.assertFalse(rules.smoking_allowed)
        self.assertFalse(rules.events_allowed)
        self.assertTrue(rules.children_allowed)
        self.assertTrue(rules.infants_allowed)
        self.assertEqual(rules.additional_rules, "No shoes inside.")
        self.assertIsNone(rules.check_in_time)
        self.assertIsNone(rules.check_out_time)

    def test_listing_rules_clean_requires_paired_times(self):
        rules = ListingRules(
            listing=self.listing,
            check_in_time=time(15, 0),
        )
        with self.assertRaises(ValidationError):
            rules.clean()

    @skipUnless(
        connection.vendor == "postgresql",
        "PostgreSQL constraints require PostgreSQL.",
    )
    def test_listing_rules_database_constraints(self):
        with (
            self.assertRaises(IntegrityError),
            transaction.atomic(),
        ):
            ListingRules.objects.create(
                listing=self.listing,
                min_nights=0,
            )

        ListingRules.objects.filter(listing=self.listing).delete()
        with (
            self.assertRaises(IntegrityError),
            transaction.atomic(),
        ):
            ListingRules.objects.create(
                listing=Listing.objects.create(host=self.host),
                min_nights=3,
                max_nights=2,
            )

        with (
            self.assertRaises(IntegrityError),
            transaction.atomic(),
        ):
            ListingRules.objects.create(
                listing=Listing.objects.create(host=self.host),
                check_in_time=time(15, 0),
            )

    def test_listing_rules_listing_deletion_is_cascaded(self):
        rules = ListingRules.objects.create(listing=self.listing)
        rules_id = rules.pk
        self.listing.delete()
        self.assertFalse(ListingRules.objects.filter(pk=rules_id).exists())

    @skipUnless(
        connection.vendor == "postgresql",
        "PostgreSQL constraints require PostgreSQL.",
    )
    def test_related_model_update_and_bulk_create_bypass_attempts(self):
        listing_two = Listing.objects.create(host=self.host)
        ListingAddress.objects.create(listing=listing_two)

        with (
            self.assertRaises(IntegrityError),
            transaction.atomic(),
        ):
            ListingAddress.objects.filter(listing=listing_two).update(country="fr")

        with (
            self.assertRaises(IntegrityError),
            transaction.atomic(),
        ):
            ListingRules.objects.bulk_create(
                [
                    ListingRules(
                        listing=self.listing,
                        min_nights=0,
                    )
                ]
            )
