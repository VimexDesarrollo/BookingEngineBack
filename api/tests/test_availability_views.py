import pytest

from api.models import Booking

AVAILABILITY_URL = "/api/residences/{}/availability/"


@pytest.mark.django_db
class TestResidenceAvailability:
    def _url(self, residence_id):
        return AVAILABILITY_URL.format(residence_id)

    # ------------------------------------------------------------------ #
    # 200 — respuesta válida                                               #
    # ------------------------------------------------------------------ #

    def test_returns_200_with_correct_shape(self, api_client, active_residence):
        response = api_client.get(
            self._url(active_residence.id),
            {"start": "2026-03-01", "end": "2026-03-31"},
        )

        assert response.status_code == 200
        assert response.data["residence_id"] == str(active_residence.id)
        assert response.data["start"] == "2026-03-01"
        assert response.data["end"] == "2026-03-31"
        assert isinstance(response.data["blocked_dates"], list)
        assert isinstance(response.data["min_nights"], int)
        assert isinstance(response.data["timezone"], str)

    def test_blocked_dates_include_nights_from_confirmed_booking(
        self, api_client, active_residence
    ):
        # Booking check_in=Mar 10, check_out=Mar 13 → nights Mar 10, 11, 12
        Booking.objects.create(
            residence=active_residence,
            check_in="2026-03-10",
            check_out="2026-03-13",
            guests=2,
            status=Booking.Status.CONFIRMED,
        )

        response = api_client.get(
            self._url(active_residence.id),
            {"start": "2026-03-01", "end": "2026-03-31"},
        )

        assert response.status_code == 200
        assert "2026-03-10" in response.data["blocked_dates"]
        assert "2026-03-11" in response.data["blocked_dates"]
        assert "2026-03-12" in response.data["blocked_dates"]
        # El día de checkout queda libre para el siguiente huésped
        assert "2026-03-13" not in response.data["blocked_dates"]

    def test_blocked_dates_include_nights_from_pending_booking(
        self, api_client, active_residence
    ):
        Booking.objects.create(
            residence=active_residence,
            check_in="2026-04-05",
            check_out="2026-04-07",
            guests=2,
            status=Booking.Status.PENDING,
        )

        response = api_client.get(
            self._url(active_residence.id),
            {"start": "2026-04-01", "end": "2026-04-30"},
        )

        assert "2026-04-05" in response.data["blocked_dates"]
        assert "2026-04-06" in response.data["blocked_dates"]
        assert "2026-04-07" not in response.data["blocked_dates"]

    def test_cancelled_booking_does_not_block_dates(
        self, api_client, active_residence
    ):
        Booking.objects.create(
            residence=active_residence,
            check_in="2026-05-10",
            check_out="2026-05-12",
            guests=2,
            status=Booking.Status.CANCELLED,
        )

        response = api_client.get(
            self._url(active_residence.id),
            {"start": "2026-05-01", "end": "2026-05-31"},
        )

        assert "2026-05-10" not in response.data["blocked_dates"]

    def test_blocked_dates_are_sorted_and_unique(self, api_client, active_residence):
        Booking.objects.create(
            residence=active_residence,
            check_in="2026-03-10",
            check_out="2026-03-13",
            guests=2,
            status=Booking.Status.CONFIRMED,
        )

        response = api_client.get(
            self._url(active_residence.id),
            {"start": "2026-03-01", "end": "2026-03-31"},
        )

        dates = response.data["blocked_dates"]
        assert dates == sorted(set(dates))

    def test_returns_empty_blocked_dates_when_no_bookings(
        self, api_client, active_residence
    ):
        response = api_client.get(
            self._url(active_residence.id),
            {"start": "2026-06-01", "end": "2026-06-30"},
        )

        assert response.status_code == 200
        assert response.data["blocked_dates"] == []

    # ------------------------------------------------------------------ #
    # 400 — parámetros inválidos                                           #
    # ------------------------------------------------------------------ #

    def test_returns_400_when_start_is_missing(self, api_client, active_residence):
        response = api_client.get(
            self._url(active_residence.id),
            {"end": "2026-03-31"},
        )
        assert response.status_code == 400

    def test_returns_400_when_end_is_missing(self, api_client, active_residence):
        response = api_client.get(
            self._url(active_residence.id),
            {"start": "2026-03-01"},
        )
        assert response.status_code == 400

    def test_returns_400_when_start_is_after_end(self, api_client, active_residence):
        response = api_client.get(
            self._url(active_residence.id),
            {"start": "2026-03-31", "end": "2026-03-01"},
        )
        assert response.status_code == 400

    def test_returns_400_when_range_exceeds_365_days(
        self, api_client, active_residence
    ):
        response = api_client.get(
            self._url(active_residence.id),
            {"start": "2026-01-01", "end": "2027-01-02"},  # 366 días
        )
        assert response.status_code == 400

    # ------------------------------------------------------------------ #
    # 404 — residencia inexistente                                         #
    # ------------------------------------------------------------------ #

    def test_returns_404_for_unknown_residence(self, api_client):
        import uuid
        response = api_client.get(
            AVAILABILITY_URL.format(uuid.uuid4()),
            {"start": "2026-03-01", "end": "2026-03-31"},
        )
        assert response.status_code == 404
