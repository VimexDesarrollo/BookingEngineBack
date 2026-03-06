import pytest

from api.models import Booking, Residence

BOOKINGS_URL = "/api/bookings/"


def _payload(residence_id, check_in: str, check_out: str, guests: int = 2) -> dict:
    return {
        "residence_id": str(residence_id),
        "check_in": check_in,
        "check_out": check_out,
        "guests": guests,
        # Datos del huésped y precio — requeridos desde ítem 1 & 2
        "guest_name": "Ana García",
        "guest_email": "ana@example.com",
        "total_price_usd": 900,
    }


@pytest.mark.django_db
class TestBookingGuestData:
    """Ítem 1 — Datos del huésped. Ítem 2 — Precio guardado."""

    def test_returns_400_when_guest_name_is_missing(self, api_client, active_residence):
        payload = _payload(active_residence.id, "2026-06-10", "2026-06-15")
        del payload["guest_name"]

        response = api_client.post(BOOKINGS_URL, payload, format="json")

        assert response.status_code == 400
        assert "guest_name" in response.data

    def test_returns_400_when_guest_email_is_missing(self, api_client, active_residence):
        payload = _payload(active_residence.id, "2026-06-10", "2026-06-15")
        del payload["guest_email"]

        response = api_client.post(BOOKINGS_URL, payload, format="json")

        assert response.status_code == 400
        assert "guest_email" in response.data

    def test_returns_400_when_guest_email_is_invalid(self, api_client, active_residence):
        payload = _payload(active_residence.id, "2026-06-10", "2026-06-15")
        payload["guest_email"] = "not-an-email"

        response = api_client.post(BOOKINGS_URL, payload, format="json")

        assert response.status_code == 400
        assert "guest_email" in response.data

    def test_returns_400_when_total_price_usd_is_missing(self, api_client, active_residence):
        payload = _payload(active_residence.id, "2026-06-10", "2026-06-15")
        del payload["total_price_usd"]

        response = api_client.post(BOOKINGS_URL, payload, format="json")

        assert response.status_code == 400
        assert "total_price_usd" in response.data

    def test_booking_stores_guest_data_and_price(self, api_client, active_residence):
        payload = _payload(active_residence.id, "2026-06-10", "2026-06-15")
        payload["guest_phone"] = "+52 984 123 4567"

        response = api_client.post(BOOKINGS_URL, payload, format="json")

        assert response.status_code == 201
        booking = Booking.objects.get(pk=response.data["id"])
        assert booking.guest_name == "Ana García"
        assert booking.guest_email == "ana@example.com"
        assert booking.guest_phone == "+52 984 123 4567"
        assert booking.total_price_usd == 900


@pytest.mark.django_db
class TestBookingCreateValidation:
    def test_returns_400_when_check_in_is_not_before_check_out(self, api_client, active_residence):
        response = api_client.post(
            BOOKINGS_URL,
            _payload(active_residence.id, "2026-03-10", "2026-03-10"),
            format="json",
        )

        assert response.status_code == 400
        assert "check_out" in response.data

    def test_returns_409_when_range_intersects_existing_booking(self, api_client, active_residence):
        Booking.objects.create(
            residence=active_residence,
            check_in="2026-03-12",
            check_out="2026-03-16",
            guests=2,
            status=Booking.Status.CONFIRMED,
        )

        response = api_client.post(
            BOOKINGS_URL,
            _payload(active_residence.id, "2026-03-10", "2026-03-14"),
            format="json",
        )

        assert response.status_code == 409
        assert response.data["code"] == "DATES_UNAVAILABLE"

    def test_allows_booking_when_blocked_dates_are_outside_range(self, api_client, active_residence):
        payload = _payload(active_residence.id, "2026-07-05", "2026-07-08")
        payload["blocked_dates"] = ["2026-07-10", "2026-07-11"]

        response = api_client.post(BOOKINGS_URL, payload, format="json")

        assert response.status_code == 201

    def test_returns_409_when_range_contains_blocked_dates(self, api_client, active_residence):
        payload = _payload(active_residence.id, "2026-07-09", "2026-07-12")
        payload["blocked_dates"] = ["2026-07-10", "2026-07-11"]

        response = api_client.post(BOOKINGS_URL, payload, format="json")

        assert response.status_code == 409
        assert response.data["code"] == "DATES_UNAVAILABLE"

    def test_allows_boundary_when_checkout_equals_existing_checkin(self, api_client, active_residence):

        Booking.objects.create(
            residence=active_residence,
            check_in="2026-03-15",
            check_out="2026-03-18",
            guests=2,
            status=Booking.Status.CONFIRMED,
        )

        response = api_client.post(
            BOOKINGS_URL,
            _payload(active_residence.id, "2026-03-10", "2026-03-15"),
            format="json",
        )

        assert response.status_code == 201
        assert Booking.objects.filter(
            residence=active_residence,
            check_in="2026-03-10",
            check_out="2026-03-15",
        ).exists()


@pytest.mark.django_db
class TestBookingStayRules:
    """Ítem 5 — min_nights y max_nights (90 noches)."""

    def test_returns_400_when_stay_is_shorter_than_min_nights(self, api_client, db):
        residence = Residence.objects.create(
            name="Villa Min3",
            slug="villa-min3",
            destination="Tulum",
            latitude=20.21,
            longitude=-87.46,
            category="villa",
            beds=2,
            guests=4,
            nightly_rate_usd=300,
            image_url="https://example.com/img.jpg",
            status=Residence.Status.ACTIVE,
            min_nights=3,
        )
        payload = _payload(residence.id, "2026-06-10", "2026-06-11")  # 1 noche

        response = api_client.post(BOOKINGS_URL, payload, format="json")

        assert response.status_code == 400
        assert "check_out" in response.data

    def test_allows_booking_when_stay_equals_min_nights(self, api_client, db):
        residence = Residence.objects.create(
            name="Villa Min3b",
            slug="villa-min3b",
            destination="Tulum",
            latitude=20.21,
            longitude=-87.46,
            category="villa",
            beds=2,
            guests=4,
            nightly_rate_usd=300,
            image_url="https://example.com/img.jpg",
            status=Residence.Status.ACTIVE,
            min_nights=3,
        )
        payload = _payload(residence.id, "2026-06-10", "2026-06-13")  # 3 noches

        response = api_client.post(BOOKINGS_URL, payload, format="json")

        assert response.status_code == 201

    def test_returns_400_when_stay_exceeds_90_nights(self, api_client, active_residence):
        payload = _payload(active_residence.id, "2026-06-01", "2026-09-02")  # 93 noches

        response = api_client.post(BOOKINGS_URL, payload, format="json")

        assert response.status_code == 400
        assert "check_out" in response.data

    def test_allows_booking_when_stay_is_exactly_90_nights(self, api_client, active_residence):
        payload = _payload(active_residence.id, "2026-06-01", "2026-08-30")  # 90 noches

        response = api_client.post(BOOKINGS_URL, payload, format="json")

        assert response.status_code == 201
