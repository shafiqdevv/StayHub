from collections.abc import Mapping
from decimal import Decimal

from rest_framework import serializers

from apps.listings.models import (
    AccommodationType,
    BookingMode,
    CancellationPolicy,
    Listing,
    ListingAddress,
    ListingPhoto,
    ListingRules,
)


class StrictInputSerializer(serializers.Serializer):
    def to_internal_value(self, data):
        if isinstance(data, Mapping):
            writable_fields = {
                name
                for name, field in self.fields.items()
                if not field.read_only
            }
            unknown_fields = set(data) - writable_fields
            if unknown_fields:
                raise serializers.ValidationError(
                    {
                        str(name): ["Unknown or protected field."]
                        for name in sorted(unknown_fields, key=str)
                    }
                )
        return super().to_internal_value(data)


class ListingWriteSerializer(StrictInputSerializer):
    title = serializers.CharField(
        max_length=255,
        required=False,
        allow_null=True,
        allow_blank=True,
    )
    description = serializers.CharField(
        required=False,
        allow_null=True,
        allow_blank=True,
    )
    accommodation_type = serializers.ChoiceField(
        choices=AccommodationType.choices,
        required=False,
        allow_null=True,
        allow_blank=True,
    )
    booking_mode = serializers.ChoiceField(
        choices=BookingMode.choices,
        required=False,
        allow_null=True,
        allow_blank=True,
    )
    max_guests = serializers.IntegerField(
        required=False,
        allow_null=True,
        min_value=1,
        max_value=32767,
    )
    bedrooms = serializers.IntegerField(
        required=False,
        allow_null=True,
        min_value=0,
        max_value=32767,
    )
    beds = serializers.IntegerField(
        required=False,
        allow_null=True,
        min_value=0,
        max_value=32767,
    )
    bathrooms = serializers.DecimalField(
        max_digits=4,
        decimal_places=1,
        min_value=Decimal(0),
        required=False,
        allow_null=True,
    )
    nightly_price = serializers.DecimalField(
        max_digits=20,
        decimal_places=6,
        min_value=Decimal(0),
        required=False,
        allow_null=True,
    )
    currency = serializers.CharField(
        max_length=3,
        required=False,
        allow_null=True,
        allow_blank=True,
    )
    cancellation_policy = serializers.ChoiceField(
        choices=CancellationPolicy.choices,
        required=False,
        allow_null=True,
        allow_blank=True,
    )


class AddressWriteSerializer(StrictInputSerializer):
    country = serializers.CharField(
        max_length=2,
        required=False,
        allow_null=True,
        allow_blank=True,
    )
    city = serializers.CharField(
        max_length=120,
        required=False,
        allow_null=True,
        allow_blank=True,
    )
    postal_code = serializers.CharField(
        max_length=20,
        required=False,
        allow_null=True,
        allow_blank=True,
    )
    street_address = serializers.CharField(
        max_length=255,
        required=False,
        allow_null=True,
        allow_blank=True,
    )
    latitude = serializers.DecimalField(
        max_digits=9,
        decimal_places=6,
        required=False,
        allow_null=True,
    )
    longitude = serializers.DecimalField(
        max_digits=9,
        decimal_places=6,
        required=False,
        allow_null=True,
    )


class RulesWriteSerializer(StrictInputSerializer):
    check_in_time = serializers.TimeField(required=False, allow_null=True)
    check_out_time = serializers.TimeField(required=False, allow_null=True)
    min_nights = serializers.IntegerField(required=False, min_value=1, max_value=32767)
    max_nights = serializers.IntegerField(
        required=False,
        allow_null=True,
        min_value=1,
        max_value=32767,
    )
    pets_allowed = serializers.BooleanField(required=False)
    smoking_allowed = serializers.BooleanField(required=False)
    events_allowed = serializers.BooleanField(required=False)
    children_allowed = serializers.BooleanField(required=False)
    infants_allowed = serializers.BooleanField(required=False)
    additional_rules = serializers.CharField(
        required=False,
        allow_null=True,
        allow_blank=True,
    )


class PhotoWriteSerializer(StrictInputSerializer):
    storage_key = serializers.CharField(max_length=512)
    caption = serializers.CharField(
        max_length=255,
        required=False,
        allow_null=True,
        allow_blank=True,
    )
    display_order = serializers.IntegerField(
        required=False,
        min_value=0,
        max_value=2147483647,
    )
    is_cover = serializers.BooleanField(required=False)
    mime_type = serializers.CharField(
        max_length=127,
        required=False,
        allow_null=True,
        allow_blank=True,
    )
    byte_size = serializers.IntegerField(
        required=False,
        allow_null=True,
        min_value=0,
        max_value=2147483647,
    )
    width = serializers.IntegerField(
        required=False,
        allow_null=True,
        min_value=1,
        max_value=2147483647,
    )
    height = serializers.IntegerField(
        required=False,
        allow_null=True,
        min_value=1,
        max_value=2147483647,
    )


class ReasonSerializer(StrictInputSerializer):
    reason = serializers.CharField(max_length=2000)


class OptionalReasonSerializer(StrictInputSerializer):
    reason = serializers.CharField(
        max_length=2000,
        required=False,
        allow_blank=True,
        allow_null=True,
    )


class ListingAddressReadSerializer(serializers.ModelSerializer):
    class Meta:
        model = ListingAddress
        fields = (
            "country",
            "city",
            "postal_code",
            "street_address",
            "latitude",
            "longitude",
        )


class ListingRulesReadSerializer(serializers.ModelSerializer):
    class Meta:
        model = ListingRules
        fields = (
            "check_in_time",
            "check_out_time",
            "min_nights",
            "max_nights",
            "pets_allowed",
            "smoking_allowed",
            "events_allowed",
            "children_allowed",
            "infants_allowed",
            "additional_rules",
        )


class ListingPhotoReadSerializer(serializers.ModelSerializer):
    class Meta:
        model = ListingPhoto
        fields = (
            "id",
            "caption",
            "display_order",
            "is_cover",
            "mime_type",
            "byte_size",
            "width",
            "height",
        )


class ListingReadSerializer(serializers.ModelSerializer):
    address = serializers.SerializerMethodField()
    rules = serializers.SerializerMethodField()
    photos = ListingPhotoReadSerializer(many=True, read_only=True)

    class Meta:
        model = Listing
        fields = (
            "id",
            "title",
            "description",
            "accommodation_type",
            "status",
            "booking_mode",
            "max_guests",
            "bedrooms",
            "beds",
            "bathrooms",
            "nightly_price",
            "currency",
            "cancellation_policy",
            "address",
            "rules",
            "photos",
            "created_at",
            "updated_at",
            "archived_at",
        )
        read_only_fields = fields

    def get_address(self, listing):
        try:
            address = listing.address
        except ListingAddress.DoesNotExist:
            return None
        return ListingAddressReadSerializer(address).data

    def get_rules(self, listing):
        try:
            rules = listing.rules
        except ListingRules.DoesNotExist:
            return None
        return ListingRulesReadSerializer(rules).data
