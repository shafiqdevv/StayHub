
import uuid
from decimal import Decimal
from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models.functions import Cast, Length, Lower, Mod
from django.db.models.lookups import Exact
from django.utils.text import slugify


class AccommodationType(models.TextChoices):
    APARTMENT = "apartment", "Apartment"
    HOUSE = "house", "House"
    VILLA = "villa", "Villa"
    PRIVATE_ROOM = "private_room", "Private Room"
    SHARED_ROOM = "shared_room", "Shared Room"
    CABIN = "cabin", "Cabin"
    GUESTHOUSE = "guesthouse", "Guesthouse"
    UNIQUE_STAYS = "unique_stays", "Unique Stays"


class ListingStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    PENDING_REVIEW = "pending_review", "Pending Review"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"
    SUSPENDED = "suspended", "Suspended"


class BookingMode(models.TextChoices):
    INSTANT = "instant", "Instant"
    REQUEST = "request", "Request"


class CancellationPolicy(models.TextChoices):
    FLEXIBLE = "flexible", "Flexible"
    MODERATE = "moderate", "Moderate"
    STRICT = "strict", "Strict"


_BATHROOMS_TEXT = Cast(
    "bathrooms",
    output_field=models.TextField(),
)
_NIGHTLY_PRICE_TEXT = Cast(
    "nightly_price",
    output_field=models.TextField(),
)
_LATITUDE_TEXT = Cast("latitude", output_field=models.TextField())
_LONGITUDE_TEXT = Cast("longitude", output_field=models.TextField())


