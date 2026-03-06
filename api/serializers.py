from rest_framework import serializers
from rest_framework.exceptions import APIException

from .models import Booking, Residence
from .services import normalize_map_location_url, resolve_map_coordinates

# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

AMENITY_LABELS = {
    'air-conditioning':      'Air conditioning',
    'hot-tub':               'Hot tub',
    'kitchen':               'Fully equipped kitchen',
    'laundry':               'Washer and dryer',
    'non-smoking':           'Non-smoking space',
    'outdoor-grill':         'Outdoor grill',
    'parking':               'Private parking',
    'patio':                 'Private patio',
    'pets-allowed':          'Pets allowed',
    'pool':                  'Private pool',
    'satellite-or-cable-tv': 'Satellite or cable TV',
    'wheelchair-accessible': 'Wheelchair accessible',
    'wireless-internet':     'High-speed Wi-Fi',
    'ocean-view':            'Ocean view',
    'free-internet':         'Complimentary internet',
    'pet-friendly':          'Pet friendly',
}


def format_amenity(slug: str) -> str:
    if slug in AMENITY_LABELS:
        return AMENITY_LABELS[slug]
    return ' '.join(word.capitalize() for word in slug.split('-'))


def build_location(obj) -> str:
    if obj.zone:
        return f"{obj.destination}, {obj.zone}"
    return obj.destination


# ---------------------------------------------------------------------------
# PUBLIC LIST — GET /api/residences/
# Solo residencias activas. Solo lectura. Sin autenticación.
# ---------------------------------------------------------------------------
class ResidencePublicSerializer(serializers.ModelSerializer):
    nightlyRateUsd            = serializers.IntegerField(source="nightly_rate_usd", read_only=True)
    promotionalNightlyRateUsd = serializers.IntegerField(source="promotional_nightly_rate_usd", read_only=True, allow_null=True)
    rating                    = serializers.FloatField(source="average_rating", read_only=True)
    reviewCount    = serializers.IntegerField(source="review_count", read_only=True)
    imageUrl       = serializers.URLField(source="image_url", read_only=True)
    imageGallery   = serializers.ListField(source="image_gallery", read_only=True)
    mapLocationUrl = serializers.URLField(source="map_location_url", read_only=True)
    minNights      = serializers.IntegerField(source="min_nights", read_only=True)
    checkInTime    = serializers.TimeField(source="check_in_time", read_only=True)
    checkOutTime   = serializers.TimeField(source="check_out_time", read_only=True)
    ownerName      = serializers.CharField(source="owner_display_name", read_only=True)
    location       = serializers.SerializerMethodField()

    class Meta:
        model  = Residence
        fields = [
            # Identity
            "id", "name", "slug", "nom",
            # Location
            "location", "destination", "zone",
            "latitude", "longitude", "mapLocationUrl",
            # Property
            "category", "bedrooms", "beds", "bathrooms", "guests",
            "amenities",
            # Pricing & rules
            "nightlyRateUsd", "promotionalNightlyRateUsd", "minNights", "checkInTime", "checkOutTime",
            # Rating
            "rating", "reviewCount",
            # Media
            "imageUrl", "imageGallery",
            # Branding
            "ownerName",
        ]

    def get_location(self, obj) -> str:
        return build_location(obj)


# ---------------------------------------------------------------------------
# PUBLIC DETAIL — GET /api/residences/<slug>/
# Detalle completo de una residencia activa. Sin autenticación.
# ---------------------------------------------------------------------------
class ResidencePublicDetailSerializer(serializers.ModelSerializer):
    rating            = serializers.SerializerMethodField()
    location          = serializers.SerializerMethodField()
    description_title = serializers.SerializerMethodField()
    amenities_title   = serializers.SerializerMethodField()
    full_amenities    = serializers.SerializerMethodField()
    location_section  = serializers.SerializerMethodField()
    reviews_section   = serializers.SerializerMethodField()
    room_details_section = serializers.SerializerMethodField()
    map_section       = serializers.SerializerMethodField()

    class Meta:
        model  = Residence
        fields = [
            # Identity
            "id", "name", "slug", "nom",
            # Location
            "location", "destination",
            "latitude", "longitude", "map_location_url",
            # Property
            "category", "beds", "guests", "amenities",
            # Pricing
            "nightly_rate_usd", "promotional_nightly_rate_usd", "min_nights",
            # Rating
            "rating",
            # Media
            "image_url", "image_gallery",
            # Editorial — base
            "description_title", "short_description",
            "amenities_title", "full_amenities",
            # Editorial — sections
            "location_section", "reviews_section",
            "room_details_section", "map_section",
        ]

    def get_rating(self, obj) -> float:
        return float(obj.average_rating) if obj.average_rating is not None else 0.0

    def get_location(self, obj) -> str:
        return build_location(obj)

    def get_description_title(self, _obj) -> str:
        return "About this residence"

    def get_amenities_title(self, _obj) -> str:
        return "Full amenities"

    def get_full_amenities(self, obj) -> list:
        seen = set()
        result = []
        for slug in (obj.amenities or []):
            label = format_amenity(slug)
            if label not in seen:
                seen.add(label)
                result.append(label)
        return result

    def get_location_section(self, obj) -> dict:
        description = (obj.description or "").strip()
        if not description:
            description = f"Located in {build_location(obj)}."
        return {
            "title": "Location",
            "description": description,
        }

    def get_reviews_section(self, obj) -> dict:
        return {
            "title": "Guest reviews",
            "cta": {"label": "View all reviews", "href": "#reviews"},
            "items": [],
        }

    def get_room_details_section(self, obj) -> dict:
        slug = obj.slug
        items = [
            {"id": f"{slug}-room-guests",    "label": "Guests",    "value": str(obj.guests)},
            {"id": f"{slug}-room-bedrooms",  "label": "Bedrooms",  "value": str(obj.bedrooms)},
            {"id": f"{slug}-room-beds",      "label": "Beds",      "value": str(obj.beds)},
            {"id": f"{slug}-room-bathrooms", "label": "Bathrooms", "value": str(obj.bathrooms)},
        ]
        return {
            "title": "Room details",
            "items": items,
        }

    def get_map_section(self, obj) -> dict:
        map_url = (obj.map_location_url or "").strip() or normalize_map_location_url(obj.latitude, obj.longitude)
        return {
            "title": "Map",
            "badge_label": "Single location",
            "cta": {"label": "Center map", "href": map_url},
        }


