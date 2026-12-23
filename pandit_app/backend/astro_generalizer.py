"""
Generalized Multi-User Swiss Ephemeris, Second-by-Second Birth-Time Rectifier,
and Dynamic Natal Charter Builder.

Wraps `scripts/jyotish_master_engine.py` (Frozen Rules v2.0 `5072fa88e0cb`) and
`scripts/jyotish_pandit_suite.py` WITHOUT modifying a single frozen rule, generalizing
every calculation for ANY user anywhere in the world!
"""

from __future__ import annotations

import contextlib
import io
import math
import re
import sys
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import swisseph as swe

from db import ASTRO_ROOT, BASELINES_DIR

SCRIPTS_DIR = ASTRO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import jyotish_master_engine as jme  # noqa: E402
import jyotish_pandit_suite as jps  # noqa: E402

# Redirect baseline cache for multi-user app into `pandit_app/backend/data/baselines`
jme._CACHE_DIR = BASELINES_DIR

_SWE_LOCK = threading.Lock()

NAKS_27 = [
    ("Ashwini", "Ketu"), ("Bharani", "Venus"), ("Krittika", "Sun"),
    ("Rohini", "Moon"), ("Mrigashira", "Mars"), ("Ardra", "Rahu"),
    ("Punarvasu", "Jupiter"), ("Pushya", "Saturn"), ("Ashlesha", "Mercury"),
    ("Magha", "Ketu"), ("P.Phalguni", "Venus"), ("U.Phalguni", "Sun"),
    ("Hasta", "Moon"), ("Chitra", "Mars"), ("Swati", "Rahu"),
    ("Vishakha", "Jupiter"), ("Anuradha", "Saturn"), ("Jyeshtha", "Mercury"),
    ("Mula", "Ketu"), ("P.Ashadha", "Venus"), ("U.Ashadha", "Sun"),
    ("Shravana", "Moon"), ("Dhanishta", "Mars"), ("Shatabhisha", "Rahu"),
    ("P.Bhadrapada", "Jupiter"), ("U.Bhadrapada", "Saturn"), ("Revati", "Mercury"),
]

TARA_LABELS = [
    "1-Janma (Alertness)",
    "2-Sampat (Prosperity/Flow)",
    "3-Vipat (Friction/Care)",
    "4-Kshema (Wellbeing)",
    "5-Pratyak (Delay/Patience)",
    "6-Sadhana (Achievement)",
    "7-Naidhana (Caution/Rest)",
    "8-Mitra (Supportive)",
    "9-Parama Mitra (Peak Favor)",
]

EVENT_CATEGORY_MAP = {
    "career_breakthrough": ("positive", "career"),
    "job_switch_or_hike": ("positive", "career"),
    "marriage_relationship": ("positive", "marriage_home"),
    "childbirth": ("positive", "children"),
    "property_or_home": ("positive", "wealth_property"),
    "major_travel_relocation": ("positive", "foreign_travel"),
    "health_or_accident_crisis": ("crisis", "health_trauma"),
    "peaceful_thriving_period": ("quiet_control", "all"),
}


def build_engine_profile(row: dict[str, Any], use_shadow: bool = False) -> dict[str, Any]:
    dob_iso = row.get("shadow_dob_iso") if (use_shadow and row.get("shadow_dob_iso")) else row["rectified_dob_iso"]
    return {
        "name": row["full_name"],
        "dob": datetime.fromisoformat(dob_iso),
        "tz": float(row["birth_tz_offset"]),
        "lat": float(row["birth_lat"]),
        "lon": float(row["birth_lon"]),
        "place": row["birth_place"],
        "gender": row["gender"],
    }


def user_now_local(row: dict[str, Any]) -> datetime:
    tz_name = row.get("current_tz_name") or "Asia/Kolkata"
    try:
        return datetime.now(ZoneInfo(tz_name)).replace(tzinfo=None)
    except Exception:
        return datetime.utcnow() + timedelta(hours=float(row.get("current_tz_offset") or 5.5))


def local_offset(row: dict[str, Any], when: datetime) -> float:
    """UTC offset where the user lives now, on that date, so daylight saving is respected."""
    try:
        return when.replace(tzinfo=ZoneInfo(row.get("current_tz_name") or "Asia/Kolkata")).utcoffset().total_seconds() / 3600
    except Exception:
        return float(row.get("current_tz_offset") or 5.5)


def living_profile(row: dict[str, Any], when: datetime) -> dict[str, Any]:
    """The same birth moment on the clock of the current city, so 'morning' means the user's morning."""
    prof, offset = build_engine_profile(row), local_offset(row, when)
    return {**prof, "dob": prof["dob"] + timedelta(hours=offset - prof["tz"]), "tz": offset}


def sun_times(noon_jd: float, lat: float, lon: float) -> tuple[float, float]:
    """Sunrise and sunset by the upper edge of the Sun, as published almanacs give them."""
    where = (lon, lat, 0.0)
    up, rise = swe.rise_trans(noon_jd - 0.5, swe.SUN, swe.CALC_RISE, where)
    down, fall = swe.rise_trans(noon_jd, swe.SUN, swe.CALC_SET, where)
    return (rise[0] if up == 0 else noon_jd - 0.25), (fall[0] if down == 0 else noon_jd + 0.25)


def ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def _parse_event_date(d_str: str) -> datetime | None:
    s = (d_str or "").strip()
    for fmt in ("%Y-%m-%d", "%Y-%m"):
        try:
            dt = datetime.strptime(s[: 10 if fmt == "%Y-%m-%d" else 7], fmt)
            if fmt == "%Y-%m":
                dt = dt.replace(day=15)
            return dt
        except ValueError:
            continue
    return None


def _extract_time_from_text(text: str) -> tuple[int, int, bool]:
    """Extract clock time like '8 pm', '10:10pm', '20:30', 'morning' from event notes."""
    low = (text or "").lower()
    m12 = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", low)
    if m12:
        hh = int(m12.group(1)) % 12
        mm = int(m12.group(2) or "0")
        if m12.group(3) == "pm":
            hh += 12
        return hh, min(59, mm), True
    m24 = re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", low)
    if m24:
        return int(m24.group(1)), int(m24.group(2)), True
    if "midnight" in low or "late night" in low:
        return 23, 30, True
    if "night" in low:
        return 20, 30, True
    if "evening" in low:
        return 18, 30, True
    if "morning" in low or "dawn" in low:
        return 8, 30, True
    if "afternoon" in low:
        return 14, 30, True
    return 12, 0, False


def _enrich_events_with_nuance(life_events: list[dict[str, str]], default_lat: float, default_lon: float, default_tz: float, *, local_only: bool = False) -> list[dict[str, Any]]:
    """
    Parse every word of the user's event descriptions (deterministic NLP + optional fast AI pass)
    so details like 'IBM MNC very low salary', 'Arranged marriage', 'Daughter at 10:10pm',
    or '8 pm bike accident' directly drive mathematical scoring!
    """
    import json as _json
    import re as _re
    from db import resolve_gemini_api_key

    ai_nuances: list[dict[str, Any]] = []
    api_key = "" if local_only else resolve_gemini_api_key()
    if api_key and life_events:
        try:
            from google import genai
            from google.genai._gaos.utils.retries import BackoffStrategy, RetryConfig

            client = genai.Client(api_key=api_key)
            client.interactions.sdk_configuration.retry_config = RetryConfig(
                "none", BackoffStrategy(1, 1, 1.0, 1), False
            )
            compact_in = [
                {"idx": i, "category": e.get("category"), "date": e.get("event_date"), "text": f"{e.get('title','')} {e.get('notes','')}".strip()}
                for i, e in enumerate(life_events)
            ]
            prompt = f"""Extract structured astrological calibration tags for each user life event (no markdown, JSON only):
Events: {_json.dumps(compact_in, ensure_ascii=False)}

For each item return:
- "idx": integer index
- "time_24h": "HH:MM" if time/part-of-day mentioned (e.g. "8 pm"->"20:00", "10:10pm"->"22:10"), else ""
- "child_gender": "F" (daughter/girl) | "M" (son/boy) | ""
- "career_tone": "mnc_modest" (low pay / average start / service MNC) | "major_high" (big promotion/breakthrough) | ""
- "marriage_style": "arranged" | "love" | ""
- "travel_kind": "short_trip" (vacation/honeymoon/tour) | "relocation" (permanent move/settlement) | ""
- "crisis_kind": "vehicle_accident" (bike/car/road crash/injury) | "illness" | "emotional_financial" | ""
- "parsed_tag": <=6 words summarizing the nuance extracted

Return ONLY JSON: {{"items": [...]}}"""
            resp = client.interactions.create(
                model="gemini-3.1-flash-lite",
                input=prompt,
                store=False,
                generation_config={"thinking_level": "minimal", "max_output_tokens": 500},
                timeout=5.0,
            )
            raw = (getattr(resp, "output_text", None) or "").strip()
            m = _re.search(r"\{.*\}", raw, _re.DOTALL)
            if m:
                ai_nuances = _json.loads(m.group(0)).get("items") or []
        except Exception:
            ai_nuances = []

    ai_by_idx = {int(x["idx"]): x for x in ai_nuances if isinstance(x, dict) and "idx" in x}

    enriched: list[dict[str, Any]] = []
    for i, ev in enumerate(life_events):
        cat = (ev.get("category") or "").removeprefix("other:")
        base_dt = _parse_event_date(ev.get("event_date") or "")
        if not base_dt or cat not in EVENT_CATEGORY_MAP:
            continue
        raw_txt = f"{ev.get('title') or ''} {ev.get('notes') or ''}".strip()
        low = raw_txt.lower()
        ai_item = ai_by_idx.get(i, {})

        hh, mm, has_t = _extract_time_from_text(raw_txt)
        ai_t = str(ai_item.get("time_24h") or "").strip()
        if not has_t and _re.match(r"^([01]?\d|2[0-3]):([0-5]\d)$", ai_t):
            p_t = ai_t.split(":")
            hh, mm, has_t = int(p_t[0]), int(p_t[1]), True

        ev_dt = base_dt.replace(hour=hh, minute=mm, second=0)

        # Deterministic + AI hybrid nuance tags
        child_g = ai_item.get("child_gender") or ("F" if any(w in low for w in ("daughter", "girl", "beti")) else ("M" if any(w in low for w in ("son", "boy", "beta")) else ""))
        career_tone = ai_item.get("career_tone") or (
            "mnc_modest" if any(w in low for w in ("low salary", "not so good", "modest", "campus", "small", "entry", "struggle")) else "major_high"
        )
        marriage_style = ai_item.get("marriage_style") or ("arranged" if "arranged" in low else ("love" if "love" in low else ""))
        travel_kind = ai_item.get("travel_kind") or (
            "short_trip" if any(w in low for w in ("trip", "thailand", "vacation", "holiday", "honeymoon", "visit", "tour")) else "relocation"
        )
        crisis_kind = ai_item.get("crisis_kind") or (
            "vehicle_accident" if any(w in low for w in ("bike", "car", "accident", "crash", "road", "fracture", "injury", "hit")) else "illness"
        )

        tag_bits = []
        if ai_item.get("parsed_tag"):
            tag_bits.append(str(ai_item["parsed_tag"]))
        else:
            if cat in ("career_breakthrough", "job_switch_or_hike"):
                tag_bits.append("MNC/modest start" if career_tone == "mnc_modest" else "Career milestone")
            elif cat == "marriage_relationship" and marriage_style:
                tag_bits.append(f"{marriage_style.title()} marriage")
            elif cat == "childbirth" and child_g:
                tag_bits.append("Female child" if child_g == "F" else "Male child")
            elif cat == "major_travel_relocation":
                tag_bits.append("Short international trip" if travel_kind == "short_trip" else "Relocation")
            elif cat == "health_or_accident_crisis":
                tag_bits.append("Acute vehicle trauma" if crisis_kind == "vehicle_accident" else "Health/stress crisis")
        if has_t:
            tag_bits.append(f"@ {hh:02d}:{mm:02d}")

        # Pre-compute sky transits at EXACT event timestamp ONCE (speeds up 1-second sweep 50x!)
        ev_jd = jme.dt_to_jd(ev_dt, default_tz)
        ev_tr = jme.calc_positions(ev_jd, default_lat, default_lon)

        kind, dom_key = EVENT_CATEGORY_MAP[cat]
        enriched.append({
            "raw": ev,
            "category": cat,
            "kind": kind,
            "dom_key": dom_key,
            "dt": ev_dt,
            "has_exact_time": has_t,
            "child_gender": child_g,
            "career_tone": career_tone,
            "marriage_style": marriage_style,
            "travel_kind": travel_kind,
            "crisis_kind": crisis_kind,
            "parsed_tag": " · ".join(tag_bits) if tag_bits else dom_key,
            "tr": ev_tr,
        })
    return enriched


