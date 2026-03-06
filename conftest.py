import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from api.models import Residence

User = get_user_model()

# Campos mínimos requeridos para crear una Residence válida en tests
_RESIDENCE_BASE = {
    "name":             "Villa Test",
    "slug":             "villa-test",
    "destination":      "Tulum",
    "latitude":         20.21,
    "longitude":        -87.46,
    "category":         "villa",
    "beds":             4,
    "guests":           8,
    "nightly_rate_usd": 300,
    "image_url":        "https://example.com/img.jpg",
    "status":           Residence.Status.ACTIVE,
}


@pytest.fixture
def api_client():
    """Cliente HTTP sin autenticación — simula usuario público."""
    return APIClient()


@pytest.fixture
def admin_user(db):
    """Superusuario para probar endpoints internos (IsAdminUser)."""
    return User.objects.create_superuser(
        username="admin",
        password="testpass123",
        email="admin@vimex.com",
    )


@pytest.fixture
def admin_client(admin_user):
    """Cliente autenticado como superusuario."""
    client = APIClient()
    client.force_authenticate(user=admin_user)
    return client


@pytest.fixture
def active_residence(db):
    """Residencia activa lista para usar en tests públicos."""
    return Residence.objects.create(**_RESIDENCE_BASE)


@pytest.fixture(autouse=True)
def disable_throttling(settings):
    """
    Deshabilita el rate limiting en todos los tests.
    Sin esto, tests que hacen múltiples requests al mismo endpoint fallarían con 429.
    pytest-django revierte settings automáticamente después de cada test.
    """
    settings.REST_FRAMEWORK = {
        **settings.REST_FRAMEWORK,
        "DEFAULT_THROTTLE_RATES": {"anon": "10000/minute"},
    }
