import pytest

from api.models import Residence

LIST_URL            = "/api/residences/"
INTERNAL_LIST_URL   = "/api/internal/residences/"


def detail_url(slug: str) -> str:
    return f"/api/residences/{slug}/"



def internal_detail_url(pk) -> str:
    return f"/api/internal/residences/{pk}/"


# Datos mínimos para crear residencias adicionales en tests
def _make_residence(**overrides):
    defaults = {
        "name":             "Extra Villa",
        "slug":             "extra-villa",
        "destination":      "Tulum",
        "latitude":         20.21,
        "longitude":        -87.46,
        "category":         "villa",
        "beds":             2,
        "guests":           4,
        "nightly_rate_usd": 200,
        "image_url":        "https://example.com/img.jpg",
        "status":           Residence.Status.ACTIVE,
    }
    defaults.update(overrides)
    return Residence.objects.create(**defaults)



# ---------------------------------------------------------------------------
# PUBLIC LIST — GET /api/residences/
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestPublicList:

    def test_returns_200(self, api_client):
        response = api_client.get(LIST_URL)
        assert response.status_code == 200

    def test_only_active_residences_visible(self, api_client, active_residence):
        # active_residence viene del conftest (status=active)
        _make_residence(slug="draft-villa", status=Residence.Status.DRAFT)
        response = api_client.get(LIST_URL)
        assert response.data["count"] == 1

    def test_filter_by_destination(self, api_client, active_residence):
        _make_residence(slug="cancun-villa", destination="Cancun")
        response = api_client.get(LIST_URL, {"destination": "Tulum"})
        assert response.data["count"] == 1
        assert response.data["results"][0]["destination"] == "Tulum"

    def test_filter_by_min_beds(self, api_client, active_residence):
        # active_residence tiene beds=4, extra tiene beds=2
        _make_residence(slug="small-villa", beds=2)
        response = api_client.get(LIST_URL, {"beds": "3"})
        assert response.data["count"] == 1  # solo la de 4 camas

    def test_filter_beds_with_plus_suffix(self, api_client, active_residence):
        response = api_client.get(LIST_URL, {"beds": "4+"})
        assert response.data["count"] == 1

    def test_filter_by_price_range(self, api_client, active_residence):
        # active_residence tiene nightly_rate_usd=300
        response = api_client.get(LIST_URL, {"priceMin": "200", "priceMax": "400"})
        assert response.data["count"] == 1

    def test_filter_price_excludes_out_of_range(self, api_client, active_residence):
        response = api_client.get(LIST_URL, {"priceMax": "100"})
        assert response.data["count"] == 0

    def test_filter_invalid_beds_returns_400(self, api_client):
        response = api_client.get(LIST_URL, {"beds": "abc"})
        assert response.status_code == 400
        assert "beds" in response.data

    def test_filter_invalid_price_returns_400(self, api_client):
        response = api_client.get(LIST_URL, {"priceMin": "mucho"})
        assert response.status_code == 400

    def test_list_supports_dynamic_pricing_with_checkin_checkout(self, api_client, active_residence):
        # 2026-03-13 y 2026-03-14 son viernes/sábado (x1.20 sobre base 300)
        response = api_client.get(
            LIST_URL,
            {"checkin": "2026-03-13", "checkout": "2026-03-15"},
        )
        assert response.status_code == 200
        assert response.data["results"][0]["nightlyRateUsd"] == 360

    def test_list_dynamic_pricing_preserves_promotional_discount_ratio(self, api_client, active_residence):
        _make_residence(
            slug="promo-villa",
            nightly_rate_usd=200,
            promotional_nightly_rate_usd=150,  # 25% de descuento
        )
        response = api_client.get(
            LIST_URL,
            {"checkin": "2026-03-13", "checkout": "2026-03-15"},
        )
        assert response.status_code == 200

        promo_item = next((item for item in response.data["results"] if item["slug"] == "promo-villa"), None)
        assert promo_item is not None
        assert promo_item["nightlyRateUsd"] == 240
        assert promo_item["promotionalNightlyRateUsd"] == 180

    def test_list_rejects_invalid_pricing_range(self, api_client):
        response = api_client.get(
            LIST_URL,
            {"checkin": "2026-03-15", "checkout": "2026-03-13"},
        )
        assert response.status_code == 400
        assert "detail" in response.data

    def test_list_respects_min_nights_when_range_is_selected(self, api_client, active_residence):
        _make_residence(slug="long-stay-villa", min_nights=5, nightly_rate_usd=260)

        response = api_client.get(
            LIST_URL,
            {"checkin": "2026-04-10", "checkout": "2026-04-12"},
        )
        assert response.status_code == 200
        slugs = [item["slug"] for item in response.data["results"]]
        assert "long-stay-villa" not in slugs

    def test_filter_by_amenity(self, api_client, db):
        _make_residence(slug="pool-villa",    amenities=["pool", "parking"])
        _make_residence(slug="no-pool-villa", amenities=["parking"])
        response = api_client.get(LIST_URL, {"amenity": "pool"})
        assert response.data["count"] == 1
        assert response.data["results"][0]["slug"] == "pool-villa"

    def test_filter_pets_true(self, api_client, db):
        _make_residence(slug="pets-villa",    amenities=["pets-allowed"])
        _make_residence(slug="no-pets-villa", amenities=["pool"])
        response = api_client.get(LIST_URL, {"pets": "true"})
        assert response.data["count"] == 1

    def test_sort_price_asc(self, api_client, db):
        _make_residence(slug="cheap",     nightly_rate_usd=100)
        _make_residence(slug="expensive", nightly_rate_usd=500)
        response = api_client.get(LIST_URL, {"sort": "price-asc"})
        prices = [r["nightlyRateUsd"] for r in response.data["results"]]
        assert prices == sorted(prices)

    def test_pagination_page_size_is_6(self, api_client, db):
        for i in range(8):
            _make_residence(slug=f"villa-{i}", name=f"Villa {i}")
        response = api_client.get(LIST_URL)
        assert len(response.data["results"]) == 6
        assert response.data["next"] is not None


