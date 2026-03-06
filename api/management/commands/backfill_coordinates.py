from django.core.management.base import BaseCommand

from api.models import Residence
from api.services import resolve_map_coordinates


class Command(BaseCommand):
    help = "Resolve Google Maps URLs and backfill missing coordinates for all residences."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Print what would be updated without saving.",
        )
        parser.add_argument(
            "--slug",
            type=str,
            help="Only process the residence with this slug.",
        )

    def handle(self, *args, **options):
        dry_run = options["dry_run"]
        target_slug = options.get("slug")

        qs = Residence.objects.all()
        if target_slug:
            qs = qs.filter(slug=target_slug)

        updated = 0
        failed  = 0

        for residence in qs:
            url = residence.map_location_url
            if not url:
                self.stdout.write(self.style.WARNING(f"  SKIP  {residence.slug} — no map_location_url"))
                continue

            try:
                lat, lon = resolve_map_coordinates(url)
            except ValueError as exc:
                self.stdout.write(self.style.ERROR(f"  FAIL  {residence.slug} — {exc}"))
                failed += 1
                continue

            if dry_run:
                self.stdout.write(f"  DRY   {residence.slug} → ({lat}, {lon})")
            else:
                residence.latitude  = lat
                residence.longitude = lon
                residence.save(update_fields=["latitude", "longitude"])
                self.stdout.write(self.style.SUCCESS(f"  OK    {residence.slug} → ({lat}, {lon})"))

            updated += 1

        self.stdout.write(
            f"\nDone. {'Would update' if dry_run else 'Updated'}: {updated}  Failed: {failed}"
        )
