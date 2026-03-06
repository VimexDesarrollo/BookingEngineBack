"""
PriceLabs pricing service.

In production, set PRICELABS_API_KEY in the environment and populate
pricelabs_listing_id on each Residence.  While either is absent the mock
calculator is used so development works without any external credentials.

Mock pricing rules (applied on top of the residence's nightly_rate_usd):
  • Peak months    (Dec, Jan, Feb, Jul, Aug)  → ×1.25
  • Mid season     (Mar, Apr, May, Nov)        → ×1.00  (base)
  • Low season     (Jun, Sep, Oct)             → ×0.90
  • Weekend nights (Fri, Sat)                  → additional ×1.20

These multipliers are intentionally simple and deterministic so the frontend
can always display meaningful price breakdowns during development.
"""

import datetime
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import TypedDict

# ---------------------------------------------------------------------------
# Types
# ---------------------------------------------------------------------------

class NightRate(TypedDict):
    date: str   # ISO 8601 — "2025-12-20"
    rate: int   # USD


class PricingResult(TypedDict):
    nights: list[NightRate]
    nights_count: int
    subtotal: int


# ---------------------------------------------------------------------------
# Mock calculator
# ---------------------------------------------------------------------------

_PEAK_MONTHS = {12, 1, 2, 7, 8}
_MID_MONTHS  = {3, 4, 5, 11}
# Remaining months (6, 9, 10) → low season
_WEEKEND_DAYS = {4, 5}  # Python weekday(): 0=Mon … 4=Fri, 5=Sat


def _mock_pricing(base_rate: int, checkin: datetime.date, checkout: datetime.date) -> PricingResult:
    nights: list[NightRate] = []
    current = checkin

    while current < checkout:
        multiplier = 1.0

        if current.month in _PEAK_MONTHS:
            multiplier *= 1.25
        elif current.month not in _MID_MONTHS:
            multiplier *= 0.90   # low season

        if current.weekday() in _WEEKEND_DAYS:
            multiplier *= 1.20

        nights.append({
            "date": current.isoformat(),
            "rate": round(base_rate * multiplier),
        })
        current += datetime.timedelta(days=1)

    return {
        "nights": nights,
        "nights_count": len(nights),
        "subtotal": sum(n["rate"] for n in nights),
    }


# ---------------------------------------------------------------------------
# PriceLabs Customer API client
# Docs: https://pricelabs.co/api-doc
# ---------------------------------------------------------------------------

_PRICELABS_BASE_URL = "https://api.pricelabs.co/v1"


def _real_pricelabs_pricing(
    listing_id: str,
    checkin: datetime.date,
    checkout: datetime.date,
    api_key: str,
) -> PricingResult:
    """
    Calls PriceLabs GET /listings/{id}/pricing to retrieve nightly rates
    for the requested date range, then aggregates them.

    The PriceLabs response shape (simplified):
        {
          "listing_id": "abc",
          "prices": [
            {"date": "2025-12-20", "price": 420},
            ...
          ]
        }
    """
    query = urllib.parse.urlencode({
        "start_date": checkin.isoformat(),
        "end_date":   (checkout - datetime.timedelta(days=1)).isoformat(),
    })
    url = f"{_PRICELABS_BASE_URL}/listings/{listing_id}/pricing?{query}"
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type":  "application/json",
        },
    )

    with urllib.request.urlopen(req, timeout=8) as resp:
        data = json.loads(resp.read().decode())

    nights: list[NightRate] = [
        {"date": item["date"], "rate": round(item["price"])}
        for item in data.get("prices", [])
    ]

    return {
        "nights": nights,
        "nights_count": len(nights),
        "subtotal": sum(n["rate"] for n in nights),
    }


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def get_pricing(
    base_rate: int,
    pricelabs_listing_id: str,
    checkin: datetime.date,
    checkout: datetime.date,
) -> PricingResult:
    """
    Returns nightly pricing for the given date range.

    Uses the real PriceLabs API when both PRICELABS_API_KEY is set in the
    environment and pricelabs_listing_id is provided on the residence.
    Falls back to the mock calculator otherwise.
    """
    api_key = os.environ.get("PRICELABS_API_KEY", "").strip()

    if api_key and pricelabs_listing_id:
        try:
            return _real_pricelabs_pricing(pricelabs_listing_id, checkin, checkout, api_key)
        except Exception:
            # Swallow errors and fall back to mock so the page never hard-fails
            pass

    return _mock_pricing(base_rate, checkin, checkout)