class Listing(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    host = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="listings",
        db_index=False,
    )
    title = models.CharField(max_length=255, null=True, blank=True)
    description = models.TextField(null=True, blank=True)
    accommodation_type = models.CharField(
        max_length=32,
        choices=AccommodationType.choices,
        null=True,
        blank=True,
    )
    status = models.CharField(
        max_length=32,
        choices=ListingStatus.choices,
        default=ListingStatus.DRAFT,
    )
    booking_mode = models.CharField(
        max_length=16,
        choices=BookingMode.choices,
        null=True,
        blank=True,
    )
    max_guests = models.PositiveSmallIntegerField(null=True, blank=True)
    bedrooms = models.PositiveSmallIntegerField(null=True, blank=True)
    beds = models.PositiveSmallIntegerField(null=True, blank=True)
    bathrooms = models.DecimalField(
        max_digits=4,
        decimal_places=1,
        null=True,
        blank=True,
    )
    nightly_price = models.DecimalField(
        max_digits=20,
        decimal_places=6,
        null=True,
        blank=True,
    )
    currency = models.CharField(
        max_length=3,
        null=True,
        blank=True,
        default="EUR",
    )
    cancellation_policy = models.CharField(
        max_length=32,
        choices=CancellationPolicy.choices,
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    archived_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "listings"
        permissions = (
            ("moderate_listing", "Can approve or reject listings"),
            ("suspend_listing", "Can suspend or reinstate listings"),
        )
        indexes = (
            models.Index(
                fields=("host", "status"),
                name="listings_host_status_idx",
            ),
            models.Index(
                fields=("status", "created_at"),
                name="listings_status_created_idx",
            ),
        )

        constraints = (
            models.CheckConstraint(
                condition=(
                    models.Q(title__isnull=True)
                    | (
                        ~models.Q(title="")
                        & ~models.Q(title__regex=r"^\s*$")
                    )
                ),
                name="listings_title_nonempty",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(description__isnull=True)
                    | (
                        ~models.Q(description="")
                        & ~models.Q(description__regex=r"^\s*$")
                    )
                ),
                name="listings_description_nonempty",
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=ListingStatus.values),
                name="listings_status_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(accommodation_type__isnull=True)
                    | models.Q(accommodation_type__in=AccommodationType.values)
                ),
                name="listings_accommodation_type_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(booking_mode__isnull=True)
                    | models.Q(booking_mode__in=BookingMode.values)
                ),
                name="listings_booking_mode_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(cancellation_policy__isnull=True)
                    | models.Q(cancellation_policy__in=CancellationPolicy.values)
                ),
                name="listings_cancellation_policy_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(currency__isnull=True)
                    | (
                        models.Q(currency__regex=r"^[A-Z]{3}$")
                        & models.Q(
                            Exact(
                                Length("currency"),
                                models.Value(3),
                            )
                        )
                    )
                ),
                name="listings_currency_shape_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(max_guests__isnull=True)
                    | models.Q(max_guests__gte=1)
                ),
                name="listings_max_guests_positive",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(bedrooms__isnull=True)
                    | models.Q(bedrooms__gte=0)
                ),
                name="listings_bedrooms_nonnegative",
            ),
            models.CheckConstraint(
                condition=models.Q(beds__isnull=True)
                | models.Q(beds__gte=0),
                name="listings_beds_nonnegative",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(bathrooms__isnull=True)
                    | (
                        models.Q(bathrooms__gte=0)
                        & models.Q(
                            Exact(
                                Mod(
                                    models.F("bathrooms"),
                                    models.Value(
                                        Decimal("0.5"),
                                        output_field=models.DecimalField(
                                            max_digits=2,
                                            decimal_places=1,
                                        ),
                                    ),
                                ),
                                models.Value(
                                    Decimal(0),
                                    output_field=models.DecimalField(
                                        max_digits=1,
                                        decimal_places=1,
                                    ),
                                ),
                            )
                        )
                        & ~models.Q(
                            Exact(_BATHROOMS_TEXT, "NaN")
                        )
                        & ~models.Q(
                            Exact(_BATHROOMS_TEXT, "Infinity")
                        )
                        & ~models.Q(
                            Exact(_BATHROOMS_TEXT, "-Infinity")
                        )
                    )
                ),
                name="listings_bathrooms_nonnegative",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(nightly_price__isnull=True)
                    | (
                        models.Q(nightly_price__gte=0)
                        & ~models.Q(
                            Exact(_NIGHTLY_PRICE_TEXT, "NaN")
                        )
                        & ~models.Q(
                            Exact(_NIGHTLY_PRICE_TEXT, "Infinity")
                        )
                        & ~models.Q(
                            Exact(_NIGHTLY_PRICE_TEXT, "-Infinity")
                        )
                    )
                ),
                name="listings_nightly_price_nonnegative",
            ),
            models.UniqueConstraint(
                fields=("id", "host"),
                name="listings_id_host_uq",
            ),
        )

    def clean(self):
        super().clean()
        if self.title is not None:
            normalized_title = self.title.strip()
            self.title = normalized_title or None
        if self.description is not None:
            normalized_description = self.description.strip()
            self.description = normalized_description or None
        if self.bathrooms is not None:
            if not self.bathrooms.is_finite():
                raise ValidationError(
                    {"bathrooms": "Bathrooms must be a finite number."}
                )
            if self.bathrooms < 0:
                raise ValidationError(
                    {"bathrooms": "Bathrooms must be zero or greater."}
                )
            if self.bathrooms % Decimal("0.5") != 0:
                raise ValidationError(
                    {"bathrooms": "Bathrooms must use 0.5 increments."}
                )
        if (
            self.nightly_price is not None
            and not self.nightly_price.is_finite()
        ):
            raise ValidationError(
                {"nightly_price": "Nightly price must be a finite number."}
            )
        if self.nightly_price is not None and self.nightly_price < 0:
            raise ValidationError(
                {"nightly_price": "Nightly price must be zero or greater."}
            )


class ListingStatusHistoryQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise TypeError("Listing status history is append-only.")

    def bulk_update(self, objs, fields, batch_size=None):
        del objs, fields, batch_size
        raise TypeError("Listing status history is append-only.")

    def delete(self):
        raise TypeError("Listing status history cannot be deleted.")


class ListingStatusHistoryManager(
    models.Manager.from_queryset(ListingStatusHistoryQuerySet)
):
    pass


