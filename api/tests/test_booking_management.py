import pytest

from api.models import Booking

BOOKINGS_URL = "/api/bookings/"


def _booking(residence, check_in="2026-08-10", check_out="2026-08-15", status=Booking.Status.PENDING):
    return Booking.objects.create(
        residence=residence,
        check_in=check_in,
        check_out=check_out,
        guests=2,
        guest_name="Ana García",
        guest_email="ana@example.com",
        total_price_usd=900,
        status=status,
    )


def _confirm_url(booking_id):
    return f"{BOOKINGS_URL}{booking_id}/confirm/"


def _cancel_url(booking_id):
    return f"{BOOKINGS_URL}{booking_id}/cancel/"


@pytest.mark.django_db
class TestBookingConfirm:
    def test_admin_can_confirm_pending_booking(self, admin_client, active_residence):
        booking = _booking(active_residence)

        response = admin_client.post(_confirm_url(booking.id))

        assert response.status_code == 200
        booking.refresh_from_db()
        assert booking.status == Booking.Status.CONFIRMED

    def test_public_cannot_confirm_booking(self, api_client, active_residence):
        booking = _booking(active_residence)

        response = api_client.post(_confirm_url(booking.id))

        assert response.status_code == 403

    def test_returns_409_when_confirming_already_confirmed_booking(self, admin_client, active_residence):
        booking = _booking(active_residence, status=Booking.Status.CONFIRMED)

        response = admin_client.post(_confirm_url(booking.id))

        assert response.status_code == 409

    def test_returns_404_for_unknown_booking(self, admin_client):
        import uuid
        response = admin_client.post(_confirm_url(uuid.uuid4()))

        assert response.status_code == 404


@pytest.mark.django_db
class TestBookingCancel:
    def test_admin_can_cancel_pending_booking(self, admin_client, active_residence):
        booking = _booking(active_residence)

        response = admin_client.post(_cancel_url(booking.id))

        assert response.status_code == 200
        booking.refresh_from_db()
        assert booking.status == Booking.Status.CANCELLED

    def test_admin_can_cancel_confirmed_booking(self, admin_client, active_residence):
        booking = _booking(active_residence, status=Booking.Status.CONFIRMED)

        response = admin_client.post(_cancel_url(booking.id))

        assert response.status_code == 200
        booking.refresh_from_db()
        assert booking.status == Booking.Status.CANCELLED

    def test_public_cannot_cancel_booking(self, api_client, active_residence):
        booking = _booking(active_residence)

        response = api_client.post(_cancel_url(booking.id))

        assert response.status_code == 403

    def test_returns_409_when_cancelling_already_cancelled_booking(self, admin_client, active_residence):
        booking = _booking(active_residence, status=Booking.Status.CANCELLED)

        response = admin_client.post(_cancel_url(booking.id))

        assert response.status_code == 409
