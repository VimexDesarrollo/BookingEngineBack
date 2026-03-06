import pytest
from rest_framework.exceptions import ValidationError

from api.models import Residence
from api.services import generate_unique_slug, normalize_map_location_url
from api.views import _int_param

# Campos mínimos para crear Residence en tests de colisión de slug
_BASE = {
    "name":             "Villa Tulum",
    "destination":      "Tulum",
    "latitude":         20.21,
    "longitude":        -87.46,
    "category":         "villa",
    "beds":             2,
    "guests":           4,
    "nightly_rate_usd": 200,
    "image_url":        "https://example.com/img.jpg",
}


# ---------------------------------------------------------------------------
# generate_unique_slug
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestGenerateUniqueSlug:

    def test_basic_slug_from_name(self):
        assert generate_unique_slug("Villa Tulum") == "villa-tulum"

    def test_special_chars_stripped(self):
        assert generate_unique_slug("Cabaña del Mar!") == "cabana-del-mar"

    def test_no_collision_returns_base(self):
        # No hay residencia con ese slug → devuelve el base sin sufijo
        result = generate_unique_slug("Casa Nueva")
        assert result == "casa-nueva"

    def test_collision_appends_1(self):
        Residence.objects.create(slug="villa-tulum", **_BASE)
        assert generate_unique_slug("Villa Tulum") == "villa-tulum-1"

    def test_multiple_collisions_increment(self):
        Residence.objects.create(slug="villa-tulum",   **_BASE)
        Residence.objects.create(slug="villa-tulum-1", **{**_BASE, "name": "Villa Tulum 1"})
        assert generate_unique_slug("Villa Tulum") == "villa-tulum-2"


# ---------------------------------------------------------------------------
# _int_param  (validador de query params numéricos en views.py)
# ---------------------------------------------------------------------------
class TestIntParam:

    def test_valid_integer_string(self):
        assert _int_param("4", "beds") == 4

    def test_with_plus_suffix(self):
        # El frontend envía "2+" para "2 o más"
        assert _int_param("2+", "guests") == 2

    def test_large_number(self):
        assert _int_param("1000", "priceMax") == 1000

    def test_invalid_string_raises_400(self):
        with pytest.raises(ValidationError) as exc_info:
            _int_param("abc", "beds")
        assert "beds" in exc_info.value.detail

    def test_empty_string_raises_400(self):
        with pytest.raises(ValidationError) as exc_info:
            _int_param("", "priceMin")
        assert "priceMin" in exc_info.value.detail

    def test_float_string_raises_400(self):
        # Solo enteros son válidos
        with pytest.raises(ValidationError):
            _int_param("3.5", "beds")


# ---------------------------------------------------------------------------
# normalize_map_location_url
# ---------------------------------------------------------------------------
class TestNormalizeMapLocationUrl:

    def test_returns_canonical_google_maps_url(self):
        url = normalize_map_location_url(20.6313, -87.0661)
        assert url == "https://www.google.com/maps/search/?api=1&query=20.6313,-87.0661"

    def test_works_with_positive_longitude(self):
        url = normalize_map_location_url(48.8566, 2.3522)
        assert url == "https://www.google.com/maps/search/?api=1&query=48.8566,2.3522"

    def test_preserves_full_coordinate_precision(self):
        url = normalize_map_location_url(20.6313093, -87.0661577)
        assert url == "https://www.google.com/maps/search/?api=1&query=20.6313093,-87.0661577"

    def test_works_with_negative_latitude(self):
        url = normalize_map_location_url(-33.8688, 151.2093)
        assert url == "https://www.google.com/maps/search/?api=1&query=-33.8688,151.2093"

    def test_returns_string(self):
        url = normalize_map_location_url(20.21, -87.46)
        assert isinstance(url, str)

    def test_always_uses_api1_format(self):
        url = normalize_map_location_url(20.21, -87.46)
        assert url.startswith("https://www.google.com/maps/search/?api=1&query=")