# ---------------------------------------------------------------------------
# PUBLIC DETAIL — GET /api/residences/<slug>/
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestPublicDetail:

    def test_returns_active_residence_by_slug(self, api_client, active_residence):
        response = api_client.get(detail_url(active_residence.slug))
        assert response.status_code == 200
        assert response.data["slug"] == active_residence.slug

    def test_draft_returns_404(self, api_client, db):
        _make_residence(slug="draft-villa", status=Residence.Status.DRAFT)
        response = api_client.get(detail_url("draft-villa"))
        assert response.status_code == 404

    def test_nonexistent_slug_returns_404(self, api_client):
        response = api_client.get(detail_url("no-existe"))
        assert response.status_code == 404

    def test_detail_includes_room_details_section(self, api_client, active_residence):
        response = api_client.get(detail_url(active_residence.slug))
        assert "room_details_section" in response.data
        assert "items" in response.data["room_details_section"]



# ---------------------------------------------------------------------------
# INTERNAL CRUD — /api/internal/residences/
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestInternalCRUD:

    # --- Autenticación ---
    def test_list_unauthenticated_returns_403(self, api_client):
        response = api_client.get(INTERNAL_LIST_URL)
        assert response.status_code == 403

    def test_create_unauthenticated_returns_403(self, api_client):
        response = api_client.post(INTERNAL_LIST_URL, {})
        assert response.status_code == 403

    # --- GET list ---
    def test_internal_list_returns_all_statuses(self, admin_client, db):
        _make_residence(slug="active-one", status=Residence.Status.ACTIVE)
        _make_residence(slug="draft-one",  status=Residence.Status.DRAFT)
        response = admin_client.get(INTERNAL_LIST_URL)
        assert response.status_code == 200
        # El endpoint interno no tiene paginación → devuelve lista directa
        assert len(response.data) == 2

    # --- POST create ---
    def test_create_residence(self, admin_client):
        payload = {
            "name":             "Nueva Villa",
            "destination":      "Tulum",
            "latitude":         20.21,
            "longitude":        -87.46,
            "category":         "villa",
            "beds":             3,
            "guests":           6,
            "nightly_rate_usd": 350,
            "image_url":        "https://example.com/img.jpg",
        }
        response = admin_client.post(INTERNAL_LIST_URL, payload, format="json")
        assert response.status_code == 201
        assert Residence.objects.filter(name="Nueva Villa").exists()

    def test_create_autogenerates_slug(self, admin_client):
        payload = {
            "name":             "Villa Especial",
            "destination":      "Cancun",
            "latitude":         21.16,
            "longitude":        -86.85,
            "category":         "villa",
            "beds":             2,
            "guests":           4,
            "nightly_rate_usd": 250,
            "image_url":        "https://example.com/img.jpg",
        }
        response = admin_client.post(INTERNAL_LIST_URL, payload, format="json")
        assert response.status_code == 201
        assert response.data["slug"] == "villa-especial"

    def test_create_with_explicit_slug(self, admin_client):
        payload = {
            "name":             "Villa Custom",
            "slug":             "mi-slug-custom",
            "destination":      "Tulum",
            "latitude":         20.21,
            "longitude":        -87.46,
            "category":         "villa",
            "beds":             2,
            "guests":           4,
            "nightly_rate_usd": 200,
            "image_url":        "https://example.com/img.jpg",
        }
        response = admin_client.post(INTERNAL_LIST_URL, payload, format="json")
        assert response.status_code == 201
        assert response.data["slug"] == "mi-slug-custom"

    # --- PATCH update parcial ---
    def test_patch_updates_price(self, admin_client, active_residence):
        response = admin_client.patch(
            internal_detail_url(active_residence.pk),
            {"nightly_rate_usd": 999},
            format="json",
        )
        assert response.status_code == 200
        active_residence.refresh_from_db()
        assert active_residence.nightly_rate_usd == 999

    def test_patch_updates_status_to_archived(self, admin_client, active_residence):
        response = admin_client.patch(
            internal_detail_url(active_residence.pk),
            {"status": "archived"},
            format="json",
        )
        assert response.status_code == 200
        active_residence.refresh_from_db()
        assert active_residence.status == Residence.Status.ARCHIVED

    # --- DELETE ---
    def test_delete_removes_residence(self, admin_client, active_residence):
        pk = active_residence.pk
        response = admin_client.delete(internal_detail_url(pk))
        assert response.status_code == 204
        assert not Residence.objects.filter(pk=pk).exists()

    def test_delete_unauthenticated_returns_403(self, api_client, active_residence):
        response = api_client.delete(internal_detail_url(active_residence.pk))
        assert response.status_code == 403
        assert Residence.objects.filter(pk=active_residence.pk).exists()


