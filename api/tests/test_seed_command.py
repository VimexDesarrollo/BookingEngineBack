import pytest
from django.core.management import call_command

from api.models import Residence

EXPECTED_COUNT = 53


@pytest.mark.django_db
class TestSeedDevData:
    def test_seed_creates_all_residences(self):
        call_command("seed_dev_data")
        assert Residence.objects.count() == EXPECTED_COUNT

    def test_all_seeded_residences_are_active(self):
        call_command("seed_dev_data")
        inactive = Residence.objects.exclude(status=Residence.Status.ACTIVE)
        assert not inactive.exists(), f"Residencias no activas: {list(inactive.values_list('slug', flat=True))}"

    def test_seed_is_idempotent(self):
        call_command("seed_dev_data")
        call_command("seed_dev_data")
        assert Residence.objects.count() == EXPECTED_COUNT

    def test_clear_flag_removes_existing_before_seed(self):
        call_command("seed_dev_data")
        call_command("seed_dev_data", clear=True)
        assert Residence.objects.count() == EXPECTED_COUNT

    def test_all_residences_have_coordinates(self):
        call_command("seed_dev_data")
        missing = Residence.objects.filter(latitude=0, longitude=0)
        assert not missing.exists(), f"Sin coordenadas: {list(missing.values_list('slug', flat=True))}"

    def test_all_residences_have_image_url(self):
        call_command("seed_dev_data")
        no_image = Residence.objects.filter(image_url="")
        assert not no_image.exists(), f"Sin imagen: {list(no_image.values_list('slug', flat=True))}"

    def test_residences_cover_all_three_destinations(self):
        call_command("seed_dev_data")
        destinations = set(Residence.objects.values_list("destination", flat=True))
        assert "Playa del Carmen" in destinations
        assert "Akumal" in destinations
        assert "Tulum" in destinations

    def test_all_residences_have_min_nights(self):
        call_command("seed_dev_data")
        zero_min = Residence.objects.filter(min_nights=0)
        assert not zero_min.exists()

    def test_all_residences_have_nom(self):
        call_command("seed_dev_data")
        no_nom = Residence.objects.filter(nom__isnull=True) | Residence.objects.filter(nom="")
        assert not no_nom.exists(), f"Sin NOM: {list(no_nom.values_list('slug', flat=True))}"

    def test_nom_values_are_unique(self):
        call_command("seed_dev_data")
        noms = list(Residence.objects.values_list("nom", flat=True))
        assert len(noms) == len(set(noms)), "NOMs duplicados en el seed"

    def test_known_nom_values_exist(self):
        call_command("seed_dev_data")
        expected = {"A201", "ATH114", "PALM77", "VBRIANNA", "TAO117G", "SAN201A"}
        found = set(Residence.objects.filter(nom__in=expected).values_list("nom", flat=True))
        assert found == expected