# ---------------------------------------------------------------------------
# INTERNAL — Personal Vimex
# Acceso completo al modelo. snake_case estándar DRF. Requiere autenticación.
# Endpoints: /api/internal/residences/ y /api/internal/residences/{id}/
# ---------------------------------------------------------------------------
class ResidenceInternalSerializer(serializers.ModelSerializer):
    owner_name = serializers.CharField(
        source="owner_display_name", required=False
    )

    class Meta:
        model            = Residence
        fields           = "__all__"
        read_only_fields = ["id", "created_at", "updated_at"]
        extra_kwargs     = {
            # slug es auto-generado en perform_create si no se provee
            "slug": {"required": False},
        }

    def validate(self, attrs):
        map_url = attrs.get("map_location_url")
        lat     = attrs.get("latitude")
        lon     = attrs.get("longitude")

        coords_missing = lat is None or lon is None

        if map_url and coords_missing:
            # Resolve short/full Google Maps URL → extract real coordinates
            try:
                lat, lon = resolve_map_coordinates(map_url)
                attrs["latitude"]  = lat
                attrs["longitude"] = lon
            except ValueError as exc:
                raise serializers.ValidationError({"map_location_url": str(exc)}) from exc

        # Normalize the stored URL whenever coordinates are available
        lat = attrs.get("latitude")
        lon = attrs.get("longitude")
        if lat is not None and lon is not None:
            attrs["map_location_url"] = normalize_map_location_url(lat, lon)

        return attrs


class DatesUnavailableConflict(APIException):
    status_code = 409
    default_detail = {
        "code": "DATES_UNAVAILABLE",
        "detail": "Selected dates are unavailable for this residence.",
    }
    default_code = "DATES_UNAVAILABLE"


class BookingCreateSerializer(serializers.ModelSerializer):
    residence_id = serializers.PrimaryKeyRelatedField(
        source="residence",
        queryset=Residence.objects.filter(status=Residence.Status.ACTIVE),
        write_only=True,
    )
    # Fechas bloqueadas enviadas por el frontend — no se persisten
    blocked_dates = serializers.ListField(
        child=serializers.DateField(),
        write_only=True,
        required=False,
        default=list,
    )
    code = serializers.CharField(read_only=True, default="BOOKING_CREATED")

    class Meta:
        model = Booking
        fields = [
            "id",
            "residence_id",
            "check_in",
            "check_out",
            "guests",
            "guest_name",
            "guest_email",
            "guest_phone",
            "total_price_usd",
            "status",
            "code",
            "blocked_dates",
        ]
        read_only_fields = ["id", "status", "code"]
        extra_kwargs = {
            "guest_name":      {"required": True},
            "guest_email":     {"required": True},
            "guest_phone":     {"required": False, "default": ""},
            "total_price_usd": {"required": True},
        }

    def validate(self, attrs):
        residence = attrs["residence"]
        check_in = attrs["check_in"]
        check_out = attrs["check_out"]

        if check_in >= check_out:
            raise serializers.ValidationError({
                "check_out": "check_out must be after check_in.",
            })

        nights = (check_out - check_in).days

        if nights < residence.min_nights:
            raise serializers.ValidationError({
                "check_out": f"La estancia mínima es de {residence.min_nights} noche(s).",
            })

        if nights > 90:
            raise serializers.ValidationError({
                "check_out": "La estancia máxima es de 90 noches.",
            })

        if attrs["guests"] > residence.guests:
            raise serializers.ValidationError({
                "guests": "Guest count exceeds residence capacity.",
            })

        blocked_dates = attrs.pop("blocked_dates", [])
        if any(check_in <= d < check_out for d in blocked_dates):
            raise DatesUnavailableConflict()

        overlap_conflict_exists = Booking.objects.filter(
            residence=residence,
            status__in=[Booking.Status.PENDING, Booking.Status.CONFIRMED],
            check_in__lt=check_out,
            check_out__gt=check_in,
        ).exists()
        if overlap_conflict_exists:
            raise DatesUnavailableConflict()

        return attrs