class ListingStatusHistory(models.Model):
    class Action(models.TextChoices):
        CREATED = "created", "Created"
        SUBMITTED = "submitted", "Submitted"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        SUSPENDED = "suspended", "Suspended"
        REINSTATED = "reinstated", "Reinstated"
        ARCHIVED = "archived", "Archived"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    listing = models.ForeignKey(
        Listing,
        on_delete=models.CASCADE,
        related_name="status_history",
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.DO_NOTHING,
        related_name="listing_status_actions",
        null=True,
        blank=True,
    )
    action = models.CharField(max_length=16, choices=Action.choices)
    previous_status = models.CharField(
        max_length=32,
        choices=ListingStatus.choices,
        null=True,
        blank=True,
    )
    new_status = models.CharField(max_length=32, choices=ListingStatus.choices)
    reason = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = ListingStatusHistoryManager()

    class Meta:
        db_table = "listing_status_history"
        indexes = (
            models.Index(
                fields=("listing", "created_at"),
                name="lsh_listing_created_idx",
            ),
            models.Index(
                fields=("action", "created_at"),
                name="lsh_action_created_idx",
            ),
        )
        constraints = (
            models.CheckConstraint(
                condition=models.Q(
                    action__in=(
                        "created",
                        "submitted",
                        "approved",
                        "rejected",
                        "suspended",
                        "reinstated",
                        "archived",
                    )
                ),
                name="listing_status_hist_action_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(previous_status__isnull=True)
                    | models.Q(previous_status__in=ListingStatus.values)
                ),
                name="listing_status_hist_previous_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(new_status__in=ListingStatus.values),
                name="listing_status_hist_new_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(reason__isnull=True)
                    | (
                        ~models.Q(reason="")
                        & ~models.Q(reason__regex=r"^\s*$")
                    )
                ),
                name="listing_status_hist_reason_nonempty",
            ),
            models.CheckConstraint(
                condition=(
                    ~models.Q(action__in=("rejected", "suspended"))
                    | (
                        models.Q(reason__isnull=False)
                        & ~models.Q(reason="")
                        & ~models.Q(reason__regex=r"^\s*$")
                    )
                ),
                name="lsh_reason_required",
            ),
            models.CheckConstraint(
                condition=(
                    (
                        models.Q(action="created")
                        & models.Q(previous_status__isnull=True)
                        & models.Q(new_status=ListingStatus.DRAFT)
                    )
                    | (
                        models.Q(action="submitted")
                        & models.Q(
                            previous_status__in=(
                                ListingStatus.DRAFT,
                                ListingStatus.REJECTED,
                            )
                        )
                        & models.Q(new_status=ListingStatus.PENDING_REVIEW)
                    )
                    | (
                        models.Q(action="approved")
                        & models.Q(previous_status=ListingStatus.PENDING_REVIEW)
                        & models.Q(new_status=ListingStatus.APPROVED)
                    )
                    | (
                        models.Q(action="rejected")
                        & models.Q(previous_status=ListingStatus.PENDING_REVIEW)
                        & models.Q(new_status=ListingStatus.REJECTED)
                    )
                    | (
                        models.Q(action="suspended")
                        & models.Q(previous_status=ListingStatus.APPROVED)
                        & models.Q(new_status=ListingStatus.SUSPENDED)
                    )
                    | (
                        models.Q(action="reinstated")
                        & models.Q(previous_status=ListingStatus.SUSPENDED)
                        & models.Q(new_status=ListingStatus.APPROVED)
                    )
                    | (
                        models.Q(action="archived")
                        & models.Q(
                            previous_status__in=(
                                ListingStatus.DRAFT,
                                ListingStatus.REJECTED,
                            )
                        )
                        & models.Q(previous_status=models.F("new_status"))
                    )
                ),
                name="lsh_transition_valid",
            ),
        )

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise TypeError("Listing status history is append-only.")
        return super().save(*args, **kwargs)

    def delete(self, using=None, keep_parents=False):
        del using, keep_parents
        raise TypeError("Listing status history cannot be deleted.")