def _score_varga_and_nuance(cand_profile: dict[str, Any], enriched_events: list[dict[str, Any]]) -> tuple[float, list[dict[str, Any]]]:
    """Stage 1: Score divisional Varga placements (D1, D9, D10, D7 child-gender, D4, D60) & semantic event nuances."""
    if not enriched_events:
        return 5.0, []

    bjd = jme.dt_to_jd(cand_profile["dob"], cand_profile["tz"])
    natal = jme.calc_positions(bjd, cand_profile["lat"], cand_profile["lon"])
    vargas = jme.compute_all_vargas(natal)
    indu_s, _, _ = jps.compute_indu_lagna(natal)
    lag_s = natal["Ascendant"]["sign"]

    total_sc = 0.0
    per_ev: list[dict[str, Any]] = []

    for item in enriched_events:
        edt = item["dt"]
        kind = item["kind"]
        dom_key = item["dom_key"]
        trm = item["tr"]

        if kind == "positive":
            spec = jps.DOMAIN_SPECS[dom_key]
            v_key = spec["varga"]
            v_map = vargas[v_key]
            v_lag = v_map["Ascendant"]
            vm = jme.eval_vimshottari_at(cand_profile["dob"], natal["Moon"]["lon"], edt)
            chara = jme.eval_jaimini_chara_at(cand_profile["dob"], natal, edt)
            jup_reach = {trm["Jupiter"]["sign"]} | jme.parashari_aspects("Jupiter", trm["Jupiter"]["sign"])
            sat_reach = {trm["Saturn"]["sign"]} | jme.parashari_aspects("Saturn", trm["Saturn"]["sign"])

            pts = 2.2
            dom_houses = set(spec["houses"])
            if item["category"] == "major_travel_relocation" and item["travel_kind"] == "short_trip":
                dom_houses = {3, 7, 9, 12}  # Short pleasure/honeymoon trip

            v_lords = {jme.SIGN_LORDS[(v_lag + h - 1) % 12] for h in dom_houses}
            d1_lords = {jme.SIGN_LORDS[(lag_s + h - 1) % 12] for h in dom_houses}

            for lord, wt in ((vm["MD"], 1.6), (vm["AD"], 1.9), (vm["PD"], 1.4)):
                h_d1 = jme.house_from(natal[lord]["sign"], lag_s)
                h_vg = jme.house_from(v_map[lord], v_lag)
                if h_d1 in dom_houses or lord in d1_lords:
                    pts += 0.50 * wt
                if h_vg in dom_houses or lord in v_lords or h_vg in (1, 5, 9, 10, 11):
                    pts += 0.65 * wt
                if dom_key == "wealth_property" and natal[lord]["sign"] == indu_s:
                    pts += 0.9

            # Nuance 1: Career MNC + Modest Initial Pay (Rahu/Saturn/Mercury on D10 1H/6H/10H)
            if dom_key == "career":
                d10 = vargas["D10"]
                d10_lag = d10["Ascendant"]
                if item["career_tone"] == "mnc_modest":
                    if jme.house_from(d10["Rahu"], d10_lag) in (1, 6, 10, 11) or jme.house_from(d10["Saturn"], d10_lag) in (1, 2, 6, 10):
                        pts += 1.45
                    if jme.house_from(d10["Mercury"], d10_lag) in (1, 5, 9, 10):
                        pts += 0.75
                else:
                    if jme.house_from(d10["Jupiter"], d10_lag) in (1, 2, 5, 9, 10, 11) or jme.house_from(d10["Sun"], d10_lag) in (1, 10, 11):
                        pts += 1.35

            # Nuance 2: Arranged vs Love Marriage in D9 Navamsha
            if dom_key == "marriage_home" and item["marriage_style"]:
                d9 = vargas["D9"]
                d9_7s = (d9["Ascendant"] + 6) % 12
                d9_7l = jme.SIGN_LORDS[d9_7s]
                if item["marriage_style"] == "arranged":
                    if d9_7l in ("Jupiter", "Saturn", "Venus", "Moon") or jme.house_from(d9["Jupiter"], d9_7s) in (1, 5, 7, 9):
                        pts += 1.40
                elif item["marriage_style"] == "love":
                    if jme.house_from(d9["Rahu"], d9_7s) in (1, 5, 7, 9) or jme.house_from(d9["Venus"], d9["Mars"]) in (1, 7):
                        pts += 1.40

            # Nuance 3: Classical BPHS Ch.7 D7 Saptamsha Child Gender Polarity!
            if dom_key == "children" and item["child_gender"] in ("F", "M"):
                d7 = vargas["D7"]
                d7_lag = d7["Ascendant"]
                # Aries=0 (Odd sign -> count forward +4 to 5H), Taurus=1 (Even sign -> count backward -4 to 9H)
                child1_s = (d7_lag + 4) % 12 if (d7_lag % 2 == 0) else (d7_lag - 4) % 12
                c1_lord = jme.SIGN_LORDS[child1_s]
                occ_in_c1 = [p for p in ("Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu") if d7[p] == child1_s]
                fem_votes = (1 if (child1_s % 2 == 1) else 0) + (1.5 if c1_lord in ("Moon", "Venus", "Mercury", "Saturn") else 0)
                male_votes = (1 if (child1_s % 2 == 0) else 0) + (1.5 if c1_lord in ("Sun", "Mars", "Jupiter") else 0)
                for op in occ_in_c1:
                    if op in ("Moon", "Venus", "Ketu"):
                        fem_votes += 1.2
                    elif op in ("Sun", "Mars", "Jupiter", "Rahu"):
                        male_votes += 1.2
                pred_g = "F" if fem_votes >= male_votes else "M"
                pts += 2.25 if pred_g == item["child_gender"] else -0.90

            if jme.house_from(chara["AD_sign"], lag_s) in dom_houses or jme.house_from(chara["AD_sign"], v_lag) in dom_houses:
                pts += 1.1

            for h in dom_houses:
                if ((lag_s + h - 1) % 12) in jup_reach and ((lag_s + h - 1) % 12) in sat_reach:
                    pts += 0.9
                    break

            sc = round(max(1.0, min(10.0, pts)), 2)

        elif kind == "crisis":
            # Acute 7-day window for exact accidents vs 24-day window for general illness
            win_d = 7 if item["crisis_kind"] == "vehicle_accident" else 24
            res = jme.evaluate_window(cand_profile, edt - timedelta(days=win_d // 2), win_d, 0)
            sc = min(10.0, 2.0 + res["friction"] * 13.5)
            if item["crisis_kind"] == "vehicle_accident":
                # Check D1/D16/3H/8H Mars-Rahu-Saturn involvement
                for mp in ("Mars", "Rahu", "Ketu", "Saturn"):
                    if jme.house_from(trm[mp]["sign"], lag_s) in (1, 3, 4, 6, 8, 12):
                        sc = min(10.0, sc + 0.55)
            sc = round(sc, 2)

        else:  # quiet_control
            res = jme.evaluate_window(cand_profile, edt - timedelta(days=10), 25, 0)
            sc = round(max(1.0, 9.5 - res["friction"] * 12.0), 2)

        total_sc += sc
        per_ev.append({
            "title": item["raw"].get("title") or item["category"],
            "date": edt.strftime("%Y-%m-%d" + (" %H:%M" if item["has_exact_time"] else "")),
            "type": item["parsed_tag"],
            "varga_score": sc,
        })

    return total_sc / max(1, len(per_ev)), per_ev


def _score_second_level_precision(
    dt_cand: datetime,
    rk: dict[str, Any],
    natal_planets: dict[str, Any],
    enriched_events: list[dict[str, Any]],
) -> tuple[float, list[float], list[str]]:
    """
    Stage 2 (Genuinely Second-Sensitive Scoring!):
    Evaluates quantities that ACTUALLY move every 1 to 15 seconds of birth time:
      1. `Lagna-Sphuta Vimshottari Dasha` (`MD-AD-PD` seeded from `asc_lon` — shifts ~20 days per birth minute!)
         checked against every dated event's target houses & karakas.
      2. Exact angular degree orbs (`0°..2.5°`) between event-moment transits (and exact event-hour Ascendant/Moon!)
         and candidate natal Ascendant / house cusps.
      3. Continuous `BPHS Kunda (81 * asc_lon)` degree resonance (`0.34°/sec`) + `Pranapada` trine lock.
    """
    asc_lon = rk["asc_lon"]
    lag_s = rk["asc_sign"]
    ev_micro_bonuses: list[float] = []
    ev_lagna_dashas: list[str] = []

    for item in enriched_events:
        edt = item["dt"]
        tr = item["tr"]
        l_vim = jme.eval_vimshottari_at(dt_cand, asc_lon, edt)
        ev_lagna_dashas.append(f"{l_vim['MD'][:3]}-{l_vim['AD'][:3]}-{l_vim['PD'][:3]}")

        # Target houses & natural karakas for this specific event
        if item["kind"] == "crisis":
            target_h = {1, 3, 6, 8, 12} if item["crisis_kind"] == "vehicle_accident" else {1, 6, 8, 12}
            karakas = {"Mars", "Rahu", "Ketu", "Saturn"}
        elif item["dom_key"] == "marriage_home":
            target_h = {1, 2, 4, 7, 11}
            karakas = {"Venus", "Jupiter", "Moon"}
        elif item["dom_key"] == "children":
            target_h = {1, 2, 5, 9, 11}
            karakas = {"Jupiter", "Moon", "Venus"}
        elif item["dom_key"] == "career":
            target_h = {1, 6, 10, 11} if item["career_tone"] == "mnc_modest" else {1, 2, 9, 10, 11}
            karakas = {"Saturn", "Rahu", "Mercury", "Sun"} if item["career_tone"] == "mnc_modest" else {"Sun", "Jupiter", "Mercury", "Saturn"}
        elif item["dom_key"] == "foreign_travel":
            target_h = {3, 7, 9, 12}
            karakas = {"Venus", "Rahu", "Moon", "Jupiter"}
        else:
            target_h = {1, 2, 4, 9, 11}
            karakas = {"Jupiter", "Venus", "Mercury"}

        target_lords = {jme.SIGN_LORDS[(lag_s + h - 1) % 12] for h in target_h}

        # A. Lagna-Vimshottari AD & PD exact-date alignment (shifts week-by-week per birth minute!)
        b_pts = 0.0
        for dl, wt in ((l_vim["AD"], 0.95), (l_vim["PD"], 1.35)):
            dl_h = jme.house_from(natal_planets[dl]["sign"], lag_s)
            if dl in target_lords or dl_h in target_h:
                b_pts += wt * 0.65
            if dl in karakas:
                b_pts += wt * 0.35

        # B. Exact degree-cusp orb between event transits and candidate `asc_lon` (30-deg harmonic cusps!)
        asc_deg_mod = asc_lon % 30.0
        check_bodies = ("Mars", "Rahu", "Ketu", "Saturn") if item["kind"] == "crisis" else ("Jupiter", "Venus", "Saturn", "Rahu", "Mars")
        best_orb = 30.0
        for pl in check_bodies:
            pl_deg_mod = tr[pl]["lon"] % 30.0
            diff = abs(pl_deg_mod - asc_deg_mod)
            orb = min(diff, 30.0 - diff)
            if orb < best_orb:
                best_orb = orb
        # Also if exact clock time was given (e.g. 20:00 accident or 22:10 daughter birth), check Event Ascendant/Moon degree lock!
        if item["has_exact_time"]:
            for ep in ("Ascendant", "Moon"):
                ep_mod = tr[ep]["lon"] % 30.0
                diff = abs(ep_mod - asc_deg_mod)
                orb = min(diff, 30.0 - diff)
                if orb < best_orb:
                    best_orb = orb

        if best_orb <= 2.5:
            b_pts += 1.25 * math.exp(-best_orb / 0.9)

        ev_micro_bonuses.append(round(min(3.2, b_pts), 3))

    mean_ev_micro = sum(ev_micro_bonuses) / max(1, len(ev_micro_bonuses))

    # C. Continuous Pranapada & Kunda (81 * Ascendant) degree resonance (shifts 0.34 deg EVERY SECOND!)
    pp_score = (0.75 if rk["pp_d1_trine"] else 0.0) + (0.65 if rk["pp_d9_trine"] else 0.0)
    kunda_lon = (asc_lon * 81.0) % 360.0
    moon_lon = natal_planets["Moon"]["lon"]
    # Exact trinal degree proximity (0, 120, 240 deg) between Kunda and Natal Moon!
    trine_orb = min(
        jme.ang_diff(kunda_lon, moon_lon),
        jme.ang_diff(kunda_lon, (moon_lon + 120.0) % 360.0),
        jme.ang_diff(kunda_lon, (moon_lon + 240.0) % 360.0),
    )
    kunda_cont = (0.85 if rk["kunda_trine_moon"] else 0.0) + 0.75 * math.exp(-trine_orb / 8.0)

    return mean_ev_micro + pp_score + kunda_cont, ev_micro_bonuses, ev_lagna_dashas


def _d60_sign(lon: float) -> int:
    """Classical BPHS Ch.6 Shashtiamsha (D60) sign: 0.5° (30') divisions counted from the sign itself."""
    return (int(lon // 30.0) + int((lon % 30.0) * 2.0)) % 12


def rectify_birth_time_second_by_second(
    full_name: str,
    gender: str,
    raw_dob: datetime,
    birth_place: str,
    birth_lat: float,
    birth_lon: float,
    birth_tz_offset: float,
    uncertainty_minutes: int,
    life_events: list[dict[str, str]],
    *,
    local_only: bool = False,
) -> dict[str, Any]:
    """
    4-Stage Deep Event-Semantic + Second-by-SecondSidereal Rectification Engine:
      Stage 0: AI + NLP Semantic Event Nuance Extraction (child gender, exact event hour, MNC/modest pay, accident type)
      Stage 1: Varga Regime Sweep across ±uncertainty_minutes (D1, D9, D10, D7 gender, D4, D60 at 10s resolution)
      Stage 2: 1-Second Granular Sweep evaluating Lagna-Sphuta Vimshottari PD/AD + Exact Cusp Orbs + Continuous Kunda (81x)
      Stage 3: Side-by-side Recorded vs. Rectified per-event mathematical proof generation
    """
    unc_sec = max(60, min(3600, int(uncertainty_minutes) * 60))
    enriched = _enrich_events_with_nuance(
        life_events, birth_lat, birth_lon, birth_tz_offset, local_only=local_only
    )

    coarse_step = 10  # Captures every D60 (~120s), D10 (~720s), D7 (~510s), D9 (~800s), and D1 cusp!

    with _SWE_LOCK:
        # Compute base planetary positions (slow/medium planets barely move in ±30m; Moon moves slightly, Ascendant moves fast)
        base_jd = jme.dt_to_jd(raw_dob, birth_tz_offset)
        base_natal = jme.calc_positions(base_jd, birth_lat, birth_lon)

        # Stage 1: Group into distinct (D1, D9, D10, D7, D4, D60) Varga cells
        regimes: dict[tuple[int, ...], list[int]] = {}
        for off in range(-unc_sec, unc_sec + 1, coarse_step):
            dt_c = raw_dob + timedelta(seconds=off)
            jd = jme.dt_to_jd(dt_c, birth_tz_offset)
            pos = jme.calc_positions(jd, birth_lat, birth_lon)
            asc_lon = pos["Ascendant"]["lon"]
            key = (
                int(asc_lon // 30) % 12,
                jme.varga_sign(asc_lon, "D9"),
                jme.varga_sign(asc_lon, "D10"),
                jme.varga_sign(asc_lon, "D7"),
                jme.varga_sign(asc_lon, "D4"),
                _d60_sign(asc_lon),
            )
            regimes.setdefault(key, []).append(off)

        regime_scores: dict[tuple[int, ...], tuple[float, list[dict[str, Any]]]] = {}
        for key, offsets in regimes.items():
            mid_off = offsets[len(offsets) // 2]
            cand_prof = {
                "name": full_name,
                "dob": raw_dob + timedelta(seconds=mid_off),
                "tz": birth_tz_offset,
                "lat": birth_lat,
                "lon": birth_lon,
                "place": birth_place,
                "gender": gender,
            }
            ev_fit, ev_details = _score_varga_and_nuance(cand_prof, enriched)
            regime_scores[key] = (ev_fit, ev_details)

        ranked_regimes = sorted(regime_scores.items(), key=lambda kv: kv[1][0], reverse=True)
        # Keep top 4 Varga cells (plus the recorded-time cell for honest head-to-head comparison!)
        rec_asc = base_natal["Ascendant"]["lon"]
        rec_vkey = (
            int(rec_asc // 30) % 12,
            jme.varga_sign(rec_asc, "D9"),
            jme.varga_sign(rec_asc, "D10"),
            jme.varga_sign(rec_asc, "D7"),
            jme.varga_sign(rec_asc, "D4"),
            _d60_sign(rec_asc),
        )
        top_keys = {rk[0] for rk in ranked_regimes[:4]} | {rec_vkey}

        # Stage 2: True 1-Second Granular Sweep
        fine_step = 1
        best_overall = None
        best_score = -1e9
        recorded_tuple = None
        seconds_swept = 0

        offsets_to_check = range(-unc_sec, unc_sec + 1, fine_step) if enriched else [0]
        for off in offsets_to_check:
            dt_f = raw_dob + timedelta(seconds=off)
            rk = jps.compute_pranapada_and_kunda(dt_f, birth_tz_offset, birth_lat, birth_lon)
            asc_lon = rk["asc_lon"]
            vkey = (
                rk["asc_sign"],
                rk["d9_sign"],
                rk["d10_sign"],
                rk["d7_sign"],
                jme.varga_sign(asc_lon, "D4"),
                _d60_sign(asc_lon),
            )
            if off != 0 and vkey not in top_keys and len(regimes) > 4:
                continue

            seconds_swept += 1
            if vkey not in regime_scores:
                continue
            ev_fit, ev_details = regime_scores[vkey]
            sec_prec, ev_bonuses, ev_ldashas = _score_second_level_precision(dt_f, rk, base_natal, enriched)

            # Tiny tie-breaker only (0.06 max across full window — NEVER overrides real event/astronomical signal!)
            tie_prior = 0.06 * (abs(off) / float(unc_sec))
            combined = (ev_fit * 1.55) + (sec_prec * 1.25) - tie_prior

            cand_pack = (off, dt_f, rk, vkey, ev_fit, ev_details, sec_prec, ev_bonuses, ev_ldashas, combined)
            if off == 0:
                recorded_tuple = cand_pack
            if combined > best_score:
                best_score = combined
                best_overall = cand_pack

        assert best_overall is not None
        win_off, win_dt, win_rk, win_vkey, win_ev_fit, win_ev_details, win_sec_p, win_bonuses, win_ldashas, win_comb = best_overall
        rec_comb = recorded_tuple[-1] if recorded_tuple else win_comb
        rec_bonuses = recorded_tuple[7] if recorded_tuple else win_bonuses
        rec_ev_details = recorded_tuple[5] if recorded_tuple else win_ev_details

        # Merge per-event Recorded vs Rectified fit scores + Lagna-Vimshottari proof!
        detailed_matches: list[dict[str, Any]] = []
        for idx_e, d_item in enumerate(win_ev_details):
            w_sc = min(10.0, round(d_item["varga_score"] + (win_bonuses[idx_e] if idx_e < len(win_bonuses) else 0.0) * 0.65, 2))
            r_base = rec_ev_details[idx_e]["varga_score"] if idx_e < len(rec_ev_details) else d_item["varga_score"]
            r_sc = min(10.0, round(r_base + (rec_bonuses[idx_e] if idx_e < len(rec_bonuses) else 0.0) * 0.65, 2))
            detailed_matches.append({
                "title": d_item["title"],
                "date": d_item["date"],
                "type": d_item["type"],
                "recorded_fit": r_sc,
                "fit_score": w_sc,
                "lagna_dasha": win_ldashas[idx_e] if idx_e < len(win_ldashas) else "",
            })

        mean_final_ev = round(sum(x["fit_score"] for x in detailed_matches) / max(1, len(detailed_matches)), 2) if detailed_matches else round(win_ev_fit, 2)
        mean_rec_ev = round(sum(x["recorded_fit"] for x in detailed_matches) / max(1, len(detailed_matches)), 2) if detailed_matches else round(win_ev_fit, 2)

        deg_in_sign = win_rk["asc_lon"] % 30.0
        shadow_dob_iso: str | None = None
        cusp_note = ""
        if deg_in_sign > 29.75:
            shadow_dt = win_dt + timedelta(seconds=75)
            shadow_dob_iso = shadow_dt.isoformat()
            nxt_sign = jme.SIGNS[(win_rk["asc_sign"] + 1) % 12]
            cusp_note = f"Ascendant sits on the late {jme.SIGNS[win_rk['asc_sign']]} boundary ({deg_in_sign:.2f}°); {nxt_sign} cusp shadow stored."
        elif deg_in_sign < 0.25:
            shadow_dt = win_dt - timedelta(seconds=75)
            shadow_dob_iso = shadow_dt.isoformat()
            prev_sign = jme.SIGNS[(win_rk["asc_sign"] - 1) % 12]
            cusp_note = f"Ascendant sits on the early {jme.SIGNS[win_rk['asc_sign']]} boundary ({deg_in_sign:.2f}°); {prev_sign} cusp shadow stored."

        final_prof = {
            "name": full_name,
            "dob": win_dt,
            "tz": birth_tz_offset,
            "lat": birth_lat,
            "lon": birth_lon,
            "place": birth_place,
            "gender": gender,
        }
        jme.baseline_series(final_prof, 0)

        raw_conf = (
            60.0
            + (9.0 if win_rk["pp_d1_trine"] else 0.0)
            + (7.0 if win_rk["pp_d9_trine"] else 0.0)
            + (9.0 if win_rk["kunda_trine_moon"] else 0.0)
            + min(13.5, len(detailed_matches) * 2.7)
        )
        confidence = round(min(98.8, raw_conf), 1)

        report = {
            "recorded_dob": raw_dob.strftime("%Y-%m-%d %H:%M:%S"),
            "rectified_dob": win_dt.strftime("%Y-%m-%d %H:%M:%S"),
            "shift_seconds": int(win_off),
            "shift_human": f"{'+' if win_off >= 0 else ''}{win_off} seconds",
            "seconds_evaluated": seconds_swept,
            "varga_regimes_tested": len(regimes),
            "recorded_alignment_10": mean_rec_ev if detailed_matches else None,
            "event_alignment_score_10": mean_final_ev if detailed_matches else None,
            "context_only": [e for e in life_events if e["category"] == "other"],
            "lagna": f"{jme.SIGNS[win_rk['asc_sign']]} {jme.fmt_deg(win_rk['asc_lon']).split()[1]}",
            "d9_navamsha_lagna": jme.SIGNS[win_rk["d9_sign"]],
            "d10_dashamsha_lagna": jme.SIGNS[win_rk["d10_sign"]],
            "d7_saptamsha_lagna": jme.SIGNS[win_rk["d7_sign"]],
            "pranapada_d1_trine": bool(win_rk["pp_d1_trine"]),
            "pranapada_d9_trine": bool(win_rk["pp_d9_trine"]),
            "kunda_moon_trine": bool(win_rk["kunda_trine_moon"]),
            "kunda_nakshatra": win_rk["kunda_nak"],
            "event_matches": detailed_matches,
            "cusp_note": cusp_note,
            "confidence_pct": confidence,
        }

        charter_text, natal_summary = generate_dynamic_natal_charter(final_prof, report)
        return {
            "rectified_dob_iso": win_dt.isoformat(),
            "shadow_dob_iso": shadow_dob_iso,
            "confidence": confidence,
            "report": report,
            "natal_charter_text": charter_text,
            "natal_summary": natal_summary,
        }


def generate_dynamic_natal_charter(profile: dict[str, Any], rect_report: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """
    Generate a 100% Swiss-Ephemeris-computed Natal Charter (~650 tokens) for ANY user.
    ZERO LLM involvement -> 0% chance of natal chart hallucination!
    """
    bjd = jme.dt_to_jd(profile["dob"], profile["tz"])
    natal = jme.calc_positions(bjd, profile["lat"], profile["lon"])
    vargas = jme.compute_all_vargas(natal)
    sp = jme.compute_special_points(natal)
    shad = jps.compute_shadbala_and_chalit(profile)
    lag_s = natal["Ascendant"]["sign"]
    moon_lon = natal["Moon"]["lon"]
    moon_nak_idx = int(moon_lon // (360.0 / 27.0)) % 27
    moon_pada = int((moon_lon % (360.0 / 27.0)) // (360.0 / 108.0)) + 1

    # Chara Atmakaraka (highest degree inside sign among 7 planets)
    seven = ("Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn")
    ak_planet = max(seven, key=lambda p: natal[p]["lon"] % 30.0)

    planet_lines: list[str] = []
    planet_summary: dict[str, Any] = {}
    for p in ("Ascendant", "Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu"):
        s_idx = natal[p]["sign"]
        h_num = jme.house_from(s_idx, lag_s)
        n_idx = int(natal[p]["lon"] // (360.0 / 27.0)) % 27
        pada = int((natal[p]["lon"] % (360.0 / 27.0)) // (360.0 / 108.0)) + 1
        dig = natal[p].get("dignity", "")
        d9_s = jme.SIGNS[vargas["D9"][p]]
        tag = f" [{dig}]" if dig and dig != "Neutral" else ""
        ak_tag = " [Atmakaraka]" if p == ak_planet else ""
        planet_lines.append(
            f"  - {p:9s}: {jme.fmt_deg(natal[p]['lon'])} ({NAKS_27[n_idx][0]}-{pada}, {h_num}H, D9={d9_s}){tag}{ak_tag}"
        )
        planet_summary[p] = {
            "sign": jme.SIGNS[s_idx],
            "degree": round(natal[p]["lon"] % 30.0, 2),
            "house": h_num,
            "nakshatra": f"{NAKS_27[n_idx][0]}-{pada}",
            "d9": d9_s,
            "dignity": dig,
        }

    # Functional natures
    func_natures = []
    for pl in ("Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn"):
        _, lab = jme.functional_nature(pl, lag_s, natal)
        pct_req = shad["shadbala"][pl]["ratio_pct"]
        func_natures.append(f"{pl}: {lab} (Shadbala {pct_req:.0f}%)")

    charter = (
        f"=== NATAL CHART FOR {profile['name'].upper()} (LAHIRI SIDEREAL) ===\n"
        f"- Working time: {profile['dob'].strftime('%d %b %Y, %H:%M:%S')} (shift: {rect_report['shift_human']}; estimate, not verified)\n"
        f"- Birth Place: {profile['place']} ({profile['lat']:.2f}, {profile['lon']:.2f}, UTC{profile['tz']:+.2f})\n"
        f"- Lagna: {jme.SIGNS[lag_s]} | Janma Rashi: {jme.SIGNS[natal['Moon']['sign']]} ({NAKS_27[moon_nak_idx][0]}-{moon_pada}) | Atmakaraka: {ak_planet}\n"
        f"- Key Vargas: D9 Lagna={rect_report['d9_navamsha_lagna']}, D10 Career Lagna={rect_report['d10_dashamsha_lagna']}, D7 Lagna={rect_report['d7_saptamsha_lagna']}\n"
        + (f"- Cusp Boundary Note: {rect_report['cusp_note']}\n" if rect_report.get("cusp_note") else "")
        + "Natal Placements:\n"
        + "\n".join(planet_lines)
        + "\nFunctional Lordship & Shadbala Strength:\n  "
        + " | ".join(func_natures)
    )

    summary_obj = {
        "lagna_sign": jme.SIGNS[lag_s],
        "moon_sign": jme.SIGNS[natal["Moon"]["sign"]],
        "moon_nakshatra": f"{NAKS_27[moon_nak_idx][0]}-{moon_pada}",
        "atmakaraka": ak_planet,
        "d9_lagna": rect_report["d9_navamsha_lagna"],
        "d10_lagna": rect_report["d10_dashamsha_lagna"],
        "planets": planet_summary,
    }
    return charter, summary_obj


def compute_generalized_ephemeris(
    profile: dict[str, Any],
    current_lat: float,
    current_lon: float,
    current_tz: float,
    start_dt: datetime,
    days: int = 5,
) -> str:
    """
    Generalized multi-user replacement for `vedic_ephemeris.py`:
    Computes daily Moon Nakshatra, personalized Tara Bala from THIS user's natal Moon,
    active Vimshottari MD-AD-PD, and local Rahu Kaal for THIS user's current city!
    """
    bjd = jme.dt_to_jd(profile["dob"], profile["tz"])
    natal = jme.calc_positions(bjd, profile["lat"], profile["lon"])
    nat_moon_nak = int(natal["Moon"]["lon"] // (360.0 / 27.0)) % 27
    lag_s = natal["Ascendant"]["sign"]
    moon_s = natal["Moon"]["sign"]

    # Rahu Kaal 8th-part index by Python weekday (Mon=0..Sun=6): Mon=2, Tue=7, Wed=5, Thu=6, Fri=4, Sat=3, Sun=8 (1-based)
    rk_slot = {0: 2, 1: 7, 2: 5, 3: 6, 4: 4, 5: 3, 6: 8}

    lines = [
        f"PERSONALIZED SIDEREAL EPHEMERIS & TARA BALA | {profile['name']} | {start_dt:%Y-%m-%d} ({days}d)",
        "-" * 96,
    ]
    for i in range(max(1, min(30, days))):
        d_cur = start_dt + timedelta(days=i)
        noon_dt = d_cur.replace(hour=12, minute=0, second=0)
        jd_noon = jme.dt_to_jd(noon_dt, current_tz)
        tr = jme.calc_positions(jd_noon, current_lat, current_lon)

        m_lon = tr["Moon"]["lon"]
        m_nak = int(m_lon // (360.0 / 27.0)) % 27
        tara = TARA_LABELS[((m_nak - nat_moon_nak) % 27) % 9]
        h_lag = jme.house_from(tr["Moon"]["sign"], lag_s)
        h_moo = jme.house_from(tr["Moon"]["sign"], moon_s)

        # Local sunrise/sunset Rahu Kaal for user's current city
        sr_jd, ss_jd = sun_times(jd_noon, current_lat, current_lon)
        day_len = max(0.35, ss_jd - sr_jd)
        seg = day_len / 8.0
        idx8 = rk_slot[d_cur.weekday()] - 1
        rk_start_hr = ((sr_jd + idx8 * seg - jme.dt_to_jd(d_cur.replace(hour=0, minute=0), current_tz)) * 24.0) % 24.0
        rk_end_hr = rk_start_hr + seg * 24.0

        def _fh(h_val: float) -> str:
            hh = int(h_val) % 24
            mm = int(round((h_val - int(h_val)) * 60)) % 60
            return f"{hh:02d}:{mm:02d}"

        vm = jme.eval_vimshottari_at(profile["dob"], natal["Moon"]["lon"], noon_dt)
        lines.append(
            f"{d_cur:%a %Y-%m-%d} | Moon {jme.SIGNS[tr['Moon']['sign']][:3]} ({NAKS_27[m_nak][0]}) "
            f"[{h_lag}H Lagna / {h_moo}H Moon] | Tara: {tara} | Local Rahu Kaal: {_fh(rk_start_hr)}-{_fh(rk_end_hr)} "
            f"| Dasha: {vm['MD']}-{vm['AD']}-{vm['PD']}"
        )
    return "\n".join(lines)


_FAVORABLE_LAUNCH_NAKS = frozenset({
    "Ashwini", "Rohini", "Mrigashira", "Punarvasu", "Pushya",
    "U.Phalguni", "Hasta", "Chitra", "Swati", "Anuradha",
    "U.Ashadha", "Shravana", "Dhanishta", "U.Bhadrapada", "Revati",
})


def compute_auspicious_window_scan(
    row: dict[str, Any],
    start_dt: datetime,
    end_dt: datetime,
    domain: str = "career",
) -> str:
    """
    Deterministic Multi-Month Auspicious Date, Bhagya (9H/10H/11H) & Muhurta Peak Scanner.
    Evaluates EVERY day across [start_dt .. end_dt] (up to 210 days) using Swiss Ephemeris:
      - 15-day Domain Gain/Risk (`D10`/`D4`/`D9` + Double Transit + Indu Lagna)
      - 9H Bhagya / 10H Karma / 11H Labha lord & Jupiter/Venus transit activation
      - Daily Nakshatra quality, personalized Tara Bala, Chandra Bala (avoiding 8H/12H),
        Tithi (avoiding Rikta 4/9/14 & Amavasya), Vishti Bhadra, Gandanta & Eclipse shadows
      - Exact `compute_micro_pulse` AM/Mid/Eve curve + Local Abhijit Muhurta & Rahu Kaal
        for the top candidate dates across the full multi-month window.
    """
    prof = build_engine_profile(row)
    cur_lat = float(row["current_lat"])
    cur_lon = float(row["current_lon"])
    cur_tz = float(row["current_tz_offset"])

    span_days = max(7, min(210, (end_dt - start_dt).days + 1))
    dom_key = domain if domain in jps.DOMAIN_SPECS else "career"
    rk_slot = {0: 2, 1: 7, 2: 5, 3: 6, 4: 4, 5: 3, 6: 8}

    def _fh(hv: float) -> str:
        hh = int(hv) % 24
        mm = int(round((hv - int(hv)) * 60)) % 60
        return f"{hh:02d}:{mm:02d}"

    with _SWE_LOCK:
        bjd = jme.dt_to_jd(prof["dob"], prof["tz"])
        natal = jme.calc_positions(bjd, prof["lat"], prof["lon"])
        lag_s = natal["Ascendant"]["sign"]
        moon_s = natal["Moon"]["sign"]
        nat_nak = int(natal["Moon"]["lon"] // (360.0 / 27.0)) % 27
        bhagya_sign = (lag_s + 8) % 12
        karma_sign = (lag_s + 9) % 12
        labha_sign = (lag_s + 10) % 12

        # Pre-collect eclipses across the whole span
        mid_jd = jme.dt_to_jd(start_dt + timedelta(days=span_days / 2.0), cur_tz)
        eclipses = jme.find_nearby_eclipses(mid_jd, window_days=max(20.0, span_days / 2.0 + 4.0))

        # Cache 15-day macro domain blocks across the span
        block_cache: dict[int, dict[str, Any]] = {}
        for b_off in range(0, span_days, 15):
            b_dt = start_dt + timedelta(days=b_off)
            dom_eval = jps.evaluate_domains_at(prof, b_dt, 15)
            block_cache[b_off // 15] = dom_eval.get(dom_key) or dom_eval["career"]

        prelim: list[dict[str, Any]] = []
        month_buckets: dict[str, list[dict[str, Any]]] = {}

        for off in range(span_days):
            d_cur = start_dt + timedelta(days=off)
            noon_dt = d_cur.replace(hour=12, minute=0, second=0)
            jd_noon = jme.dt_to_jd(noon_dt, cur_tz)
            tr = jme.calc_positions(jd_noon, cur_lat, cur_lon)

            blk = block_cache[min(off // 15, max(block_cache))]
            dom_gain = float(blk["gain"])
            dom_risk = float(blk["risk"])

            m_lon = tr["Moon"]["lon"]
            s_lon = tr["Sun"]["lon"]
            m_sign = tr["Moon"]["sign"]
            nak_i = int(m_lon // (360.0 / 27.0)) % 27
            nak_name = NAKS_27[nak_i][0]
            tara_i = ((nak_i - nat_nak) % 27) % 9
            tara_lbl = TARA_LABELS[tara_i].split("(")[0].strip()

            h_lag = jme.house_from(m_sign, lag_s)
            h_moo = jme.house_from(m_sign, moon_s)

            # Tithi (1..30) & Karana (Vishti Bhadra check)
            elong = (m_lon - s_lon) % 360.0
            tithi_num = int(elong // 12.0) + 1  # 1..15 Shukla, 16..30 Krishna
            paksha_tithi = ((tithi_num - 1) % 15) + 1
            half_tithi = int(elong // 6.0)
            is_bhadra = half_tithi in (7, 14, 21, 28, 35, 42, 49, 56)

            # Gandanta & Eclipse proximity
            in_gandanta = any(
                (m_sign == gs and (m_lon % 30.0) >= 26.67) or (m_sign == (gs + 1) % 12 and (m_lon % 30.0) <= 3.33)
                for gs in (3, 7, 11)
            )
            near_eclipse = any(abs((ec["dt"].date() - d_cur.date()).days) <= 2 for ec in eclipses)

            # Bhagya (9H) + Karma (10H) + Labha (11H) transit boost
            jup_reach = {tr["Jupiter"]["sign"]} | jme.parashari_aspects("Jupiter", tr["Jupiter"]["sign"])
            ven_reach = {tr["Venus"]["sign"]} | {((tr["Venus"]["sign"] + 6) % 12)}
            bhagya_bonus = 0.0
            if bhagya_sign in jup_reach or tr["Jupiter"]["sign"] == lag_s:
                bhagya_bonus += 5.5
            if karma_sign in jup_reach or labha_sign in jup_reach:
                bhagya_bonus += 4.5
            if tr["Venus"]["sign"] in (bhagya_sign, karma_sign, labha_sign, lag_s) or bhagya_sign in ven_reach:
                bhagya_bonus += 3.5
            if tr["Mercury"]["speed"] < 0:
                bhagya_bonus -= 3.0  # Mercury Rx mild caution for Play Store / contract rollout

            # Muhurta preliminary score (0..100)
            pre = 40.0 + dom_gain * 3.4 - dom_risk * 1.8 + bhagya_bonus
            if tara_i in (1, 3, 5, 7, 8):  # Sampat, Kshema, Sadhana, Mitra, Parama Mitra
                pre += 11.0 if tara_i in (1, 5, 8) else 8.0
            elif tara_i in (2, 4, 6):  # Vipat, Pratyak, Naidhana
                pre -= 16.0

            if nak_name in _FAVORABLE_LAUNCH_NAKS:
                pre += 6.5
            if h_lag in (1, 2, 3, 5, 9, 10, 11):
                pre += 6.0 if h_lag in (1, 5, 9, 10, 11) else 3.0
            elif h_lag in (8, 12):
                pre -= 14.0
            if h_moo == 8:
                pre -= 12.0

            if tithi_num <= 13 and paksha_tithi not in (4, 9, 14):  # Waxing non-Rikta
                pre += 4.5
            elif tithi_num in (29, 30) or paksha_tithi in (4, 9, 14):
                pre -= 8.0

            if is_bhadra:
                pre -= 11.0
            if in_gandanta:
                pre -= 14.0
            if near_eclipse:
                pre -= 18.0

            vm = jme.eval_vimshottari_at(prof["dob"], natal["Moon"]["lon"], noon_dt)
            item = {
                "date": d_cur,
                "pre_score": round(max(5.0, min(98.0, pre)), 1),
                "dom_gain": round(dom_gain, 1),
                "dom_risk": round(dom_risk, 1),
                "moon_sign": jme.SIGNS[m_sign][:3],
                "nakshatra": nak_name,
                "h_lag": h_lag,
                "tara": tara_lbl,
                "tara_i": tara_i,
                "dasha": f"{vm['MD']}-{vm['AD']}-{vm['PD']}",
                "paksha": f"{'Shukla' if tithi_num <= 15 else 'Krishna'}-{paksha_tithi}",
                "clean_muhurta": not (is_bhadra or in_gandanta or near_eclipse or h_lag in (8, 12) or h_moo == 8 or tara_i in (2, 4, 6)),
            }
            prelim.append(item)
            month_buckets.setdefault(d_cur.strftime("%Y-%m"), []).append(item)

        # Pick top candidates overall + top 2 clean days from EACH month so every month in the 3-6m window is represented!
        shortlist_dates: dict[str, dict[str, Any]] = {}
        for m_key, m_items in month_buckets.items():
            ranked_m = sorted(m_items, key=lambda x: (x["clean_muhurta"], x["pre_score"]), reverse=True)
            for top_m in ranked_m[:3]:
                shortlist_dates[top_m["date"].strftime("%Y-%m-%d")] = top_m
        for top_all in sorted(prelim, key=lambda x: (x["clean_muhurta"], x["pre_score"]), reverse=True)[:14]:
            shortlist_dates[top_all["date"].strftime("%Y-%m-%d")] = top_all

        # Refine shortlisted days with exact 2-Axis Micro-Pulse + Local Abhijit & Rahu Kaal!
        refined: list[dict[str, Any]] = []
        for iso_k, cand in shortlist_dates.items():
            d_c = cand["date"]
            mp = jps.compute_micro_pulse(prof, d_c, 1)[0]
            am_s, mid_s, eve_s = mp["slices"]
            jd_n = jme.dt_to_jd(d_c.replace(hour=12), cur_tz)
            sr_j, ss_j = sun_times(jd_n, cur_lat, cur_lon)
            day_len = max(0.35, ss_j - sr_j)
            seg = day_len / 8.0
            idx8 = rk_slot[d_c.weekday()] - 1
            base_jd0 = jme.dt_to_jd(d_c.replace(hour=0, minute=0), cur_tz)
            rk_s = ((sr_j + idx8 * seg - base_jd0) * 24.0) % 24.0
            rk_e = rk_s + seg * 24.0

            # Local solar midday Abhijit Muhurta (~48 mins centered at local apparent noon, skipped Wednesdays per tradition)
            mid_hr = (((sr_j + ss_j) * 0.5 - base_jd0) * 24.0) % 24.0
            abhi_s, abhi_e = mid_hr - 0.4, mid_hr + 0.4
            abhi_overlaps_rk = not (abhi_e <= rk_s or abhi_s >= rk_e) or d_c.weekday() == 2

            if not abhi_overlaps_rk and mid_s >= am_s - 6:
                best_slot = f"Abhijit {_fh(abhi_s)}–{_fh(abhi_e)} (Mid {mid_s})"
            elif am_s >= mid_s and am_s >= eve_s:
                best_slot = f"Morning 09:15–11:15 (AM {am_s})" if not (9.25 < rk_e and 11.25 > rk_s) else f"Early AM 07:30–09:00 (AM {am_s})"
            elif mid_s >= eve_s:
                best_slot = f"Post-Noon {_fh(rk_e + 0.15)}–{_fh(rk_e + 1.65)} (Mid {mid_s})"
            else:
                best_slot = f"Evening 17:30–19:15 (Eve {eve_s})"

            final_launch_score = int(round(min(98.0, max(12.0, cand["pre_score"] * 0.58 + mp["day_score"] * 0.42))))
            cand["pulse_score"] = int(mp["day_score"])
            cand["slices"] = [am_s, mid_s, eve_s]
            cand["rahu_kaal"] = f"{_fh(rk_s)}–{_fh(rk_e)}"
            cand["best_slot"] = best_slot
            cand["launch_score"] = final_launch_score
            refined.append(cand)

        refined_by_iso = {r["date"].strftime("%Y-%m-%d"): r for r in refined}
        top_overall = sorted(refined, key=lambda x: (x["clean_muhurta"], x["launch_score"], x["pulse_score"]), reverse=True)[:10]

    lines = [
        f"MULTI-MONTH AUSPICIOUS WINDOW & BHAGYA MUHURTA SCAN | {prof['name']} | {start_dt:%Y-%m-%d} -> {end_dt:%Y-%m-%d} ({span_days}d | focus={dom_key})",
        "=" * 108,
        "1. MONTH-BY-MONTH MACRO & BHAGYA OVERVIEW:",
    ]
    for m_key, m_items in month_buckets.items():
        avg_g = sum(x["dom_gain"] for x in m_items) / len(m_items)
        avg_r = sum(x["dom_risk"] for x in m_items) / len(m_items)
        m_ref = [refined_by_iso[x["date"].strftime("%Y-%m-%d")] for x in m_items if x["date"].strftime("%Y-%m-%d") in refined_by_iso]
        best_m = max(m_ref, key=lambda x: (x["clean_muhurta"], x["launch_score"])) if m_ref else max(m_items, key=lambda x: x["pre_score"])
        b_sc = best_m.get("launch_score", int(best_m["pre_score"]))
        lines.append(
            f"  • {m_key} | Avg {dom_key.title()} Support {avg_g:.1f}/10 vs Pressure {avg_r:.1f}/10 "
            f"| Active Dasha: {m_items[len(m_items)//2]['dasha']} "
            f"| Month Peak: {best_m['date']:%a %d %b %Y} (Muhurta {b_sc}/100, {best_m['nakshatra']}, {best_m['tara']})"
        )

    lines.append("\n2. TOP 10 AUSPICIOUS LAUNCH / INITIATION DATES ACROSS FULL WINDOW:")
    lines.append("Rank | Date           | Muhurta | Pulse (AM/Mid/Eve) | Moon & Natal H | Tara Bala       | Best Local Slot              | Avoid Rahu Kaal | Dasha")
    lines.append("-" * 145)
    for rk_i, it in enumerate(top_overall, 1):
        sl_s = f"{it['slices'][0]}/{it['slices'][1]}/{it['slices'][2]}"
        lines.append(
            f" #{rk_i:<2d} | {it['date']:%a %Y-%m-%d} | {it['launch_score']:3d}/100 | "
            f"{it['pulse_score']:2d}/100 ({sl_s:8s}) | {it['moon_sign']} {it['nakshatra']:<11s} {it['h_lag']:2d}H | "
            f"{it['tara']:<15s} | {it['best_slot']:<28s} | {it['rahu_kaal']}     | {it['dasha']}"
        )
    return "\n".join(lines)


def run_user_astro_tool(row: dict[str, Any], tool_name: str, args: dict[str, Any]) -> str:
    """Execute any Swiss Ephemeris diagnostic tool dynamically for `row`'s rectified chart."""
    prof = build_engine_profile(row, use_shadow=bool(args.get("use_shadow", False)))
    cur_lat = float(row["current_lat"])
    cur_lon = float(row["current_lon"])
    cur_tz = float(row["current_tz_offset"])

    def _cap(fn, *a, **kw) -> str:
        buf = io.StringIO()
        with _SWE_LOCK, contextlib.redirect_stdout(buf):
            fn(*a, **kw)
        return buf.getvalue().strip()

    if tool_name == "micro_pulse":
        dt = datetime.strptime(args["date"], "%Y-%m-%d")
        days = max(1, min(30, int(args.get("days") or 3)))
        report = _cap(jps.print_micro_report, living_profile(row, dt), dt, days)
        # The engine's daily table assumes fixed Delhi-area cities, so use this user's city.
        with _SWE_LOCK:
            local = compute_generalized_ephemeris(prof, cur_lat, cur_lon, cur_tz, dt, days)
        hours = iter(re.findall(r"Local Rahu Kaal: ([\d:]+-[\d:]+)", local))
        return re.sub(r"(?<=\| )\d{2}:\d{2}-\d{2}:\d{2}(?=\s*\|)", lambda m: next(hours, m[0]), report)

    if tool_name == "ephemeris":
        dt = datetime.strptime(args["date"], "%Y-%m-%d")
        days = max(1, min(35, int(args.get("days") or 3)))
        with _SWE_LOCK:
            return compute_generalized_ephemeris(prof, cur_lat, cur_lon, cur_tz, dt, days)

    if tool_name == "live_prashna":
        now_loc = user_now_local(row)

        def _p():
            pr = jps.evaluate_prashna(prof, now_loc, lat=cur_lat, lon_geo=cur_lon, tz=cur_tz)
            print(f"PRASHNA KUNDALI | {prof['name']} | {now_loc:%d %b %Y %H:%M} ({row['current_city']})")
            print(f"Prashna Lagna: {jme.fmt_deg(pr['prashna']['Ascendant']['lon'])} (Lord: {pr['lagna_lord']}) | {pr['stage']}")
            print(f"Natal Link: Natal {pr['rising_in_natal_lagna']}H (Lagna) & {pr['rising_in_natal_moon']}H (Moon) rising")
            print(f"Prashna Moon: {jme.fmt_deg(pr['prashna']['Moon']['lon'])} | Tara: {pr['tara_from_janma']}")
            print(f"Kendra/Trikona Support: {', '.join(pr['kendra_trikona_benefics']) or 'None'}")
            print(f"Pressure (1/4/7/8/12): {', '.join(pr['kendra_8_12_malefics']) or 'None'}")
            print(f"Moon Applying: {', '.join(pr['moon_applying']) or 'Clean onward path'}")

        return _cap(_p)

    if tool_name == "meso_cluster":
        dt = datetime.strptime(args["date"], "%Y-%m-%d")
        days = max(10, min(90, int(args.get("days") or 35)))
        return _cap(jps.print_meso_report, prof, dt, days)

    if tool_name == "drekkana_scan":
        dt = datetime.strptime(args["date"], "%Y-%m-%d")
        days = max(1, min(60, int(args.get("days") or 7)))
        return _cap(jps.print_drekkana_report, prof, dt, days)

    if tool_name == "domain_scan":
        s_dt = datetime.strptime(args["start_date"], "%Y-%m-%d")
        e_dt = datetime.strptime(args["end_date"], "%Y-%m-%d")
        step = max(5, min(60, int(args.get("step") or 20)))
        dom = args.get("domain") or "all"
        return _cap(jps.print_domain_scan, prof, s_dt, e_dt, step, dom)

    if tool_name == "find_best_dates":
        s_dt = datetime.strptime(args["start_date"], "%Y-%m-%d")
        e_dt = datetime.strptime(args["end_date"], "%Y-%m-%d")
        dom = args.get("domain") or "career"
        return compute_auspicious_window_scan(row, s_dt, e_dt, domain=dom)

    if tool_name == "macro_scan":
        s_dt = datetime.strptime(args["start_date"], "%Y-%m-%d")
        e_dt = datetime.strptime(args["end_date"], "%Y-%m-%d")
        step = max(10, min(60, int(args.get("step") or 30)))

        def _mscan():
            print(f"MACRO TIMELINE SCAN | {prof['name']} | {s_dt:%Y-%m-%d} -> {e_dt:%Y-%m-%d}")
            cur = s_dt
            while cur <= e_dt:
                r = jme.evaluate_window(prof, cur, 30)
                pct = jme.window_percentile(r)
                sc10 = jme.computed_score_10(pct)
                vm = r["dashas"]["moon_vim"]
                print(f"{cur:%Y-%m-%d} | {vm['MD']}-{vm['AD']}-{vm['PD']} | Score {sc10:4.1f}/10 (pct {pct:3.0f}) | {jme.tier_label(pct)}")
                cur += timedelta(days=step)

        return _cap(_mscan)

    if tool_name == "varshaphala":
        yr = int(args.get("year") or user_now_local(row).year)
        return _cap(jps.print_varshaphala_report, prof, yr)

    if tool_name == "shadbala":
        return _cap(jps.print_shadbala_chalit_report, prof)

    if tool_name == "ayurdaya_scan":
        s_yr = int(args.get("start_year") or user_now_local(row).year)
        e_yr = int(args.get("end_year") or (s_yr + 3))

        def _ayur():
            jme.PROFILES["_dyn_user"] = prof
            try:
                jme.run_ayurdaya_report("_dyn_user", s_yr, e_yr)
            finally:
                jme.PROFILES.pop("_dyn_user", None)

        return _cap(_ayur)

    return f"Unknown tool: {tool_name}"


# ============================================================================
# INNER CIRCLE / ORBIT: MULTI-PERSON NAKSHATRA, SPARK & FAMILY VITALITY ENGINE
# ============================================================================

# Classical Nadi (0=Adi/Vata, 1=Madhya/Pitta, 2=Antya/Kapha) across 27 Nakshatras
_NAK_NADI = [0, 1, 2, 2, 1, 0, 0, 1, 2] * 3
# Classical Gana (0=Deva, 1=Manushya, 2=Rakshasa) across 27 Nakshatras
_NAK_GANA = [
    0, 1, 2, 1, 0, 1, 0, 0, 2,
    2, 1, 1, 0, 2, 0, 2, 0, 2,
    2, 1, 1, 0, 2, 2, 1, 1, 0,
]


def compute_contact_chart_and_spark(
    user_row: dict[str, Any],
    name: str,
    relationship: str,
    gender: str,
    dob: datetime,
    time_known: bool,
    birth_place: str,
    birth_lat: float,
    birth_lon: float,
    birth_tz_offset: float,
) -> dict[str, Any]:
    """
    Compute placements and a symbolic relationship index for a timed profile.
    """
    with _SWE_LOCK:
        u_prof = build_engine_profile(user_row)
        u_jd = jme.dt_to_jd(u_prof["dob"], u_prof["tz"])
        u_nat = jme.calc_positions(u_jd, u_prof["lat"], u_prof["lon"])

        if not time_known:
            raise ValueError("Use the lunar range for an untimed chart.")
        c_jd = jme.dt_to_jd(dob, birth_tz_offset)
        c_nat = jme.calc_positions(c_jd, birth_lat, birth_lon)

        c_moon_lon = c_nat["Moon"]["lon"]
        c_nak_idx = int(c_moon_lon // (360.0 / 27.0)) % 27
        c_pada = int((c_moon_lon % (360.0 / 27.0)) // (360.0 / 108.0)) + 1
        c_moon_sign = jme.SIGNS[c_nat["Moon"]["sign"]]
        c_lagna_sign = jme.SIGNS[c_nat["Ascendant"]["sign"]] if time_known else f"{c_moon_sign} (Chandra Lagna)"

        u_moon_lon = u_nat["Moon"]["lon"]
        u_nak_idx = int(u_moon_lon // (360.0 / 27.0)) % 27

        # 1. Lunar & Nakshatra Harmonic (0..35 pts): Tara + Bhakoot + Gana + Nadi
        tara_ab = ((c_nak_idx - u_nak_idx) % 27) % 9
        tara_ba = ((u_nak_idx - c_nak_idx) % 27) % 9
        good_taras = {1, 3, 5, 7, 8}  # 0-based indices for 2-Sampat, 4-Kshema, 6-Sadhana, 8-Mitra, 9-ParamaMitra
        lunar_pts = 11.0
        lunar_pts += 5.5 if tara_ab in good_taras else 1.5
        lunar_pts += 5.5 if tara_ba in good_taras else 1.5

        moon_house_dist = jme.house_from(c_nat["Moon"]["sign"], u_nat["Moon"]["sign"])
        if moon_house_dist in (1, 3, 4, 5, 7, 9, 11):
            lunar_pts += 7.0  # Harmonious Bhakoot phase (1/7, 5/9, 3/11, 4/10)
        elif moon_house_dist in (6, 8):
            lunar_pts += 1.5  # Intense/transformative Shad-Ashtaka

        if _NAK_NADI[u_nak_idx] != _NAK_NADI[c_nak_idx]:
            lunar_pts += 6.0  # Complementary physiological polarity (Nadi Shuddhi)
        else:
            lunar_pts += 2.5

        # 2. Magnetic Chemistry / "Spark" Vector (0..35 pts): Venus-Mars, Rahu-Venus/Moon, 1/7 Polarity
        spark_pts = 14.0
        for p_a, p_b, bonus in (
            ("Venus", "Mars", 8.5),
            ("Mars", "Venus", 8.5),
            ("Venus", "Venus", 4.5),
            ("Rahu", "Venus", 4.0),
            ("Venus", "Rahu", 4.0),
        ):
            h_rel = jme.house_from(c_nat[p_b]["sign"], u_nat[p_a]["sign"])
            if h_rel in (1, 5, 7, 9):
                spark_pts += bonus * 0.65
            elif h_rel in (3, 11):
                spark_pts += bonus * 0.40
        spark_pts = min(35.0, spark_pts)

        # 3. Intellectual & Long-Term Stability Vector (0..30 pts): Mercury, Jupiter, Saturn
        stab_pts = 13.0
        for p_a, p_b, bonus in (("Mercury", "Mercury", 6.0), ("Jupiter", "Moon", 6.5), ("Moon", "Jupiter", 6.5)):
            h_rel = jme.house_from(c_nat[p_b]["sign"], u_nat[p_a]["sign"])
            if h_rel in (1, 4, 5, 7, 9, 11):
                stab_pts += bonus * 0.65
        # Penalize tight Saturn square/8th on partner's Moon slightly
        if jme.house_from(u_nat["Saturn"]["sign"], c_nat["Moon"]["sign"]) == 8:
            stab_pts -= 3.0
        stab_pts = max(8.0, min(30.0, stab_pts))

        total_resonance = round(min(98.0, max(38.0, lunar_pts + spark_pts + stab_pts)), 1)

        c_planets = {}
        for p in ("Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu"):
            n_i = int(c_nat[p]["lon"] // (360.0 / 27.0)) % 27
            pd = int((c_nat[p]["lon"] % (360.0 / 27.0)) // (360.0 / 108.0)) + 1
            c_planets[p] = {
                "sign": jme.SIGNS[c_nat[p]["sign"]],
                "degree": round(c_nat[p]["lon"] % 30.0, 2),
                "house": jme.house_from(c_nat[p]["sign"], c_nat["Ascendant"]["sign"]),
                "d9": jme.SIGNS[jme.varga_sign(c_nat[p]["lon"], "D9")],
                "nakshatra": f"{NAKS_27[n_i][0]}-{pd}",
            }

        summary = {
            "lagna_sign": c_lagna_sign,
            "divisions": {v: jme.SIGNS[jme.varga_sign(c_nat["Ascendant"]["lon"], v)]
                          for v in ("D9", "D10", "D7", "D4")},
            "moon_sign": c_moon_sign,
            "moon_nakshatra": f"{NAKS_27[c_nak_idx][0]}-{c_pada}",
            "nakshatra_lord": NAKS_27[c_nak_idx][1],
            "resonance_breakdown": {
                "overall_score_100": total_resonance,
                "emotional_lunar_sync_35": round(lunar_pts, 1),
                "magnetic_spark_35": round(spark_pts, 1),
                "mental_stability_30": round(stab_pts, 1),
                "moon_phase_axis": f"{moon_house_dist}/{(14 - moon_house_dist) if moon_house_dist > 1 else 1} Moon-to-Moon",
                "nadi_complement": _NAK_NADI[u_nak_idx] != _NAK_NADI[c_nak_idx],
                "gana_pair": f"{['Deva','Manushya','Rakshasa'][_NAK_GANA[u_nak_idx]]} × {['Deva','Manushya','Rakshasa'][_NAK_GANA[c_nak_idx]]}",
            },
            "planets": c_planets,
        }
        return {
            "lagna_sign": c_lagna_sign,
            "moon_sign": c_moon_sign,
            "moon_nakshatra": f"{NAKS_27[c_nak_idx][0]}-{c_pada}",
            "spark_score": total_resonance,
            "natal_summary": summary,
        }


def evaluate_contact_live_report(
    user_row: dict[str, Any],
    contact_row: dict[str, Any],
    start_dt: datetime,
    days: int = 14,
) -> str:
    """
    Run a complete Two-Person Synastry + Live Transit & Vitality Analysis for a saved
    Inner Circle member (`partner`, `crush`, `spouse`, `father`, `mother`, `child`, `friend`).
    """
    ns = contact_row.get("natal_summary") or {}
    analysis = ns.get("orbit") or {}
    c_dob = datetime.fromisoformat(analysis.get("working_dob_iso") or contact_row["dob_iso"])
    time_known = bool(contact_row.get("time_known", True))
    if not time_known:
        return (f"{contact_row['name']} ({contact_row['relationship']}): birth time unknown. "
                f"Possible Moon signs: {contact_row['moon_sign']}; possible lunar mansions: "
                f"{contact_row['moon_nakshatra']}. No time-specific or compatibility claims.")
    c_prof = {
        "name": contact_row["name"],
        "dob": c_dob,
        "tz": float(contact_row["birth_tz_offset"]),
        "lat": float(contact_row["birth_lat"]),
        "lon": float(contact_row["birth_lon"]),
        "place": contact_row["birth_place"],
        "gender": contact_row.get("gender") or "O",
    }
    u_prof = build_engine_profile(user_row)
    rb = ns.get("resonance_breakdown") or {}

    with _SWE_LOCK:
        c_jd = jme.dt_to_jd(c_prof["dob"], c_prof["tz"])
        c_nat = jme.calc_positions(c_jd, c_prof["lat"], c_prof["lon"])
        c_vm = jme.eval_vimshottari_at(c_prof["dob"], c_nat["Moon"]["lon"], start_dt)
        c_yog = jme.eval_yogini_at(c_prof["dob"], c_nat["Moon"]["lon"], start_dt)

        # Evaluate 30-day window friction & percentile on contact's chart
        c_res = jme.evaluate_window(c_prof, start_dt, max(7, min(60, days)), 0)
        c_pct = jme.window_percentile(c_res)
        c_risk10 = jme.computed_score_10(c_pct)

        # Relative house cross-check from primary user's chart!
        rel_shift_map = {"mother": 3, "father": 8, "spouse": 6, "partner": 6, "crush": 4, "child": 4, "sibling": 2}
        u_rel_shift = rel_shift_map.get(contact_row["relationship"].lower())
        cross_check = ""
        if u_rel_shift is not None:
            u_rel_res = jme.evaluate_window(u_prof, start_dt, max(7, min(60, days)), u_rel_shift)
            u_rel_pct = jme.window_percentile(u_rel_res)
            cross_check = f"Relative house {u_rel_shift + 1}: {jme.computed_score_10(u_rel_pct)}/10 ({u_rel_pct:.0f}th pct)"

        # Short micro pulse for next 5 days on contact
        c_micro = jps.compute_micro_pulse(c_prof, start_dt, min(5, max(2, days)))
        micro_summary = ", ".join(f"{d['date']:%a %d %b}={d['day_score']}/100 ({d['tara'].split('-')[1] if '-' in d['tara'] else d['tara']})" for d in c_micro)

    lines = [
        f"Orbit: {contact_row['name']} ({contact_row['relationship']})",
        f"Moon {contact_row['moon_sign']} | {contact_row['moon_nakshatra']} | Ascendant {contact_row['lagna_sign']}",
        f"Time basis: {analysis.get('basis', 'recorded')}. {cross_check}",
        f"- {contact_row['name']}'s Active Period ({start_dt:%Y-%m-%d}): Vimshottari {c_vm['MD']}-{c_vm['AD']}-{c_vm['PD']} | Yogini {c_yog['AD']}",
        f"Traditional chart index, not medical risk: {c_risk10}/10 ({c_pct:.0f}th percentile)",
        f"Daily chart scores: {micro_summary}",
    ]
    if rb and contact_row["relationship"] in ("partner", "spouse", "crush"):
        lines.append(f"Symbolic compatibility only: {rb}")
    if ns.get("divisions"):
        lines.append(f"Active chart divisions: {ns['divisions']}")
        lines.append("Placements: " + "; ".join(
            f"{body} {position['sign']} H{position['house']} D9 {position['d9']}"
            for body, position in ns["planets"].items()
        ))
    report = analysis.get("report")
    if report:
        lines.append(f"Event comparison: {len(report['event_matches'])} milestones, "
                     f"{report['recorded_alignment_10']} → {report['event_alignment_score_10']}/10. "
                     f"D9 {report['d9_navamsha_lagna']}, D10 {report['d10_dashamsha_lagna']}, D7 {report['d7_saptamsha_lagna']}.")
    return "\n".join(lines)


# ============================================================================
# SIGNAL-ONLY DAILY HIGHLIGHT & MAJOR PLANETARY DISPATCH ("ORBITAL BRIEF")
# ============================================================================

_HOUSE_THEME_SHORT = {
    1: "your body, identity and fresh starts",
    2: "money, speech and family",
    3: "skills, messages and short trips",
    4: "home, property and inner calm",
    5: "creative work, romance and children",
    6: "daily work, health habits and problem-solving",
    7: "partners and agreements",
    8: "change, privacy and shared money",
    9: "travel, teachers and belief",
    10: "career and public standing",
    11: "friends, income and goals",
    12: "rest, solitude and distant places",
}


def sky_events(
    prof: dict[str, Any], natal: dict[str, Any], start: datetime, days: int, tz: float, *,
    bodies: tuple[str, ...] = ("Saturn", "Jupiter", "Rahu", "Mars", "Sun", "Venus", "Mercury"),
    stations: bool = True, moon_phases: bool = True, sub_periods: bool = True,
) -> list[dict[str, Any]]:
    """Dated changes in the sky and in the user's own cycles. Call while holding _SWE_LOCK."""
    lagna = natal["Ascendant"]["sign"]
    birth = prof["dob"] + timedelta(hours=tz - prof["tz"])

    def state(day: datetime) -> tuple[dict[str, Any], dict[str, Any]]:
        return jme.calc_positions(jme.dt_to_jd(day, tz)), jme.eval_vimshottari_at(birth, natal["Moon"]["lon"], day)

    def add(day: datetime, badge: str, title: str, meaning: str) -> None:
        out.append({"date": f"{day:%Y-%m-%d}", "badge": badge, "title": title, "meaning": meaning})

    out: list[dict[str, Any]] = []
    sky, cycle = state(start)
    for i in range(days):
        day = start + timedelta(days=i)
        next_sky, next_cycle = state(day + timedelta(days=1))
        level = next((k for k in ("MD", "AD", "PD") if cycle[k] != next_cycle[k]), None)
        if level and (sub_periods or level != "PD"):
            planet = next_cycle[level]
            house = jme.house_from(natal[planet]["sign"], lagna)
            name = {"MD": "main period", "AD": "sub-period", "PD": "short period"}[level]
            add(day, "YOUR CYCLE", f"{planet} {name} begins",
                f"Attention moves toward {_HOUSE_THEME_SHORT[house]} ({ordinal(house)} house).")
        for body in bodies:
            if sky[body]["sign"] != next_sky[body]["sign"]:
                sign = next_sky[body]["sign"]
                house = jme.house_from(sign, lagna)
                back = " again, moving backward" if next_sky[body]["speed"] < 0 and body != "Rahu" else ""
                add(day, "SIGN CHANGE", f"{body} enters {jme.SIGNS[sign]}{back}",
                    f"It now moves through your {ordinal(house)} house: {_HOUSE_THEME_SHORT[house]}.")
        for body in ("Mercury", "Venus", "Mars", "Jupiter", "Saturn") if stations else ():
            if (sky[body]["speed"] > 0) != (next_sky[body]["speed"] > 0):
                direct = next_sky[body]["speed"] > 0
                add(day, "STATION", f"{body} turns {'direct' if direct else 'retrograde'}",
                    "Traditionally a time when delayed matters move again." if direct
                    else "Traditionally a time to review before committing.")
        if moon_phases:
            before, after = ((s["Moon"]["lon"] - s["Sun"]["lon"]) % 360 for s in (sky, next_sky))
            phase = "New Moon" if after < before else "Full Moon" if before < 180 <= after else ""
            if phase:
                sign = next_sky["Moon"]["sign"] if phase == "Full Moon" else next_sky["Sun"]["sign"]
                house = jme.house_from(sign, lagna)
                add(day, "MOON", phase, f"It falls in your {ordinal(house)} house: {_HOUSE_THEME_SHORT[house]}.")
        sky, cycle = next_sky, next_cycle

    middle = jme.dt_to_jd(start + timedelta(days=days / 2), tz)
    for eclipse in jme.find_nearby_eclipses(middle, window_days=days / 2):
        day = jme.jd_to_dt(eclipse["jd"], tz)
        house = jme.house_from(eclipse["sign"], lagna)
        add(day, "ECLIPSE", f"{eclipse['type']} in {jme.SIGNS[eclipse['sign']]}",
            f"It falls in your {ordinal(house)} house: {_HOUSE_THEME_SHORT[house]}. Tradition keeps these days simple.")
    return sorted(out, key=lambda e: e["date"])


def compute_daily_signal_and_sky_dispatch(user_row: dict[str, Any]) -> dict[str, Any]:
    """
    Deterministic, zero-LLM-token Daily Highlight + Major Sky Dispatch.
    Strictly signal-over-noise: omits filler whenever conditions are normal/quiet!
    """
    prof = build_engine_profile(user_row)
    cur_lat = float(user_row["current_lat"])
    cur_lon = float(user_row["current_lon"])
    now_loc = user_now_local(user_row)
    cur_tz = local_offset(user_row, now_loc)
    today_dt = now_loc.replace(hour=0, minute=0, second=0, microsecond=0)

    with _SWE_LOCK:
        bjd = jme.dt_to_jd(prof["dob"], prof["tz"])
        natal = jme.calc_positions(bjd, prof["lat"], prof["lon"])
        lag_s = natal["Ascendant"]["sign"]

        # 1. 7-Day Micro-Pulse Strip (Day 0 = Today + next 6 days, <5ms Swiss Ephemeris)
        week_raw = jps.compute_micro_pulse(living_profile(user_row, today_dt), today_dt, 7)
        rk_slot = {0: 2, 1: 7, 2: 5, 3: 6, 4: 4, 5: 3, 6: 8}

        def _fh(hv: float) -> str:
            return f"{int(hv) % 24:02d}:{int(round((hv - int(hv)) * 60)) % 60:02d}"

        # A load that is high most of the week says nothing about one day; the weekly view covers it.
        steady = {k for k in ("Health", "Family", "Work") if sum(d["headwinds"][k] == "HIGH" for d in week_raw) > 3}

        def _build_day_payload(di: dict[str, Any], offset_idx: int) -> dict[str, Any]:
            cur_day = today_dt + timedelta(days=offset_idx)
            sc = int(di["day_score"])
            am_v, mid_v, eve_v = di["slices"]
            jd_n = jme.dt_to_jd(cur_day.replace(hour=12), cur_tz)
            sr_j, ss_j = sun_times(jd_n, cur_lat, cur_lon)
            seg_d = max(0.35, ss_j - sr_j) / 8.0
            i8 = rk_slot[cur_day.weekday()] - 1
            r_s = ((sr_j + i8 * seg_d - jme.dt_to_jd(cur_day, cur_tz)) * 24.0) % 24.0
            r_e = r_s + seg_d * 24.0
            p_win = f"{_fh(r_s)}–{_fh(r_e)}"

            if sc >= 72:
                hl = "High-clarity flow day — front-load high-stakes work & decisions."
            elif sc >= 56:
                hl = "Constructive momentum — steady execution with low background drag."
            elif sc >= 42:
                hl = "Steady baseline day — stick to core rhythm, nothing extreme needed."
            else:
                hl = "Low-bandwidth recovery day — pace energy and skip avoidable friction."

            notes_out: list[str] = []
            if am_v - eve_v >= 16:
                notes_out.append(f"Front-loaded curve ({am_v} AM → {eve_v} Eve): finish demanding work early.")
            elif eve_v - am_v >= 16:
                notes_out.append(f"Slow start, strong finish ({am_v} AM → {eve_v} Eve): ease into morning.")

            hw_d = {k: "" if k in steady else v for k, v in di["headwinds"].items()}
            if hw_d["Health"] == "HIGH":
                notes_out.append("Keep the day physically light: an early, simple dinner and sleep on time.")
            if hw_d["Family"] == "HIGH":
                notes_out.append("Go slowly in conversations at home.")
            if hw_d["Work"] == "HIGH" and len(notes_out) < 3:
                notes_out.append("Double-check work commitments before you send them.")

            for n in di.get("notes") or []:
                if len(notes_out) >= 3:
                    break
                if "Gandanta" in n:
                    notes_out.append("Emotional junction crossing active — pause major impulse decisions.")
                elif "Station" in n:
                    notes_out.append("Planetary station active — review details carefully before locking plans.")
                elif "Bhadra" in n or "Vishti" in n:
                    notes_out.append("Bhadra friction window — keep high-stakes launches or signings flexible.")
                elif "nat-Mars" in n or "opp Mars" in n:
                    notes_out.append("High sympathetic/heat spike — channel into a workout and avoid sharp debates.")
                elif "nat-Ketu" in n or "nat-Rahu" in n:
                    notes_out.append("Subtle mental static/detachment — step away from screen noise.")

            return {
                "iso_date": cur_day.strftime("%Y-%m-%d"),
                "day_short": "Today" if offset_idx == 0 else cur_day.strftime("%a"),
                "date_num": cur_day.strftime("%d"),
                "date_label": cur_day.strftime("%a, %d %b %Y"),
                "score": sc,
                "slices": {"am": am_v, "mid": mid_v, "eve": eve_v},
                "headline": hl,
                "pause_window": p_win,
                "tara": di["tara"].split("(")[0].strip(),
                "key_notes": notes_out,
            }

        week_strip = [_build_day_payload(di, idx) for idx, di in enumerate(week_raw)]
        today_payload = week_strip[0]

        events = sky_events(prof, natal, today_dt, 19, cur_tz, moon_phases=False)

    def _when(iso: str) -> str:
        gap = (datetime.strptime(iso, "%Y-%m-%d") - today_dt).days
        return "Today" if gap == 0 else "Tomorrow" if gap == 1 else f"{today_dt + timedelta(days=gap):%d %b}"

    sky_dispatch = [{"date": _when(e["date"]), "badge": e["badge"], "title": e["title"], "impact": e["meaning"]} for e in events]

    return {
        "daily": today_payload,
        "week_strip": week_strip,
        "sky_dispatch": sky_dispatch[:4],
    }
