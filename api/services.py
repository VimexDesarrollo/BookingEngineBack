import datetime
import re
import ssl
import urllib.request
from collections.abc import Iterator
from urllib.error import URLError

import certifi
from django.utils.text import slugify

from .models import Residence

# Patterns that cover the most common Google Maps URL formats
_COORD_PATTERNS = [
    re.compile(r'/@(-?\d+\.?\d*),(-?\d+\.?\d*)'),       # /@lat,lon,zoom
    re.compile(r'[?&]q=(-?\d+\.?\d*),(-?\d+\.?\d*)'),   # ?q=lat,lon
    re.compile(r'[?&]query=(-?\d+\.?\d*),(-?\d+\.?\d*)'), # ?query=lat,lon
    re.compile(r'll=(-?\d+\.?\d*),(-?\d+\.?\d*)'),        # ll=lat,lon
]


def resolve_map_coordinates(url: str) -> tuple[float, float]:
    """
    Follow redirects from a Google Maps URL (short or full) and extract
    (latitude, longitude). Raises ValueError with a clear message on failure.
    """
    if not url or not url.strip():
        raise ValueError("map_location_url is required to resolve coordinates.")

    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0"},
        )
        ctx = ssl.create_default_context(cafile=certifi.where())
        with urllib.request.urlopen(req, timeout=10, context=ctx) as response:
            final_url = response.url
    except URLError as exc:
        raise ValueError(f"Could not reach Google Maps URL: {exc}") from exc

    for pattern in _COORD_PATTERNS:
        match = pattern.search(final_url)
        if match:
            return float(match.group(1)), float(match.group(2))

    raise ValueError(
        f"Could not extract coordinates from resolved URL: {final_url!r}. "
        "Provide a Google Maps link that includes a visible pin or coordinates."
    )


def expand_booking_to_dates(
    check_in: datetime.date,
    check_out: datetime.date,
) -> Iterator[datetime.date]:
    """
    Yields every night a guest occupies: [check_in, check_out).
    check_out is excluded because the guest has already left that day.
    """
    current = check_in
    while current < check_out:
        yield current
        current += datetime.timedelta(days=1)


def generate_unique_slug(name: str) -> str:
    """Generate a URL-safe unique slug from a residence name."""
    base = slugify(name)
    if not Residence.objects.filter(slug=base).exists():
        return base
    i = 1
    while Residence.objects.filter(slug=f"{base}-{i}").exists():
        i += 1
    return f"{base}-{i}"


def normalize_map_location_url(lat: float, lon: float) -> str:
    """
    Return the canonical Google Maps URL for a location.

    Always uses the ?api=1&query=lat,lon format so the frontend
    receives a consistent URL regardless of what format the user
    originally provided (short goo.gl, full URL with zoom, embed, etc.).
    """
    return f"https://www.google.com/maps/search/?api=1&query={lat},{lon}"