def validate_object_storage_key(value):
    if not value or not value.strip():
        raise ValidationError("An object-storage key is required.")
    if value != value.strip():
        raise ValidationError("Object-storage keys cannot have surrounding whitespace.")
    if any(character.isspace() for character in value):
        raise ValidationError("Object-storage keys cannot contain whitespace.")
    if value.startswith(("/", "\\")):
        raise ValidationError("Object-storage keys must be relative.")
    if "\\" in value:
        raise ValidationError("Object-storage keys cannot contain backslashes.")
    try:
        parsed = urlsplit(value)
    except ValueError as error:
        raise ValidationError(
            "Store a valid relative object-storage key.",
        ) from error
    if parsed.scheme or parsed.netloc:
        raise ValidationError("Object-storage keys cannot be URLs.")
    parts = value.replace("\\", "/").split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValidationError(
            "Object-storage keys cannot contain empty, dot, or parent path segments."
        )


class ListingAddress(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    listing = models.OneToOneField(
        Listing,
        on_delete=models.CASCADE,
        related_name="address",
    )
    country = models.CharField(
        max_length=2,
        null=True,
        blank=True,
        default="FR",
    )
    city = models.CharField(max_length=120, null=True, blank=True)
    postal_code = models.CharField(max_length=20, null=True, blank=True)
    street_address = models.CharField(max_length=255, null=True, blank=True)
    latitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        null=True,
        blank=True,
    )
    longitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "listing_addresses"
        constraints = (
            models.CheckConstraint(
                condition=(
                    models.Q(country__isnull=True)
                    | (
                        models.Q(country__regex=r"^[A-Z]{2}$")
                        & models.Q(
                            Exact(
                                Length("country"),
                                models.Value(2),
                            )
                        )
                    )
                ),
                name="listing_addresses_country_shape_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(latitude__isnull=True)
                    | (
                        models.Q(latitude__gte=Decimal(-90))
                        & models.Q(latitude__lte=Decimal(90))
                        & ~models.Q(Exact(_LATITUDE_TEXT, "NaN"))
                        & ~models.Q(Exact(_LATITUDE_TEXT, "Infinity"))
                        & ~models.Q(Exact(_LATITUDE_TEXT, "-Infinity"))
                    )
                ),
                name="listing_addresses_latitude_bounds",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(longitude__isnull=True)
                    | (
                        models.Q(longitude__gte=Decimal(-180))
                        & models.Q(longitude__lte=Decimal(180))
                        & ~models.Q(Exact(_LONGITUDE_TEXT, "NaN"))
                        & ~models.Q(Exact(_LONGITUDE_TEXT, "Infinity"))
                        & ~models.Q(Exact(_LONGITUDE_TEXT, "-Infinity"))
                    )
                ),
                name="listing_addresses_longitude_bounds",
            ),
            models.CheckConstraint(
                condition=(
                    (
                        models.Q(latitude__isnull=True)
                        & models.Q(longitude__isnull=True)
                    )
                    | (
                        models.Q(latitude__isnull=False)
                        & models.Q(longitude__isnull=False)
                    )
                ),
                name="listing_addresses_coordinates_paired",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(city__isnull=True)
                    | (
                        ~models.Q(city="")
                        & ~models.Q(city__regex=r"^\s*$")
                    )
                ),
                name="listing_addresses_city_nonempty",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(postal_code__isnull=True)
                    | (
                        ~models.Q(postal_code="")
                        & ~models.Q(postal_code__regex=r"^\s*$")
                    )
                ),
                name="listing_addresses_postal_code_nonempty",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(street_address__isnull=True)
                    | (
                        ~models.Q(street_address="")
                        & ~models.Q(street_address__regex=r"^\s*$")
                    )
                ),
                name="listing_addresses_street_nonempty",
            ),
        )

    def clean(self):
        super().clean()
        for field_name in ("city", "postal_code", "street_address"):
            value = getattr(self, field_name)
            if value is not None:
                normalized = value.strip()
                setattr(self, field_name, normalized or None)
        if (self.latitude is None) != (self.longitude is None):
            raise ValidationError(
                "Latitude and longitude must be supplied together."
            )
        if self.latitude is not None:
            if not self.latitude.is_finite():
                raise ValidationError(
                    {"latitude": "Latitude must be a finite number."}
                )
            if self.latitude < Decimal(-90) or self.latitude > Decimal(90):
                raise ValidationError(
                    {"latitude": "Latitude must be between -90 and 90."}
                )
        if self.longitude is not None:
            if not self.longitude.is_finite():
                raise ValidationError(
                    {"longitude": "Longitude must be a finite number."}
                )
            if self.longitude < Decimal(-180) or self.longitude > Decimal(180):
                raise ValidationError(
                    {"longitude": "Longitude must be between -180 and 180."}
                )