# ---------------------------------------------------------------------------
# NOM field — ID único de propiedad visible en API pública e interna
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestNomField:
    def test_nom_included_in_public_list(self, api_client, db):
        _make_residence(slug="nom-villa", nom="NOM001")
        response = api_client.get(LIST_URL)
        assert response.status_code == 200
        assert response.data["results"][0]["nom"] == "NOM001"

    def test_nom_included_in_public_detail(self, api_client, db):
        res = _make_residence(slug="nom-detail", nom="NOM002")
        response = api_client.get(detail_url(res.slug))
        assert response.status_code == 200
        assert response.data["nom"] == "NOM002"

    def test_nom_included_in_internal_list(self, admin_client, db):
        _make_residence(slug="nom-internal", nom="NOM003")
        response = admin_client.get(INTERNAL_LIST_URL)
        assert response.status_code == 200
        assert response.data[0]["nom"] == "NOM003"

    def test_filter_by_nom_returns_matching_residence(self, api_client, db):
        _make_residence(slug="nom-filter-a", nom="ATH114")
        _make_residence(slug="nom-filter-b", nom="PK01")
        response = api_client.get(LIST_URL, {"nom": "ATH114"})
        assert response.status_code == 200
        assert response.data["count"] == 1
        assert response.data["results"][0]["nom"] == "ATH114"

    def test_nom_can_be_blank(self, api_client, db):
        _make_residence(slug="no-nom-villa")
        response = api_client.get(LIST_URL)
        assert response.status_code == 200
        # nom debe estar presente aunque sea vacío
        assert "nom" in response.data["results"][0]

    def test_nom_unique_constraint(self, db):
        _make_residence(slug="unique-nom-a", nom="UNIQUE01")
        with pytest.raises(Exception):
            _make_residence(slug="unique-nom-b", nom="UNIQUE01")
