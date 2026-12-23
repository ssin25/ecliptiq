"""Build a contact snapshot. Recorded inputs and derived data are saved together."""

from datetime import datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from astro_generalizer import (
    NAKS_27, _SWE_LOCK, compute_contact_chart_and_spark, jme,
    rectify_birth_time_second_by_second,
)
from geo_service import resolve_tz_for_coords_and_dt


def _lunar_range(midnight: datetime, zone: str) -> dict[str, Any]:
    # The Moon advances monotonically over a civil day. Include every mansion crossed.
    def longitude(when: datetime) -> float:
        offset = when.replace(tzinfo=ZoneInfo(zone)).utcoffset()
        if offset is None:
            raise ValueError("Cannot resolve the birthplace timezone.")
        return jme.calc_positions(jme.dt_to_jd(when, offset.total_seconds() / 3600))["Moon"]["lon"]

    with _SWE_LOCK:
        start = longitude(midnight)
        end = longitude(midnight + timedelta(days=1, seconds=-1))
    if end < start:
        end += 360
    signs = [jme.SIGNS[i % 12] for i in range(int(start / 30), int(end / 30) + 1)]
    mansions = [NAKS_27[i % 27][0] for i in range(int(start * 27 / 360), int(end * 27 / 360) + 1)]
    return {"moon_sign": " / ".join(signs), "moon_nakshatra": " / ".join(mansions),
            "lagna_sign": "", "spark_score": None, "natal_summary": {}}


def calculate_orbit(owner: dict[str, Any], fields: dict[str, Any]) -> dict[str, Any]:
    known = fields["time_known"]
    raw = datetime.combine(fields["dob_date"], fields["dob_time"] if known else time.min)
    lat, lon = fields["birth_lat"], fields["birth_lon"]
    zone, offset = resolve_tz_for_coords_and_dt(lat, lon, raw)
    events = fields["life_events"]
    tolerance = fields["uncertainty_minutes"]
    name, place = fields["name"].strip(), fields["birth_place"].strip()
    relation = fields["relationship"].strip()
    report = None
    working = raw
    if known and any(e["category"] != "other" for e in events):
        comparison = rectify_birth_time_second_by_second(
            name, fields["gender"], raw, place, lat, lon, offset, tolerance, events,
            local_only=True,
        )
        report = comparison["report"]
        report.pop("confidence_pct", None)
        if fields["use_estimate"]:
            working = datetime.fromisoformat(comparison["rectified_dob_iso"])
            _, offset = resolve_tz_for_coords_and_dt(lat, lon, working)

    if known:
        result = compute_contact_chart_and_spark(
            owner, name, relation, fields["gender"], working, True, place, lat, lon, offset
        )
        if relation not in ("partner", "spouse", "crush"):
            result["spark_score"] = None
            result["natal_summary"].pop("resonance_breakdown", None)
    else:
        result = _lunar_range(raw, zone)

    result["natal_summary"]["orbit"] = {
        "basis": ("estimate" if fields["use_estimate"] else "recorded") if known else "date only",
        "working_dob_iso": working.isoformat() if known else None,
        "uncertainty_minutes": tolerance, "life_events": events, "report": report,
    }
    return {
        "id": fields["id"], "name": name, "relationship": relation,
        "gender": fields["gender"], "time_known": known,
        "dob_iso": raw.isoformat() if known else raw.date().isoformat(),
        "birth_place": place, "birth_lat": lat, "birth_lon": lon,
        "birth_tz_name": zone, "birth_tz_offset": offset, "notes": fields["notes"].strip(),
        **result,
    }