class ListingPhoto(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    listing = models.ForeignKey(
        Listing,
        on_delete=models.CASCADE,
        related_name="photos",
    )
    storage_key = models.CharField(
        max_length=512,
        validators=[validate_object_storage_key],
    )
    caption = models.CharField(max_length=255, null=True, blank=True)
    display_order = models.PositiveIntegerField(default=0)
    is_cover = models.BooleanField(default=False)
    mime_type = models.CharField(max_length=127, null=True, blank=True)
    byte_size = models.PositiveIntegerField(null=True, blank=True)
    width = models.IntegerField(null=True, blank=True)
    height = models.IntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "listing_photos"
        constraints = (
            models.CheckConstraint(
                condition=(
                    ~models.Q(storage_key="")
                    & ~models.Q(storage_key__regex=r"^\s*$")
                    & ~models.Q(storage_key__regex=r"^[/\\\\]")
                    & ~models.Q(storage_key__regex=r".*\\\\.*")
                    & ~models.Q(storage_key__regex=r".*://.*")
                    & ~models.Q(
                        storage_key__regex=r"^[A-Za-z][A-Za-z0-9+.-]*:"
                    )
                    & ~models.Q(storage_key__regex=r"(^|/)\.{1,2}(/|$)")
                    & ~models.Q(storage_key__regex=r".*//.*")
                    & ~models.Q(storage_key__regex=r"/$")
                    & ~models.Q(storage_key__regex=r"[ \t\r\n]")
                ),
                name="listing_photos_storage_key_safe",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        Exact(
                            models.Func(
                                models.F("storage_key"),
                                template=(
                                    "POSITION(chr(92) IN %(expressions)s)"
                                ),
                                output_field=models.IntegerField(),
                            ),
                            models.Value(0),
                        )
                    )
                ),
                name="listing_photos_storage_key_no_backslash",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(width__isnull=True)
                    | models.Q(width__gte=1)
                ),
                name="listing_photos_width_positive",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(height__isnull=True)
                    | models.Q(height__gte=1)
                ),
                name="listing_photos_height_positive",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(caption__isnull=True)
                    | (
                        ~models.Q(caption="")
                        & ~models.Q(caption__regex=r"^\s*$")
                    )
                ),
                name="listing_photos_caption_nonempty",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(mime_type__isnull=True)
                    | (
                        ~models.Q(mime_type="")
                        & ~models.Q(mime_type__regex=r"^\s*$")
                    )
                ),
                name="listing_photos_mime_type_nonempty",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(byte_size__isnull=True)
                    | models.Q(byte_size__gte=0)
                ),
                name="listing_photos_byte_size_nonnegative",
            ),
            models.UniqueConstraint(
                fields=("listing",),
                condition=models.Q(is_cover=True),
                name="listing_photos_one_cover_per_listing",
            ),
        )

    def clean(self):
        super().clean()
        if self.caption is not None:
            normalized_caption = self.caption.strip()
            self.caption = normalized_caption or None
        if self.mime_type is not None:
            normalized_mime_type = self.mime_type.strip()
            self.mime_type = normalized_mime_type or None
        validate_object_storage_key(self.storage_key)


