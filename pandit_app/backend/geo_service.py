"""
Worldwide City Geocoding & Exact Historical Birth-Date Timezone Resolver.
Uses:
  - Open-Meteo Free Geocoding API (worldwide cities/towns, zero API key required)
  - Offline fallback dictionary of major Indian & global cities
  - `TimezoneFinder` + Python IANA `ZoneInfo` evaluated at exact `birth_datetime` so
    historical DST / timezone changes are resolved to exact decimal hours for Swiss Ephemeris!
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from timezonefinder import TimezoneFinder

_TF = TimezoneFinder()

FALLBACK_CITIES = [
    {"name": "New Delhi, Delhi, India", "lat": 28.6139, "lon": 77.2090, "tz_name": "Asia/Kolkata"},
    {"name": "Gurugram, Haryana, India", "lat": 28.4595, "lon": 77.0266, "tz_name": "Asia/Kolkata"},
    {"name": "Meerut, Uttar Pradesh, India", "lat": 28.9845, "lon": 77.7064, "tz_name": "Asia/Kolkata"},
    {"name": "Mumbai, Maharashtra, India", "lat": 19.0760, "lon": 72.8777, "tz_name": "Asia/Kolkata"},
    {"name": "Pune, Maharashtra, India", "lat": 18.5204, "lon": 73.8567, "tz_name": "Asia/Kolkata"},
    {"name": "Bengaluru, Karnataka, India", "lat": 12.9716, "lon": 77.5946, "tz_name": "Asia/Kolkata"},
    {"name": "Hyderabad, Telangana, India", "lat": 17.3850, "lon": 78.4867, "tz_name": "Asia/Kolkata"},
    {"name": "Chennai, Tamil Nadu, India", "lat": 13.0827, "lon": 80.2707, "tz_name": "Asia/Kolkata"},
    {"name": "Kolkata, West Bengal, India", "lat": 22.5726, "lon": 88.3639, "tz_name": "Asia/Kolkata"},
    {"name": "Jaipur, Rajasthan, India", "lat": 26.9124, "lon": 75.7873, "tz_name": "Asia/Kolkata"},
    {"name": "Lucknow, Uttar Pradesh, India", "lat": 26.8467, "lon": 80.9462, "tz_name": "Asia/Kolkata"},
    {"name": "London, United Kingdom", "lat": 51.5074, "lon": -0.1278, "tz_name": "Europe/London"},
    {"name": "New York, NY, United States", "lat": 40.7128, "lon": -74.0060, "tz_name": "America/New_York"},
    {"name": "San Francisco, CA, United States", "lat": 37.7749, "lon": -122.4194, "tz_name": "America/Los_Angeles"},
    {"name": "Singapore, Singapore", "lat": 1.3521, "lon": 103.8198, "tz_name": "Asia/Singapore"},
    {"name": "Dubai, United Arab Emirates", "lat": 25.2048, "lon": 55.2708, "tz_name": "Asia/Dubai"},
]


def resolve_tz_for_coords_and_dt(lat: float, lon: float, local_dt: datetime) -> tuple[str, float]:
    """Resolve exact IANA timezone name and UTC offset (in decimal hours) at `local_dt`."""
    tz_name = _TF.timezone_at(lat=lat, lng=lon) or "Asia/Kolkata"
    try:
        zi = ZoneInfo(tz_name)
        aware = local_dt.replace(tzinfo=zi)
        offset = aware.utcoffset()
        offset_hours = round(offset.total_seconds() / 3600.0, 4) if offset is not None else 5.5
    except Exception:
        tz_name = "Asia/Kolkata"
        offset_hours = 5.5
    return tz_name, offset_hours


def search_places(query: str) -> list[dict[str, Any]]:
    q = (query or "").strip()
    if len(q) < 2:
        return []
    try:
        with httpx.Client(timeout=5.0) as client:
            resp = client.get(
                "https://geocoding-api.open-meteo.com/v1/search",
                params={"name": q, "count": 8, "language": "en", "format": "json"},
            )
            if resp.status_code == 200:
                results = resp.json().get("results") or []
                out: list[dict[str, Any]] = []
                for item in results:
                    parts = [item.get("name"), item.get("admin1"), item.get("country")]
                    label = ", ".join(p for p in parts if p)
                    lat = float(item["latitude"])
                    lon = float(item["longitude"])
                    tz_name = item.get("timezone") or _TF.timezone_at(lat=lat, lng=lon) or "Asia/Kolkata"
                    out.append(
                        {
                            "name": label,
                            "lat": round(lat, 4),
                            "lon": round(lon, 4),
                            "tz_name": tz_name,
                        }
                    )
                if out:
                    return out
    except Exception:
        pass

    low = q.lower()
    return [c for c in FALLBACK_CITIES if low in c["name"].lower()][:8]