class Amenity(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=120, unique=True)
    category = models.CharField(max_length=64)
    icon = models.CharField(max_length=512, null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "amenities"
        constraints = (
            models.CheckConstraint(
                condition=(
                    ~models.Q(name="")
                    & ~models.Q(name__regex=r"^\s*$")
                ),
                name="amenities_name_nonempty",
            ),
            models.UniqueConstraint(
                Lower("name"),
                name="amenities_name_ci_unique",
            ),
            models.CheckConstraint(
                condition=(
                    ~models.Q(slug="")
                    & ~models.Q(slug__regex=r"^\s*$")
                    & ~models.Q(slug__regex=r"[^a-z0-9-]")
                    & ~models.Q(slug__regex=r"^-|-$")
                    & ~models.Q(slug__regex=r"--")
                ),
                name="amenities_slug_nonempty",
            ),
            models.CheckConstraint(
                condition=(
                    ~models.Q(category="")
                    & ~models.Q(category__regex=r"^\s*$")
                ),
                name="amenities_category_nonempty",
            ),
        )

    def clean(self):
        super().clean()
        if self.name is not None:
            normalized_name = " ".join(self.name.split())
            self.name = normalized_name or None
        if self.slug is not None:
            normalized_slug = slugify(self.slug)
            self.slug = normalized_slug or None
        if self.category is not None:
            normalized_category = " ".join(self.category.split())
            self.category = normalized_category or None


class ListingAmenity(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    listing = models.ForeignKey(
        Listing,
        on_delete=models.CASCADE,
        related_name="amenity_links",
        db_index=False,
    )
    amenity = models.ForeignKey(
        Amenity,
        on_delete=models.PROTECT,
        related_name="listing_links",
    )

    class Meta:
        db_table = "listing_amenities"
        constraints = (
            models.UniqueConstraint(
                fields=("listing", "amenity"),
                name="listing_amenities_listing_amenity_unique",
            ),
        )


class AvailabilityBlock(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    listing = models.ForeignKey(
        Listing,
        on_delete=models.CASCADE,
        related_name="availability_blocks",
    )
    start_date = models.DateField()
    end_date = models.DateField()
    reason = models.CharField(max_length=64, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "availability_blocks"
        constraints = (
            models.CheckConstraint(
                condition=models.Q(end_date__gt=models.F("start_date")),
                name="availability_blocks_valid_interval",
            ),
        )


class ListingRules(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    listing = models.OneToOneField(
        Listing,
        on_delete=models.CASCADE,
        related_name="rules",
    )
    check_in_time = models.TimeField(null=True, blank=True)
    check_out_time = models.TimeField(null=True, blank=True)
    min_nights = models.PositiveSmallIntegerField(default=1)
    max_nights = models.PositiveSmallIntegerField(null=True, blank=True)
    pets_allowed = models.BooleanField(default=False)
    smoking_allowed = models.BooleanField(default=False)
    events_allowed = models.BooleanField(default=False)
    children_allowed = models.BooleanField(default=True)
    infants_allowed = models.BooleanField(default=True)
    additional_rules = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "listing_rules"
        constraints = (
            models.CheckConstraint(
                condition=models.Q(min_nights__gte=1),
                name="listing_rules_min_nights_positive",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(max_nights__isnull=True)
                    | models.Q(max_nights__gte=models.F("min_nights"))
                ),
                name="listing_rules_max_nights_valid",
            ),
            models.CheckConstraint(
                condition=(
                    (
                        models.Q(check_in_time__isnull=True)
                        & models.Q(check_out_time__isnull=True)
                    )
                    | (
                        models.Q(check_in_time__isnull=False)
                        & models.Q(check_out_time__isnull=False)
                    )
                ),
                name="listing_rules_check_times_paired",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(additional_rules__isnull=True)
                    | (
                        ~models.Q(additional_rules="")
                        & ~models.Q(additional_rules__regex=r"^\s*$")
                    )
                ),
                name="listing_rules_additional_rules_nonempty",
            ),
        )

    def clean(self):
        super().clean()
        if self.additional_rules is not None:
            normalized_rules = self.additional_rules.strip()
            self.additional_rules = normalized_rules or None
        if (self.check_in_time is None) != (self.check_out_time is None):
            raise ValidationError(
                "Check-in and check-out times must be supplied together."
            )
