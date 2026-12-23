#!/usr/bin/env python3
"""
Parashari & Jaimini Jyotish Engine (v2, frozen rules)
======================================================
Swiss Ephemeris (pyswisseph, Lahiri) astronomy with scoring rules fixed before
any event was tested. Every computational line between the FROZEN RULES V2
markers feeds a SHA-256 rules hash; validate_engine.py records that hash with
every validation run so later edits cannot silently re-fit past results.

Scoring (v2):
  Dasha  D: 5 systems (Moon/Lagna/Utpanna Vimshottari MD-AD-PD, Yogini, Jaimini
           Shoola). Vimshottari lords weighted by BPHS Ch.34 functional nature
           (+/- 0.25 for natal dignity); Yogini by classical auspicious/inauspicious
           nature; Shoola by dusthana / A8 signs. Jaimini Chara is shown, not scored.
  Transit T: malefic (Saturn, Rahu, Ketu, Mars, Sun) degree hits within 2 deg on
           Lagna, Moon, Sun, Lagna lord and active dasha lords; Saturn gochara
           from Moon modulated by BAV (>=4 halves it); nodes on Lagna/Moon sign;
           eclipses within 3 deg of a sensitive point.
  Protection P: unobstructed benefic Jupiter gochara, Jupiter on Lagna/Moon sign,
           supportive MD+AD lords.
  Friction F = D x (0.4 + 0.6T) x (1 - 0.3P), reported as a percentile of the
           chart's own lifetime (30-day windows every 15 days, age 5 -> 2045).
  Body areas: 12 Kalapurusha zones (house N + natural sign N), not a diagnosis.

Shown but not scored until validated: Vargas D1-D30, 22nd Drekkana, 64th
Navamsha, Mrityu Bhaga, Badhaka, Arudhas, Ashtakavarga Kakshya.

Usage:
  python3 scripts/jyotish_master_engine.py --person example --date 2026-12-14 --days 30
  python3 scripts/jyotish_master_engine.py --person example --date 2026-12-14 --days 30
  python3 scripts/jyotish_master_engine.py --family-lock --focus father --date 2028-01-01 --days 30
  python3 scripts/jyotish_master_engine.py --scan --person father --start 2026-01-01 --end 2030-01-01 --step 30
  python3 scripts/jyotish_master_engine.py --rules-hash
"""

import argparse
import bisect
import hashlib
import json
import math
import sys
from datetime import datetime, timedelta
from pathlib import Path

import swisseph as swe

swe.set_sid_mode(swe.SIDM_LAHIRI)
SWE_FLAGS = swe.FLG_MOSEPH | swe.FLG_SIDEREAL | swe.FLG_SPEED

# >>> FROZEN RULES V2 START
SIGNS = [
    "Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo",
    "Libra", "Scorpio", "Sagittarius", "Capricorn", "Aquarius", "Pisces",
]

SIGN_LORDS = [
    "Mars", "Venus", "Mercury", "Moon", "Sun", "Mercury",
    "Venus", "Mars", "Jupiter", "Saturn", "Saturn", "Jupiter",
]

SIGN_ELEMENT = [
    "Fire", "Earth", "Air", "Water", "Fire", "Earth",
    "Air", "Water", "Fire", "Earth", "Air", "Water",
]

SIGN_MODALITY = [
    "Movable", "Fixed", "Dual", "Movable", "Fixed", "Dual",
    "Movable", "Fixed", "Dual", "Movable", "Fixed", "Dual",
]  # 0=Chara, 1=Sthira, 2=Dwiswabhava

NAKS = [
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

VIM_LORDS = [
    ("Ketu", 7.0), ("Venus", 20.0), ("Sun", 6.0), ("Moon", 10.0), ("Mars", 7.0),
    ("Rahu", 18.0), ("Jupiter", 16.0), ("Saturn", 19.0), ("Mercury", 17.0),
]
VIM_IDX = {name: i for i, (name, _) in enumerate(VIM_LORDS)}

# Classical 36-year Yogini Dasha: (Name, Years, Planetary Ruler)
YOGINIS = [
    ("Mangala", 1.0, "Moon"),
    ("Pingala", 2.0, "Sun"),
    ("Dhanya", 3.0, "Jupiter"),
    ("Bhramari", 4.0, "Mars"),
    ("Bhadrika", 5.0, "Mercury"),
    ("Ulka", 6.0, "Saturn"),
    ("Siddha", 7.0, "Venus"),
    ("Sankata", 8.0, "Rahu"),
]

PLANET_IDS = [
    ("Sun", swe.SUN),
    ("Moon", swe.MOON),
    ("Mars", swe.MARS),
    ("Mercury", swe.MERCURY),
    ("Jupiter", swe.JUPITER),
    ("Venus", swe.VENUS),
    ("Saturn", swe.SATURN),
]

EXALT_SIGN = {
    "Sun": 0, "Moon": 1, "Mars": 9, "Mercury": 5,
    "Jupiter": 3, "Venus": 11, "Saturn": 6, "Rahu": 1, "Ketu": 7,
}
DEBIL_SIGN = {k: (v + 6) % 12 for k, v in EXALT_SIGN.items()}
OWN_SIGNS = {
    "Sun": {4}, "Moon": {3}, "Mars": {0, 7}, "Mercury": {2, 5},
    "Jupiter": {8, 11}, "Venus": {1, 6}, "Saturn": {9, 10},
    "Rahu": {10}, "Ketu": {7},
}

# Classical Surya Siddhanta Combustion Orbs (Direct, Retrograde)
COMBUST_ORBS = {
    "Moon": (12.0, 12.0),
    "Mars": (17.0, 17.0),
    "Mercury": (14.0, 12.0),
    "Jupiter": (11.0, 11.0),
    "Venus": (10.0, 8.0),
    "Saturn": (15.0, 15.0),
}

# Classical Phaladeepika / Jataka Parijata Mrityu Bhaga Degrees (Aries..Pisces)
MRITYU_BHAGA = {
    "Ascendant": [1, 9, 22, 22, 25, 2, 4, 23, 18, 20, 24, 10],
    "Sun":       [20, 9, 12, 6, 8, 24, 16, 17, 22, 2, 3, 23],
    "Moon":      [26, 12, 13, 25, 24, 11, 26, 14, 13, 25, 5, 12],
    "Mars":      [19, 28, 25, 23, 29, 28, 14, 21, 2, 15, 11, 6],
    "Mercury":   [15, 14, 13, 12, 8, 18, 20, 10, 21, 22, 7, 5],
    "Jupiter":   [19, 29, 12, 27, 6, 4, 13, 10, 17, 11, 15, 28],
    "Venus":     [28, 15, 11, 17, 10, 13, 4, 6, 27, 12, 29, 19],
    "Saturn":    [10, 4, 7, 9, 12, 16, 3, 18, 28, 14, 13, 15],
    "Rahu":      [14, 13, 12, 11, 24, 23, 22, 21, 10, 20, 18, 8],
    "Ketu":      [8, 18, 20, 10, 21, 22, 23, 24, 11, 12, 13, 14],
}

# Classical Brihat Parashara Hora Shastra Bhinnashtakavarga Tables (Total SAV = 337)
BAV_RULES = {
    "Sun": {
        "Sun": [1, 2, 4, 7, 8, 9, 10, 11],
        "Moon": [3, 6, 10, 11],
        "Mars": [1, 2, 4, 7, 8, 9, 10, 11],
        "Mercury": [3, 5, 6, 9, 10, 11, 12],
        "Jupiter": [5, 6, 9, 11],
        "Venus": [6, 7, 12],
        "Saturn": [1, 2, 4, 7, 8, 9, 10, 11],
        "Ascendant": [3, 4, 6, 10, 11, 12],
    },
    "Moon": {
        "Sun": [3, 6, 7, 8, 10, 11],
        "Moon": [1, 3, 6, 7, 10, 11],
        "Mars": [2, 3, 5, 6, 9, 10, 11],
        "Mercury": [1, 3, 4, 5, 7, 8, 10, 11],
        "Jupiter": [1, 4, 7, 8, 10, 11, 12],
        "Venus": [3, 4, 5, 7, 9, 10, 11],
        "Saturn": [3, 5, 6, 11],
        "Ascendant": [3, 6, 10, 11],
    },
    "Mars": {
        "Sun": [3, 5, 6, 10, 11],
        "Moon": [3, 6, 11],
        "Mars": [1, 2, 4, 7, 8, 10, 11],
        "Mercury": [3, 5, 6, 11],
        "Jupiter": [6, 10, 11, 12],
        "Venus": [6, 8, 11, 12],
        "Saturn": [1, 4, 7, 8, 9, 10, 11],
        "Ascendant": [1, 3, 6, 10, 11],
    },
    "Mercury": {
        "Sun": [5, 6, 9, 11, 12],
        "Moon": [2, 4, 6, 8, 10, 11],
        "Mars": [1, 2, 4, 7, 8, 9, 10, 11],
        "Mercury": [1, 3, 5, 6, 9, 10, 11, 12],
        "Jupiter": [6, 8, 11, 12],
        "Venus": [1, 2, 3, 4, 5, 8, 9, 11],
        "Saturn": [1, 2, 4, 7, 8, 9, 10, 11],
        "Ascendant": [1, 2, 4, 6, 8, 10, 11],
    },
    "Jupiter": {
        "Sun": [1, 2, 3, 4, 7, 8, 9, 10, 11],
        "Moon": [2, 5, 7, 9, 11],
        "Mars": [1, 2, 4, 7, 8, 10, 11],
        "Mercury": [1, 2, 4, 5, 6, 9, 10, 11],
        "Jupiter": [1, 2, 3, 4, 7, 8, 10, 11],
        "Venus": [2, 5, 6, 9, 10, 11],
        "Saturn": [3, 5, 6, 12],
        "Ascendant": [1, 2, 4, 5, 6, 7, 9, 10, 11],
    },
    "Venus": {
        "Sun": [8, 11, 12],
        "Moon": [1, 2, 3, 4, 5, 8, 9, 11, 12],
        "Mars": [3, 5, 6, 9, 11, 12],
        "Mercury": [3, 5, 6, 9, 11],
        "Jupiter": [5, 8, 9, 10, 11],
        "Venus": [1, 2, 3, 4, 5, 8, 9, 10, 11],
        "Saturn": [3, 4, 5, 8, 9, 10, 11],
        "Ascendant": [1, 2, 3, 4, 5, 8, 9, 11],
    },
    "Saturn": {
        "Sun": [1, 2, 4, 7, 8, 10, 11],
        "Moon": [3, 6, 11],
        "Mars": [3, 5, 6, 10, 11, 12],
        "Mercury": [6, 8, 9, 10, 11, 12],
        "Jupiter": [5, 6, 11, 12],
        "Venus": [6, 11, 12],
        "Saturn": [3, 5, 6, 11],
        "Ascendant": [1, 3, 4, 6, 10, 11],
    },
}

# Order of Kakshya Lords (8 slices of 3°45' inside every 30° sign)
KAKSHYA_LORDS = ["Saturn", "Jupiter", "Mars", "Sun", "Venus", "Mercury", "Moon", "Ascendant"]

# Classical Gochara Benefic Houses from Moon & Vedha Points (Phaladeepika)
GOCHARA_VEDHA = {
    "Sun":     {3: 9, 6: 12, 10: 4, 11: 5},
    "Moon":    {1: 5, 3: 9, 6: 12, 7: 2, 10: 4, 11: 8},
    "Mars":    {3: 12, 6: 9, 11: 5},
    "Mercury": {2: 5, 4: 3, 6: 9, 8: 1, 10: 8, 11: 12},
    "Jupiter": {2: 12, 5: 4, 7: 3, 9: 10, 11: 8},
    "Venus":   {1: 8, 2: 7, 3: 1, 4: 10, 5: 9, 8: 5, 9: 11, 11: 6, 12: 3},
    "Saturn":  {3: 12, 6: 9, 11: 5},
}



# ============================================================================
# 1. ASTRONOMICAL & UTILITY HELPERS
# ============================================================================

def dt_to_jd(dt_local, tz_hours=5.5):
    dt_ut = dt_local - timedelta(hours=tz_hours)
    ut_hr = dt_ut.hour + dt_ut.minute / 60.0 + dt_ut.second / 3600.0 + dt_ut.microsecond / 3.6e9
    return swe.julday(dt_ut.year, dt_ut.month, dt_ut.day, ut_hr)


def jd_to_dt(jd, tz_hours=5.5):
    y, m, d, hr = swe.revjul(jd)
    base = datetime(y, m, d) + timedelta(hours=hr + tz_hours)
    return base


def ang_diff(a, b):
    """Smallest unsigned angular distance between two longitudes (0..180)."""
    return abs((a - b + 180.0) % 360.0 - 180.0)


def fmt_deg(lon):
    s = int(lon // 30) % 12
    rem = lon % 30.0
    d = int(rem)
    m = int((rem - d) * 60)
    sec = int(round(((rem - d) * 60 - m) * 60))
    if sec == 60:
        m += 1
        sec = 0
    if m == 60:
        d += 1
        m = 0
    nak_i = int(lon // (360.0 / 27.0)) % 27
    pada = int((lon % (360.0 / 27.0)) // (360.0 / 108.0)) + 1
    return f"{SIGNS[s]:11s} {d:02d}°{m:02d}'{sec:02d}\" | {NAKS[nak_i][0]}-{pada} ({NAKS[nak_i][1]})"


def short_deg(lon):
    s = int(lon // 30) % 12
    rem = lon % 30.0
    d = int(rem)
    m = int(round((rem - d) * 60))
    if m == 60:
        d += 1
        m = 0
    return f"{SIGNS[s][:3]} {d:02d}°{m:02d}'"


def is_gandanta(lon):
    """Water->Fire junction: Cancer/Leo, Scorpio/Sagittarius, Pisces/Aries."""
    # 26°40'..30°00' of Cancer(3), Scorpio(7), Pisces(11) or 0°00'..3°20' of Aries(0), Leo(4), Sag(8)
    s = int(lon // 30) % 12
    d = lon % 30.0
    if s in (3, 7, 11) and d >= 26.6667:
        return "TIGHT_GANDANTA" if d >= 29.3333 else "PADA_GANDANTA"
    if s in (0, 4, 8) and d <= 3.3333:
        return "TIGHT_GANDANTA" if d <= 0.6667 else "PADA_GANDANTA"
    return None


def calc_positions(jd, lat=None, lon_geo=None, use_true_node=True):
    """Compute exact Lahiri sidereal positions, speeds, latitudes, combustion, dignity."""
    bodies = {}
    if lat is not None and lon_geo is not None:
        _, ascmc = swe.houses_ex(jd, lat, lon_geo, b"P", swe.FLG_SIDEREAL)
        bodies["Ascendant"] = {
            "lon": ascmc[0] % 360.0,
            "lat": 0.0,
            "speed": 360.0,
            "sign": int(ascmc[0] // 30) % 12,
            "retro": False,
            "stationary": False,
            "combust": False,
        }

    for pname, pid in PLANET_IDS:
        xx, _ = swe.calc_ut(jd, pid, SWE_FLAGS)
        lon_v = xx[0] % 360.0
        spd = xx[3]
        stat_thresh = {"Mars": 0.06, "Mercury": 0.12, "Jupiter": 0.018, "Venus": 0.08, "Saturn": 0.012}.get(pname, 0.0)
        bodies[pname] = {
            "lon": lon_v,
            "lat": xx[1],
            "speed": spd,
            "sign": int(lon_v // 30) % 12,
            "retro": spd < 0,
            "stationary": abs(spd) < stat_thresh if stat_thresh > 0 else False,
            "combust": False,
        }

    node_flag = swe.TRUE_NODE if use_true_node else swe.MEAN_NODE
    rn, _ = swe.calc_ut(jd, node_flag, SWE_FLAGS)
    rm, _ = swe.calc_ut(jd, swe.MEAN_NODE, SWE_FLAGS)
    rahu_lon = rn[0] % 360.0
    ketu_lon = (rahu_lon + 180.0) % 360.0
    bodies["Rahu"] = {
        "lon": rahu_lon, "mean_lon": rm[0] % 360.0, "lat": rn[1], "speed": rn[3],
        "sign": int(rahu_lon // 30) % 12, "retro": True, "stationary": False, "combust": False,
    }
    bodies["Ketu"] = {
        "lon": ketu_lon, "mean_lon": (rm[0] + 180.0) % 360.0, "lat": -rn[1], "speed": rn[3],
        "sign": int(ketu_lon // 30) % 12, "retro": True, "stationary": False, "combust": False,
    }

    sun_lon = bodies["Sun"]["lon"]
    for pname, (orb_d, orb_r) in COMBUST_ORBS.items():
        orb = orb_r if bodies[pname]["retro"] else orb_d
        if ang_diff(bodies[pname]["lon"], sun_lon) <= orb:
            bodies[pname]["combust"] = True

    # Graha Yuddha (planetary war < 1° among Mars, Mercury, Jupiter, Venus, Saturn)
    war_planets = ["Mars", "Mercury", "Jupiter", "Venus", "Saturn"]
    for p in bodies:
        bodies[p]["graha_yuddha"] = None
    for i in range(len(war_planets)):
        for j in range(i + 1, len(war_planets)):
            p1, p2 = war_planets[i], war_planets[j]
            if ang_diff(bodies[p1]["lon"], bodies[p2]["lon"]) < 1.0:
                winner = p1 if bodies[p1]["lat"] > bodies[p2]["lat"] else p2
                loser = p2 if winner == p1 else p1
                bodies[winner]["graha_yuddha"] = f"WON_OVER_{loser}"
                bodies[loser]["graha_yuddha"] = f"LOST_TO_{winner}"

    for pname, info in bodies.items():
        s = info["sign"]
        if pname in EXALT_SIGN and s == EXALT_SIGN[pname]:
            info["dignity"] = "Exalted"
        elif pname in DEBIL_SIGN and s == DEBIL_SIGN[pname]:
            info["dignity"] = "Debilitated"
        elif pname in OWN_SIGNS and s in OWN_SIGNS[pname]:
            info["dignity"] = "OwnSign"
        else:
            info["dignity"] = "Neutral"
        info["gandanta"] = is_gandanta(info["lon"])
        mb_deg = MRITYU_BHAGA.get(pname, [None] * 12)[s]
        info["mrityu_bhaga"] = abs((info["lon"] % 30.0) - mb_deg) <= 1.0 if mb_deg is not None else False

    return bodies


def find_nearby_eclipses(jd_center, window_days=50):
    """Find exact Solar and Lunar eclipses within +/- window_days of jd_center."""
    eclipses = []
    jd_start = jd_center - window_days
    # Solar eclipses
    cur = jd_start
    for _ in range(4):
        ret, tret = swe.sol_eclipse_when_glob(cur, swe.FLG_MOSEPH, 0, False)
        ejd = tret[0]
        if ejd > jd_center + window_days:
            break
        if ejd >= jd_start:
            pos = calc_positions(ejd)
            eclipses.append({
                "type": "Solar Eclipse",
                "jd": ejd,
                "dt": jd_to_dt(ejd),
                "lon": pos["Sun"]["lon"],
                "sign": pos["Sun"]["sign"],
            })
        cur = ejd + 10.0

    # Lunar eclipses
    cur = jd_start
    for _ in range(4):
        ret, tret = swe.lun_eclipse_when(cur, swe.FLG_MOSEPH, 0, False)
        ejd = tret[0]
        if ejd > jd_center + window_days:
            break
        if ejd >= jd_start:
            pos = calc_positions(ejd)
            eclipses.append({
                "type": "Lunar Eclipse",
                "jd": ejd,
                "dt": jd_to_dt(ejd),
                "lon": pos["Moon"]["lon"],
                "sign": pos["Moon"]["sign"],
            })
        cur = ejd + 10.0

    eclipses.sort(key=lambda x: x["jd"])
    return eclipses


# ============================================================================
# 2. CLASSICAL PARASHARI DIVISIONAL CHARTS (SHODASHAVARGA CORE)
# ============================================================================

def varga_sign(lon, varga):
    s = int(lon // 30.0) % 12
    d = lon % 30.0
    odd = (s % 2 == 0)  # Aries=0 is odd sign (1st)
    if varga == "D1":
        return s
    if varga == "D2":
        if odd:
            return 4 if d < 15.0 else 3
        return 3 if d < 15.0 else 4
    if varga == "D3":
        part = min(int(d // 10.0), 2)
        return (s + part * 4) % 12
    if varga == "D4":
        part = min(int(d // 7.5), 3)
        return (s + part * 3) % 12
    if varga == "D6":
        part = min(int(d // 5.0), 5)
        return (0 + part) % 12 if odd else (6 + part) % 12
    if varga == "D7":
        part = min(int(d // (30.0 / 7.0)), 6)
        return (s + part) % 12 if odd else (s + 6 + part) % 12
    if varga == "D8":
        part = min(int(d // 3.75), 7)
        mod = s % 3  # 0=Movable, 1=Fixed, 2=Dual
        start = 0 if mod == 0 else (8 if mod == 1 else 4)
        return (start + part) % 12
    if varga == "D9":
        return int(lon // (30.0 / 9.0)) % 12
    if varga == "D10":
        part = min(int(d // 3.0), 9)
        return (s + part) % 12 if odd else (s + 8 + part) % 12
    if varga == "D12":
        part = min(int(d // 2.5), 11)
        return (s + part) % 12
    if varga == "D30":
        if odd:
            if d < 5.0: return 0
            if d < 10.0: return 10
            if d < 18.0: return 8
            if d < 25.0: return 2
            return 6
        else:
            if d < 5.0: return 1
            if d < 12.0: return 5
            if d < 20.0: return 11
            if d < 25.0: return 9
            return 7
    raise ValueError(f"Unknown varga {varga}")


def compute_all_vargas(natal_bodies):
    varga_names = ["D1", "D2", "D3", "D4", "D6", "D7", "D8", "D9", "D10", "D12", "D30"]
    out = {}
    for vn in varga_names:
        out[vn] = {p: varga_sign(info["lon"], vn) for p, info in natal_bodies.items()}
    return out


def check_birthtime_sensitivity(profile, delta_minutes=(-2, -1, 1, 2)):
    base_jd = dt_to_jd(profile["dob"], profile["tz"])
    base_pos = calc_positions(base_jd, profile["lat"], profile["lon"])
    base_v = compute_all_vargas(base_pos)
    unstable = {}
    for dm in delta_minutes:
        jd_m = dt_to_jd(profile["dob"] + timedelta(minutes=dm), profile["tz"])
        pos_m = calc_positions(jd_m, profile["lat"], profile["lon"])
        v_m = compute_all_vargas(pos_m)
        for vn in base_v:
            if v_m[vn]["Ascendant"] != base_v[vn]["Ascendant"]:
                unstable.setdefault(vn, []).append(f"{dm:+d}m->{SIGNS[v_m[vn]['Ascendant']]}")
    return unstable


# ============================================================================
# 3. PARASHARI ASHTAKAVARGA (BAV, SAV = 337, & PRASTARA KAKSHYA)
# ============================================================================

def compute_ashtakavarga(natal_bodies):
    bav = {}
    prastara = {}  # planet -> sign(0..11) -> contributor -> 0/1
    for target_p, rules in BAV_RULES.items():
        bav[target_p] = [0] * 12
        prastara[target_p] = [{k: 0 for k in KAKSHYA_LORDS} for _ in range(12)]
        for contrib_p, houses in rules.items():
            ref_sign = natal_bodies[contrib_p]["sign"]
            for h in houses:
                s = (ref_sign + h - 1) % 12
                bav[target_p][s] += 1
                prastara[target_p][s][contrib_p] = 1

    sav = [sum(bav[p][s] for p in bav) for s in range(12)]
    assert sum(sav) == 337, f"SAV sum error: {sum(sav)}"
    return bav, sav, prastara


def eval_transit_kakshya(planet_name, lon, bav, sav, prastara):
    s = int(lon // 30.0) % 12
    deg_in_sign = lon % 30.0
    k_idx = min(int(deg_in_sign // 3.75), 7)
    k_lord = KAKSHYA_LORDS[k_idx]
    if planet_name in bav:
        p_bav = bav[planet_name][s]
        k_bindu = prastara[planet_name][s][k_lord]
    else:
        p_bav = None
        k_bindu = None
    return {
        "sign": s,
        "sav": sav[s],
        "bav": p_bav,
        "kakshya_lord": k_lord,
        "kakshya_bindu": k_bindu,
    }


# ============================================================================
# 4. CLASSICAL VULNERABILITY & JAIMINI KARAKA / ARUDHA ENGINE
# ============================================================================

def compute_special_points(natal_bodies):
    lag_lon = natal_bodies["Ascendant"]["lon"]
    moon_lon = natal_bodies["Moon"]["lon"]
    rahu_lon = natal_bodies["Rahu"]["lon"]

    # 22nd Drekkana (Parashari Drekkana of [lon + 210°] = 8th house matching Drekkana)
    d22_lag_sign = varga_sign((lag_lon + 210.0) % 360.0, "D3")
    d22_moon_sign = varga_sign((moon_lon + 210.0) % 360.0, "D3")

    # 64th Navamsha (Navamsha of [lon + 210°] = 4th Navamsha from 8th-house degree)
    n64_lag_sign = varga_sign((lag_lon + 210.0) % 360.0, "D9")
    n64_moon_sign = varga_sign((moon_lon + 210.0) % 360.0, "D9")
    n64_moon_exact = (moon_lon + 210.0) % 360.0
    n64_lag_exact = (lag_lon + 210.0) % 360.0

    # Bhrigu Bindu (Midpoint from Rahu to Moon / Moon to Rahu)
    bb_lon = ((moon_lon + rahu_lon) / 2.0) % 360.0

    # 7 Chara Karakas (Sun..Saturn sorted by degree in sign descending)
    ck_candidates = []
    for p in ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn"]:
        ck_candidates.append((natal_bodies[p]["lon"] % 30.0, p))
    ck_candidates.sort(reverse=True)
    ck_labels = ["AK", "AmK", "BK", "MK", "PK", "GK", "DK"]
    chara_karakas = {label: p for label, (_, p) in zip(ck_labels, ck_candidates)}
    planet_to_ck = {p: label for label, p in chara_karakas.items()}

    # Classical Jaimini Arudha Padas (AL=A1, A6=Roga Pada, A8=Mrityu Pada, UL=A12)
    lag_s = natal_bodies["Ascendant"]["sign"]
    arudhas = {}
    for label, h_num in [("AL", 1), ("A6", 6), ("A8", 8), ("UL", 12)]:
        bhava_s = (lag_s + h_num - 1) % 12
        lord = SIGN_LORDS[bhava_s]
        lord_s = natal_bodies[lord]["sign"]
        dist = (lord_s - bhava_s) % 12
        pada_s = (lord_s + dist) % 12
        # Jaimini exception: if pada falls in 1st or 7th from bhava, move 10 signs forward
        rel = (pada_s - bhava_s) % 12
        if rel in (0, 6):
            pada_s = (pada_s + 9) % 12
        arudhas[label] = pada_s

    return {
        "22nd_drekkana_lagna": (d22_lag_sign, SIGN_LORDS[d22_lag_sign]),
        "22nd_drekkana_moon": (d22_moon_sign, SIGN_LORDS[d22_moon_sign]),
        "64th_navamsha_lagna": (n64_lag_sign, SIGN_LORDS[n64_lag_sign], n64_lag_exact),
        "64th_navamsha_moon": (n64_moon_sign, SIGN_LORDS[n64_moon_sign], n64_moon_exact),
        "bhrigu_bindu": bb_lon,
        "chara_karakas": chara_karakas,
        "planet_to_ck": planet_to_ck,
        "arudhas": arudhas,
    }


# ============================================================================
# 5. 5-SYSTEM MULTI-DASHA CONVERGENCE ENGINE (DASHA-SAMVAD)
# ============================================================================

def eval_vimshottari_at(birth_dt, ref_lon, target_dt, nak_offset=0):
    """Evaluate Vimshottari MD->AD->PD->SD at target_dt for Moon (offset=0), Lagna, or Utpanna (offset=4)."""
    nak_span = 360.0 / 27.0
    orig_nak = int(ref_lon // nak_span) % 27
    frac_rem = 1.0 - ((ref_lon % nak_span) / nak_span)
    start_nak = (orig_nak + nak_offset) % 27
    start_lord = NAKS[start_nak][1]
    start_idx = VIM_IDX[start_lord]
    year_days = 365.2425

    # Walk MDs from birth_dt
    cur = birth_dt - timedelta(days=VIM_LORDS[start_idx][1] * (1.0 - frac_rem) * year_days)
    idx = start_idx
    for _ in range(20):
        md_name, md_yrs = VIM_LORDS[idx % 9]
        md_days = md_yrs * year_days
        nxt = cur + timedelta(days=md_days)
        if cur <= target_dt < nxt:
            # AD
            ad_cur = cur
            for j in range(9):
                ad_name, ad_yrs = VIM_LORDS[(idx + j) % 9]
                ad_days = md_days * (ad_yrs / 120.0)
                ad_nxt = ad_cur + timedelta(days=ad_days)
                if ad_cur <= target_dt < ad_nxt:
                    # PD
                    pd_cur = ad_cur
                    for k in range(9):
                        pd_name, pd_yrs = VIM_LORDS[(idx + j + k) % 9]
                        pd_days = ad_days * (pd_yrs / 120.0)
                        pd_nxt = pd_cur + timedelta(days=pd_days)
                        if pd_cur <= target_dt < pd_nxt:
                            # SD
                            sd_cur = pd_cur
                            for m in range(9):
                                sd_name, sd_yrs = VIM_LORDS[(idx + j + k + m) % 9]
                                sd_days = pd_days * (sd_yrs / 120.0)
                                sd_nxt = sd_cur + timedelta(days=sd_days)
                                if sd_cur <= target_dt < sd_nxt or m == 8:
                                    return {
                                        "MD": md_name, "AD": ad_name, "PD": pd_name, "SD": sd_name,
                                        "md_range": (cur, nxt), "ad_range": (ad_cur, ad_nxt),
                                        "pd_range": (pd_cur, pd_nxt), "sd_range": (sd_cur, sd_nxt),
                                    }
                                sd_cur = sd_nxt
                        pd_cur = pd_nxt
                ad_cur = ad_nxt
        cur = nxt
        idx += 1
    return None


def eval_yogini_at(birth_dt, moon_lon, target_dt):
    """Classical 36-year Yogini Dasha: start index = (Nak_1_to_27 + 3) % 8."""
    nak_span = 360.0 / 27.0
    nak_1 = int(moon_lon // nak_span) + 1
    frac_rem = 1.0 - ((moon_lon % nak_span) / nak_span)
    rem = (nak_1 + 3) % 8
    start_idx = (rem - 1) % 8  # 1->0(Mangala), 2->1(Pingala), ..., 0->7(Sankata)
    year_days = 365.2425

    cur = birth_dt - timedelta(days=YOGINIS[start_idx][1] * (1.0 - frac_rem) * year_days)
    idx = start_idx
    for _ in range(40):
        y_name, y_yrs, y_lord = YOGINIS[idx % 8]
        md_days = y_yrs * year_days
        nxt = cur + timedelta(days=md_days)
        if cur <= target_dt < nxt:
            ad_cur = cur
            for j in range(8):
                ay_name, ay_yrs, ay_lord = YOGINIS[(idx + j) % 8]
                ad_days = md_days * (ay_yrs / 36.0)
                ad_nxt = ad_cur + timedelta(days=ad_days)
                if ad_cur <= target_dt < ad_nxt or j == 7:
                    return {
                        "MD": f"{y_name}({y_lord})",
                        "AD": f"{ay_name}({ay_lord})",
                        "md_lord": y_lord,
                        "ad_lord": ay_lord,
                        "ad_range": (ad_cur, ad_nxt),
                    }
                ad_cur = ad_nxt
        cur = nxt
        idx += 1
    return None


def jaimini_sign_strength(s1, s2, natal_bodies):
    """Compare strength of two signs for Jaimini Shoola/Chara start (planet count, exaltation, degree)."""
    c1 = sum(1 for p in PLANET_IDS if natal_bodies[p[0]]["sign"] == s1)
    c2 = sum(1 for p in PLANET_IDS if natal_bodies[p[0]]["sign"] == s2)
    if c1 != c2:
        return s1 if c1 > c2 else s2
    l1, l2 = SIGN_LORDS[s1], SIGN_LORDS[s2]
    d1 = 2 if natal_bodies[l1]["dignity"] == "Exalted" else (1 if natal_bodies[l1]["dignity"] == "OwnSign" else 0)
    d2 = 2 if natal_bodies[l2]["dignity"] == "Exalted" else (1 if natal_bodies[l2]["dignity"] == "OwnSign" else 0)
    if d1 != d2:
        return s1 if d1 > d2 else s2
    return s1 if (natal_bodies[l1]["lon"] % 30.0) >= (natal_bodies[l2]["lon"] % 30.0) else s2


def eval_jaimini_shoola_at(birth_dt, natal_bodies, target_dt):
    """Classical Jaimini Shoola Dasha (9 years/sign, direct zodiacal from stronger of 1st and 7th)."""
    s1 = natal_bodies["Ascendant"]["sign"]
    s7 = (s1 + 6) % 12
    start_s = jaimini_sign_strength(s1, s7, natal_bodies)
    year_days = 365.2425
    md_days = 9.0 * year_days
    ad_days = md_days / 12.0

    elapsed = (target_dt - birth_dt).total_seconds() / 86400.0
    md_step = int(elapsed // md_days)
    md_s = (start_s + md_step) % 12
    rem_in_md = elapsed - md_step * md_days
    ad_step = min(int(rem_in_md // ad_days), 11)
    ad_start = jaimini_sign_strength(md_s, (md_s + 6) % 12, natal_bodies)
    ad_s = (ad_start + ad_step) % 12
    return {
        "MD_sign": md_s,
        "AD_sign": ad_s,
        "MD_lord": SIGN_LORDS[md_s],
        "AD_lord": SIGN_LORDS[ad_s],
    }


def chara_dasha_years(sign_idx, natal_bodies):
    """K.N. Rao / Parashari Jaimini Chara Dasha duration for a sign (1..12 years)."""
    # Vishama-pada (Aries, Taurus, Gemini, Libra, Scorpio, Sagittarius) = forward; Sama-pada = reverse
    forward_group = {0, 1, 2, 6, 7, 8}
    lord = SIGN_LORDS[sign_idx]
    # Dual lordships for Scorpio(7: Mars/Ketu) and Aquarius(10: Saturn/Rahu)
    if sign_idx == 7:
        s_m, s_k = natal_bodies["Mars"]["sign"], natal_bodies["Ketu"]["sign"]
        if s_m == 7 and s_k != 7:
            lord = "Ketu"
        elif s_k == 7 and s_m != 7:
            lord = "Mars"
        else:
            c_m = sum(1 for p, _ in PLANET_IDS if natal_bodies[p]["sign"] == s_m)
            c_k = sum(1 for p, _ in PLANET_IDS if natal_bodies[p]["sign"] == s_k)
            lord = "Mars" if c_m >= c_k else "Ketu"
    elif sign_idx == 10:
        s_s, s_r = natal_bodies["Saturn"]["sign"], natal_bodies["Rahu"]["sign"]
        if s_s == 10 and s_r != 10:
            lord = "Rahu"
        elif s_r == 10 and s_s != 10:
            lord = "Saturn"
        else:
            c_s = sum(1 for p, _ in PLANET_IDS if natal_bodies[p]["sign"] == s_s)
            c_r = sum(1 for p, _ in PLANET_IDS if natal_bodies[p]["sign"] == s_r)
            lord = "Saturn" if c_s >= c_r else "Rahu"

    lord_s = natal_bodies[lord]["sign"]
    if lord_s == sign_idx:
        yrs = 12
    elif sign_idx in forward_group:
        yrs = (lord_s - sign_idx) % 12
    else:
        yrs = (sign_idx - lord_s) % 12
    return 12 if yrs == 0 else yrs


def eval_jaimini_chara_at(birth_dt, natal_bodies, target_dt):
    lag_s = natal_bodies["Ascendant"]["sign"]
    ninth_from_lag = (lag_s + 8) % 12
    forward_group = {0, 1, 2, 6, 7, 8}
    direction = 1 if ninth_from_lag in forward_group else -1
    year_days = 365.2425

    cur = birth_dt
    step = 0
    while step < 24:
        md_s = (lag_s + step * direction) % 12
        yrs = chara_dasha_years(md_s, natal_bodies)
        md_days = yrs * year_days
        nxt = cur + timedelta(days=md_days)
        if cur <= target_dt < nxt:
            ad_dir = 1 if md_s in forward_group else -1
            ad_days = md_days / 12.0
            ad_cur = cur
            for j in range(1, 13):
                ad_s = (md_s + j * ad_dir) % 12
                ad_nxt = ad_cur + timedelta(days=ad_days)
                if ad_cur <= target_dt < ad_nxt or j == 12:
                    return {
                        "MD_sign": md_s,
                        "AD_sign": ad_s,
                        "MD_lord": SIGN_LORDS[md_s],
                        "AD_lord": SIGN_LORDS[ad_s],
                    }
                ad_cur = ad_nxt
        cur = nxt
        step += 1
    return None


# ============================================================================
# 6. FROZEN SCORING RULES (v2)
#    Everything from the START marker near the top of this file down to the END
#    marker below feeds RULES_HASH. Any edit changes the hash, and
#    validate_engine.py then marks earlier holdout results as contaminated.
# ============================================================================

RULES_VERSION = "v2.0"

NATURAL_BENEFICS = {"Jupiter", "Venus", "Mercury", "Moon"}
KENDRAS = {4, 7, 10}
TRIKONAS = {5, 9}
TRISHADAYA = {3, 6, 11}
DUSTHANAS = {6, 8, 12}

# Classical Yogini nature: Mangala, Dhanya, Bhadrika, Siddha auspicious; the rest inauspicious.
YOGINI_STRESS = {
    "Mangala": 0.0, "Pingala": 1.0, "Dhanya": 0.0, "Bhramari": 1.0,
    "Bhadrika": 0.0, "Ulka": 1.0, "Siddha": 0.0, "Sankata": 1.0,
}

TRANSIT_MALEFIC_WEIGHT = {"Saturn": 1.0, "Rahu": 1.0, "Ketu": 1.0, "Mars": 0.8, "Sun": 0.4}
DEGREE_ORB = 2.0
ECLIPSE_ORB = 3.0
ECLIPSE_LOOKAROUND_DAYS = 30
LOCK_THRESHOLD = 0.67

BASELINE_WINDOW_DAYS = 30
BASELINE_STEP_DAYS = 15
BASELINE_END = datetime(2045, 12, 31)
FLAG_PERCENTILE = 85.0
TOP_PERCENTILE = 95.0

# Kalapurusha body map: house N and natural sign N share one zone, so no zone is structurally favoured.
KALAPURUSHA_ZONES = {
    1: "Head / brain / face",
    2: "Face / throat / neck / thyroid / mouth",
    3: "Shoulders / arms / hands / lungs / breath",
    4: "Chest / breasts / stomach",
    5: "Heart / upper abdomen / upper back",
    6: "Intestines / digestion",
    7: "Kidneys / lower back / pelvis",
    8: "Genitals / excretory / chronic & surgical",
    9: "Hips / thighs",
    10: "Knees / bones / joints / skin",
    11: "Calves / ankles / circulation",
    12: "Feet / sleep / left eye",
}


def house_from(sign_a, ref_sign):
    return ((sign_a - ref_sign) % 12) + 1


def badhaka_sign_for_lagna(lagna_sign):
    mod = lagna_sign % 3  # 0=Movable->11th, 1=Fixed->9th, 2=Dual->7th
    offset = 10 if mod == 0 else (8 if mod == 1 else 6)
    return (lagna_sign + offset) % 12


def parashari_aspects(planet_name, from_sign):
    """Signs aspected by planet_name from from_sign (7th for all; special aspects for Mars, Jupiter, Saturn, nodes)."""
    aspected = {(from_sign + 6) % 12}
    if planet_name == "Mars":
        aspected.update({(from_sign + 3) % 12, (from_sign + 7) % 12})
    elif planet_name in ("Jupiter", "Rahu", "Ketu"):
        aspected.update({(from_sign + 4) % 12, (from_sign + 8) % 12})
    elif planet_name == "Saturn":
        aspected.update({(from_sign + 2) % 12, (from_sign + 9) % 12})
    return aspected


def karaka_for_shift(shift, gender):
    """Bhavat-bhavam karaka used when a relative is read from a house of the native's chart."""
    if shift == 8:
        return "Sun"
    if shift == 3:
        return "Moon"
    if shift == 4:
        return "Jupiter"
    if shift == 6:
        return "Venus" if gender == "M" else "Jupiter"
    return None


def functional_nature(planet, lagna_sign, natal):
    """BPHS Ch.34 general rules. Returns (score, label) with label in Yogakaraka/Benefic/Neutral/Malefic."""
    if planet in ("Rahu", "Ketu"):
        node_sign = natal[planet]["sign"]
        disp_label = functional_nature(SIGN_LORDS[node_sign], lagna_sign, natal)[1]
        score = -1.0 + (1.0 if disp_label in ("Benefic", "Yogakaraka") else 0.0)
        h = house_from(node_sign, lagna_sign)
        if h in (1, 4, 5, 7, 9, 10) or h in TRISHADAYA:
            score += 0.5
        elif h in (8, 12):
            score -= 0.5
        label = "Benefic" if score >= 1 else ("Malefic" if score <= -1 else "Neutral")
        return score, label

    houses = {house_from(sg, lagna_sign) for sg in range(12) if SIGN_LORDS[sg] == planet}
    score = 0.0
    if 1 in houses:
        score += 2
    score += 2 * len(houses & TRIKONAS)
    score -= len(houses & TRISHADAYA)
    if 8 in houses and 1 not in houses and planet not in ("Sun", "Moon"):
        score -= 2
    if planet in NATURAL_BENEFICS and not (houses & ({1} | TRIKONAS)):
        score -= len(houses & KENDRAS)
    if (houses & KENDRAS) and (houses & TRIKONAS):
        return score, "Yogakaraka"
    label = "Benefic" if score >= 1 else ("Malefic" if score <= -1 else "Neutral")
    return score, label


def stress_weight(planet, lagna_sign, natal):
    """0 = supportive dasha lord, 1 = stressful. Dignity adjusts by 0.25 (exalted/own lowers, debilitated raises)."""
    _, label = functional_nature(planet, lagna_sign, natal)
    if label == "Malefic":
        w = 1.0
    elif label == "Neutral":
        w = 0.5
    else:
        w = 0.5 if house_from(natal[planet]["sign"], lagna_sign) in DUSTHANAS else 0.0
    dignity = natal[planet].get("dignity", "Neutral")
    if dignity in ("Exalted", "OwnSign"):
        w -= 0.25
    elif dignity == "Debilitated":
        w += 0.25
    return min(1.0, max(0.0, w))


def _yogini_name(label):
    return label.split("(")[0]


def dasha_component(natal, lagna_sign, dashas, a8_sign=None):
    systems = {}
    for key, title in (
        ("moon_vim", "Moon Vimshottari"),
        ("lagna_vim", "Lagna Vimshottari"),
        ("utpanna_vim", "Utpanna Vimshottari"),
    ):
        d = dashas[key]
        lords = [d["MD"], d["AD"], d["PD"]]
        ws = [stress_weight(p, lagna_sign, natal) for p in lords]
        systems[title] = (sum(ws) / 3.0, " - ".join(f"{p}({w:g})" for p, w in zip(lords, ws)))

    y = dashas["yogini"]
    ys = [YOGINI_STRESS[_yogini_name(y["MD"])], YOGINI_STRESS[_yogini_name(y["AD"])]]
    systems["Yogini"] = (sum(ys) / 2.0, f"{y['MD']}({ys[0]:g}) / {y['AD']}({ys[1]:g})")

    sh = dashas["shoola"]

    def shoola_flag(s):
        return 1.0 if (house_from(s, lagna_sign) in DUSTHANAS or (a8_sign is not None and s == a8_sign)) else 0.0

    sf = [shoola_flag(sh["MD_sign"]), shoola_flag(sh["AD_sign"])]
    systems["Jaimini Shoola"] = (sum(sf) / 2.0, f"{SIGNS[sh['MD_sign']]}({sf[0]:g}) / {SIGNS[sh['AD_sign']]}({sf[1]:g})")

    d_val = sum(v for v, _ in systems.values()) / len(systems)
    locks = sum(1 for v, _ in systems.values() if v >= LOCK_THRESHOLD)
    return d_val, locks, systems


def sensitive_points(natal, lagna_sign, shift, active_lords, gender):
    pts = []
    if shift == 0:
        pts += [("Lagna", natal["Ascendant"]["lon"]), ("Moon", natal["Moon"]["lon"]), ("Sun", natal["Sun"]["lon"])]
    else:
        pts.append((f"{shift + 1}H cusp", (natal["Ascendant"]["lon"] + 30.0 * shift) % 360.0))
        k = karaka_for_shift(shift, gender)
        if k:
            pts.append((f"Karaka {k}", natal[k]["lon"]))
    lord = SIGN_LORDS[lagna_sign]
    pts.append((f"Lord {lord}", natal[lord]["lon"]))
    for p in active_lords:
        pts.append((f"Dasha lord {p}", natal[p]["lon"]))
    seen, out = set(), []
    for name, lon in pts:
        key = round(lon, 4)
        if key not in seen:
            seen.add(key)
            out.append((name, lon))
    return out


def transit_component(natal, lagna_sign, shift, points, bav, start_dt, num_days, tz):
    step = 1 if num_days <= 31 else 3
    best_day = 0.0
    best_hits = {}
    for d in range(0, max(1, num_days), step):
        day = start_dt + timedelta(days=d, hours=12)
        tr = calc_positions(dt_to_jd(day, tz))
        day_sum = 0.0
        for tp, wt in TRANSIT_MALEFIC_WEIGHT.items():
            for name, lon in points:
                orb = ang_diff(tr[tp]["lon"], lon)
                if orb <= DEGREE_ORB:
                    hit = wt * (1.0 - orb / DEGREE_ORB)
                    day_sum += hit
                    key = (tp, name)
                    if key not in best_hits or hit > best_hits[key][0]:
                        best_hits[key] = (hit, orb, day, tr[tp]["lon"], lon)
        best_day = max(best_day, min(2.0, day_sum))
    t_deg = best_day / 2.0

    mid = start_dt + timedelta(days=(max(1, num_days) - 1) / 2.0, hours=12)
    trm = calc_positions(dt_to_jd(mid, tz))
    notes = []
    sat_sign = trm["Saturn"]["sign"]
    if shift == 0:
        h = house_from(sat_sign, natal["Moon"]["sign"])
        bad, ref = h in (12, 1, 2, 4, 8), "Moon"
    else:
        h = house_from(sat_sign, lagna_sign)
        bad, ref = h in (1, 8), f"{shift + 1}H"
    t_sat = 0.0
    if bad:
        bav_s = bav["Saturn"][sat_sign]
        t_sat = 1.0 if bav_s < 4 else 0.5
        notes.append(f"Saturn {h}H from {ref} in {SIGNS[sat_sign]} (BAV {bav_s}) -> {t_sat:g}")
    targets = {lagna_sign} | ({natal["Moon"]["sign"]} if shift == 0 else set())
    t_node = 1.0 if ({trm["Rahu"]["sign"], trm["Ketu"]["sign"]} & targets) else 0.0
    if t_node:
        notes.append("Rahu/Ketu axis on Lagna or Moon sign -> 1")
    t_sign = (t_sat + t_node) / 2.0

    t_ecl = 0.0
    for ec in find_nearby_eclipses(dt_to_jd(mid, tz), window_days=max(1, num_days) / 2.0 + ECLIPSE_LOOKAROUND_DAYS):
        for name, lon in points:
            orb = ang_diff(ec["lon"], lon)
            if orb <= ECLIPSE_ORB:
                t_ecl = 1.0
                notes.append(f"{ec['type']} {ec['dt'].strftime('%d %b %Y')} at {short_deg(ec['lon'])} on {name} (orb {orb:.2f}°)")
                break

    t_val = 0.5 * t_deg + 0.3 * t_sign + 0.2 * t_ecl
    parts = {"degree": t_deg, "sign": t_sign, "eclipse": t_ecl}
    return t_val, parts, best_hits, trm, notes


def protection_component(natal, lagna_sign, shift, dashas, trm):
    items = []
    moon_s = natal["Moon"]["sign"]
    j_s = trm["Jupiter"]["sign"]
    jh = house_from(j_s, moon_s)
    if jh in GOCHARA_VEDHA["Jupiter"]:
        vh = GOCHARA_VEDHA["Jupiter"][jh]
        if not any(house_from(trm[o]["sign"], moon_s) == vh for o in ("Sun", "Mars", "Mercury", "Venus", "Saturn")):
            items.append(f"Jupiter {jh}H from Moon with no vedha")
    targets = {lagna_sign} | ({moon_s} if shift == 0 else set())
    if j_s in targets or (parashari_aspects("Jupiter", j_s) & targets):
        items.append("Jupiter occupies or aspects the Lagna/Moon sign")
    vm = dashas["moon_vim"]
    if stress_weight(vm["MD"], lagna_sign, natal) == 0.0 and stress_weight(vm["AD"], lagna_sign, natal) == 0.0:
        items.append(f"MD {vm['MD']} and AD {vm['AD']} are both supportive lords")
    return len(items) / 3.0, items


def zone_component(natal, lagna_sign, dashas, trm, best_hits):
    z = {h: 0.0 for h in range(1, 13)}
    for tp, wt in TRANSIT_MALEFIC_WEIGHT.items():
        s = trm[tp]["sign"]
        z[house_from(s, lagna_sign)] += wt
        z[s + 1] += wt
    for (_, _), (hit, _, _, _, nlon) in best_hits.items():
        s = int(nlon // 30) % 12
        z[house_from(s, lagna_sign)] += hit
        z[s + 1] += hit
    vm = dashas["moon_vim"]
    for p in (vm["MD"], vm["AD"], vm["PD"]):
        w = stress_weight(p, lagna_sign, natal)
        if w > 0:
            s = natal[p]["sign"]
            z[house_from(s, lagna_sign)] += 0.5 * w
            z[s + 1] += 0.5 * w
    return sorted(z.items(), key=lambda kv: kv[1], reverse=True)


def combine_friction(d_val, t_val, p_val):
    """Dasha sets the ceiling, transit triggers within it, protection softens."""
    return d_val * (0.4 + 0.6 * t_val) * (1.0 - 0.3 * p_val)


def tier_label(pct):
    if pct >= TOP_PERCENTILE:
        return "TOP 5% of this chart"
    if pct >= FLAG_PERCENTILE:
        return "TOP 15% (elevated)"
    if pct >= 60.0:
        return "Above median"
    return "Baseline / quiet"


def evaluate_window(profile, start_dt, num_days=30, ref_house_shift=0):
    """Score [start_dt .. start_dt + num_days - 1]. ref_house_shift reads a relative from a house (8=9H father, 3=4H mother, 4=5H child, 6=7H spouse)."""
    birth_jd = dt_to_jd(profile["dob"], profile["tz"])
    natal = calc_positions(birth_jd, profile["lat"], profile["lon"])
    bav, sav, _ = compute_ashtakavarga(natal)
    special = compute_special_points(natal)
    lagna_sign = (natal["Ascendant"]["sign"] + ref_house_shift) % 12
    gender = profile.get("gender", "M")

    mid_dt = start_dt + timedelta(days=(max(1, num_days) - 1) / 2.0, hours=12)
    dashas = {
        "moon_vim": eval_vimshottari_at(profile["dob"], natal["Moon"]["lon"], mid_dt, nak_offset=0),
        "lagna_vim": eval_vimshottari_at(profile["dob"], natal["Ascendant"]["lon"], mid_dt, nak_offset=0),
        "utpanna_vim": eval_vimshottari_at(profile["dob"], natal["Moon"]["lon"], mid_dt, nak_offset=4),
        "yogini": eval_yogini_at(profile["dob"], natal["Moon"]["lon"], mid_dt),
        "shoola": eval_jaimini_shoola_at(profile["dob"], natal, mid_dt),
        "chara": eval_jaimini_chara_at(profile["dob"], natal, mid_dt),
    }
    a8 = special["arudhas"]["A8"] if ref_house_shift == 0 else None
    d_val, locks, systems = dasha_component(natal, lagna_sign, dashas, a8)

    vm = dashas["moon_vim"]
    active = []
    for p in (vm["MD"], vm["AD"], vm["PD"]):
        if p not in active:
            active.append(p)
    points = sensitive_points(natal, lagna_sign, ref_house_shift, active, gender)
    t_val, t_parts, best_hits, trm, t_notes = transit_component(
        natal, lagna_sign, ref_house_shift, points, bav, start_dt, num_days, profile["tz"]
    )
    p_val, p_items = protection_component(natal, lagna_sign, ref_house_shift, dashas, trm)
    friction = combine_friction(d_val, t_val, p_val)
    zones = zone_component(natal, lagna_sign, dashas, trm, best_hits) if ref_house_shift == 0 else []

    return {
        "profile": profile,
        "shift": ref_house_shift,
        "window": (start_dt, start_dt + timedelta(days=max(0, num_days - 1))),
        "natal": natal,
        "lagna_sign": lagna_sign,
        "special": special,
        "sav": sav,
        "dashas": dashas,
        "dasha_systems": systems,
        "dasha_value": d_val,
        "dasha_locks": locks,
        "transit_value": t_val,
        "transit_parts": t_parts,
        "transit_notes": t_notes,
        "degree_hits": sorted(best_hits.items(), key=lambda kv: kv[1][0], reverse=True),
        "protection_value": p_val,
        "protection_items": p_items,
        "friction": friction,
        "zones": zones,
    }

# <<< FROZEN RULES V2 END


# ============================================================================
# 7. PROFILES, BASELINE PERCENTILES, REPORTING & CLI (outside the frozen hash)
# ============================================================================

PROFILES = {
    "example": {
        "name": "Example Person", "dob": datetime(1990, 1, 1, 12, 0, 0), "tz": 5.5,
        "lat": 28.61, "lon": 77.21, "place": "New Delhi", "gender": "M",
    },
}

_MARK_START = "# >>> FROZEN " + "RULES V2 START"
_MARK_END = "# <<< FROZEN " + "RULES V2 END"
_CACHE_DIR = Path(__file__).resolve().parent / ".cache"
_BASELINE_MEM = {}


def rules_hash():
    src = Path(__file__).read_text(encoding="utf-8")
    a = src.index(_MARK_START)
    b = src.index(_MARK_END)
    return hashlib.sha256(src[a:b].encode("utf-8")).hexdigest()


def _profile_key(profile, shift):
    raw = f"{profile['dob'].isoformat()}|{profile['lat']}|{profile['lon']}|{profile['tz']}|{profile.get('gender', 'M')}|{shift}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def baseline_series(profile, ref_house_shift=0):
    """Lifetime distribution of 30-day windows (every 15 days, age 5 -> 2045) used for percentiles."""
    key = f"{_profile_key(profile, ref_house_shift)}_{rules_hash()[:12]}"
    if key in _BASELINE_MEM:
        return _BASELINE_MEM[key]
    path = _CACHE_DIR / f"baseline_{key}.json"
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
    else:
        data = []
        cur = datetime(profile["dob"].year + 5, 1, 1)
        while cur <= BASELINE_END:
            r = evaluate_window(profile, cur, BASELINE_WINDOW_DAYS, ref_house_shift)
            data.append({
                "start": cur.strftime("%Y-%m-%d"),
                "f": round(r["friction"], 6),
                "zones": [z for z, _ in r["zones"][:2]],
            })
            cur += timedelta(days=BASELINE_STEP_DAYS)
        _CACHE_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")
    out = {"series": data, "sorted": sorted(d["f"] for d in data)}
    _BASELINE_MEM[key] = out
    return out


def percentile(value, base):
    s = base["sorted"]
    v = round(value, 6)
    lo = bisect.bisect_left(s, v)
    hi = bisect.bisect_right(s, v)
    return 100.0 * (lo + 0.5 * (hi - lo)) / len(s)


def window_percentile(res):
    return percentile(res["friction"], baseline_series(res["profile"], res["shift"]))


def computed_score_10(pct):
    """Deterministic, zero-bias 0-10 Pandit Intensity Score mapped strictly from lifetime percentile."""
    if pct <= 50.0:
        val = 1.0 + 3.5 * (pct / 50.0)
    elif pct <= 85.0:
        val = 4.5 + 2.5 * ((pct - 50.0) / 35.0)
    elif pct <= 95.0:
        val = 7.0 + 1.5 * ((pct - 85.0) / 10.0)
    else:
        val = 8.5 + 1.3 * ((pct - 95.0) / 5.0)
    return round(min(9.9, max(1.0, val)), 1)


def print_single_report(res):
    p = res["profile"]
    w0, w1 = res["window"]
    natal = res["natal"]
    lag = res["lagna_sign"]
    pct = window_percentile(res)
    base = baseline_series(p, res["shift"])
    shift_note = "" if res["shift"] == 0 else f" | read from {res['shift'] + 1}H ({SIGNS[lag]} as Lagna)"

    print("=" * 92)
    print(f"JYOTISH ENGINE {RULES_VERSION} (rules {rules_hash()[:12]}) | {p['name']}{shift_note}")
    print(f"Window: {w0.strftime('%d %b %Y')} -> {w1.strftime('%d %b %Y')}")
    print("=" * 92)
    print(f"Lagna {fmt_deg(natal['Ascendant']['lon'])} | Moon {fmt_deg(natal['Moon']['lon'])}")
    unstable = check_birthtime_sensitivity(p)
    if unstable:
        print("Birth-time sensitivity (±2 min): " + ", ".join(f"{k} {v[0]}" for k, v in list(unstable.items())[:4]))
    natures = []
    for pl in ("Moon", "Sun", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu"):
        _, lab = functional_nature(pl, lag, natal)
        natures.append(f"{pl} {lab} ({stress_weight(pl, lag, natal):g})")
    print("Functional nature (BPHS Ch.34, stress weight): " + " | ".join(natures))

    print("\n1. DASHA STRESS (0 = supportive lords, 1 = stressful)")
    for title, (val, detail) in res["dasha_systems"].items():
        mark = "*" if val >= LOCK_THRESHOLD else " "
        print(f"  {mark} {title:20s} {val:4.2f}  {detail}")
    ch = res["dashas"]["chara"]
    print(f"    Jaimini Chara        (shown, not scored) {SIGNS[ch['MD_sign']]} / {SIGNS[ch['AD_sign']]}")
    print(f"    D = {res['dasha_value']:.2f} | systems at >= {LOCK_THRESHOLD}: {res['dasha_locks']}/5")

    print("\n2. TRANSIT TRIGGER")
    hits = res["degree_hits"][:5]
    if hits:
        for (tp, name), (hit, orb, when, tlon, nlon) in hits:
            print(f"    {tp} {short_deg(tlon)} on {name} ({short_deg(nlon)}), orb {orb:.2f}° around {when.strftime('%d %b %Y')}")
    else:
        print("    No malefic within 2° of a sensitive point")
    for n in res["transit_notes"]:
        print(f"    {n}")
    tp_ = res["transit_parts"]
    print(f"    T = 0.5×{tp_['degree']:.2f} + 0.3×{tp_['sign']:.2f} + 0.2×{tp_['eclipse']:.0f} = {res['transit_value']:.2f}")

    print("\n3. PROTECTION")
    for it in res["protection_items"] or ["None active"]:
        print(f"    {it}")
    print(f"    P = {res['protection_value']:.2f}")

    sc10 = computed_score_10(pct)
    print("\n4. RESULT (DETERMINISTIC COMPUTED SCORE & LIFETIME PERCENTILE)")
    print(f"    Friction F = D × (0.4 + 0.6T) × (1 − 0.3P) = {res['friction']:.3f}")
    print(f"    Computed Score: {sc10:4.1f} / 10.0  |  Percentile {pct:.0f} vs {len(base['sorted'])} windows -> {tier_label(pct)}")

    if res["zones"]:
        top = [(h, sc) for h, sc in res["zones"][:2]]
        print("\n5. BODY AREAS UNDER TRANSIT STRESS (Kalapurusha + Brihat Jataka 36-Drekkana)")
        for h, sc in top:
            print(f"    Kalapurusha {h:2d}: {KALAPURUSHA_ZONES[h]} ({sc:.2f})")
        if res["shift"] == 0:
            import jyotish_pandit_suite as jps
            drek = jps.compute_36_drekkana_scan(p, w0, max(1, (w1 - w0).days + 1))[:2]
            for d_item in drek:
                print(f"    36-Drekkana ({d_item['house']}H-D{d_item['decanate']}): {d_item['body_part']} (wt {d_item['score']:.2f})")
    return pct


FAMILY_COMBOS = {"example": [("example", 0, "Own chart")]}


def run_family_lock(focus, start_dt, num_days):
    rows = []
    for i, (pk, shift, label) in enumerate(FAMILY_COMBOS[focus]):
        r = evaluate_window(PROFILES[pk], start_dt, num_days, shift)
        if i == 0:
            pct = print_single_report(r)
        else:
            pct = window_percentile(r)
        rows.append((label, r, pct))
    print("\n6. FAMILY CROSS-CHECK (each chart against its own lifetime)")
    for label, r, pct in rows:
        vm = r["dashas"]["moon_vim"]
        sc10 = computed_score_10(pct)
        print(f"    {label:24s} Score {sc10:4.1f}/10 | F {r['friction']:.3f} | pct {pct:3.0f} | {tier_label(pct):22s} | {vm['MD']}-{vm['AD']}-{vm['PD']}")
    flagged = sum(1 for _, _, pct in rows if pct >= FLAG_PERCENTILE)
    mean_pct = sum(p for _, _, p in rows) / 3.0
    print(f"    Charts in top 15%: {flagged}/3 | Mean pct {mean_pct:.0f} | 3-Chart Score {computed_score_10(mean_pct):4.1f} / 10.0")


def run_timeline_scan(person_key, start_dt, end_dt, step_days=30, window_days=30):
    prof = PROFILES[person_key]
    print("=" * 112)
    print(f"TIMELINE SCAN {RULES_VERSION} (rules {rules_hash()[:12]}) | {prof['name']} | {start_dt:%Y-%m-%d} -> {end_dt:%Y-%m-%d}")
    print("=" * 112)
    print(f"{'START':10s} | {'MOON VIM MD-AD-PD':18s} | {'YOGINI AD':16s} | {'D':4s} | L | {'T':4s} | {'P':4s} | {'F':5s} | PCT | {'SCR':5s} | TOP ZONE")
    print("-" * 112)
    cur = start_dt
    while cur <= end_dt:
        r = evaluate_window(prof, cur, window_days)
        pct = window_percentile(r)
        sc10 = computed_score_10(pct)
        vm = r["dashas"]["moon_vim"]
        flag = "🔴" if pct >= TOP_PERCENTILE else ("🟠" if pct >= FLAG_PERCENTILE else ("🟡" if pct >= 60 else "🟢"))
        z = r["zones"][0][0] if r["zones"] else None
        zs = KALAPURUSHA_ZONES[z].split("/")[0].strip() if z else "-"
        print(
            f"{cur:%Y-%m-%d} | {vm['MD'][:3]}-{vm['AD'][:3]}-{vm['PD'][:3]:12s} | {r['dashas']['yogini']['AD'][:16]:16s} | "
            f"{r['dasha_value']:.2f} | {r['dasha_locks']} | {r['transit_value']:.2f} | {r['protection_value']:.2f} | "
            f"{r['friction']:.3f} | {pct:3.0f} | {sc10:4.1f}  | {flag} {zs}"
        )
        cur += timedelta(days=step_days)


def _pair_ayus(s1, s2):
    """BPHS Ch.43 Tri-Dwandwa modality rule: 0=Movable(Chara), 1=Fixed(Sthira), 2=Dual(Dwiswabhava)."""
    m1, m2 = s1 % 3, s2 % 3
    pair = {m1, m2}
    if m1 == m2:
        return "Purna (Full: 70-100+)" if m1 == 0 else ("Alpa (Short: 0-32)" if m1 == 1 else "Madhya (Middle: 32-70)")
    if pair == {0, 1}:
        return "Madhya (Middle: 32-70)"
    if pair == {0, 2}:
        return "Alpa (Short: 0-32)"
    return "Purna (Full: 70-100+)"  # Fixed + Dual


def run_ayurdaya_report(person_key, start_year=2026, end_year=2046):
    """Classical BPHS Ch.43-44 Ayurdaya (Three-Pairs + Kaksha-Vriddhi) & Maraka/Badhaka Threshold Windows."""
    prof = PROFILES[person_key]
    bjd = dt_to_jd(prof["dob"], prof["tz"])
    natal = calc_positions(bjd, prof["lat"], prof["lon"])
    sp = compute_special_points(natal)
    lag_s = natal["Ascendant"]["sign"]
    l1 = SIGN_LORDS[lag_s]
    l8 = SIGN_LORDS[(lag_s + 7) % 12]
    l2 = SIGN_LORDS[(lag_s + 1) % 12]
    l7 = SIGN_LORDS[(lag_s + 6) % 12]
    l12 = SIGN_LORDS[(lag_s + 11) % 12]
    bad_l = SIGN_LORDS[badhaka_sign_for_lagna(lag_s)]
    d22_s, d22_l = sp["22nd_drekkana_lagna"]

    # Approximate Hora Lagna from local sunrise (~06:15 local solar approximation via Sun longitude)
    hrs_from_6am = (prof["dob"].hour + prof["dob"].minute / 60.0) - 6.0
    hl_lon = (natal["Sun"]["lon"] + hrs_from_6am * 30.0) % 360.0
    hl_s = int(hl_lon // 30) % 12

    p1 = _pair_ayus(natal[l1]["sign"], natal[l8]["sign"])
    p2 = _pair_ayus(natal["Moon"]["sign"], natal["Saturn"]["sign"])
    p3 = _pair_ayus(lag_s, hl_s)
    vriddhi = []
    if natal["Saturn"]["dignity"] in ("Exalted", "OwnSign") and house_from(natal["Saturn"]["sign"], lag_s) in (1, 4, 7, 8, 10):
        vriddhi.append(f"Ayush-Karaka Saturn {natal['Saturn']['dignity']} in {house_from(natal['Saturn']['sign'], lag_s)}H (Kaksha-Vriddhi)")
    if house_from(natal[l1]["sign"], lag_s) in (1, 4, 5, 7, 9, 10) or natal[l1]["dignity"] in ("Exalted", "OwnSign"):
        vriddhi.append(f"Lagnesha {l1} strong in {house_from(natal[l1]['sign'], lag_s)}H ({natal[l1]['dignity']})")

    print("=" * 98)
    print(f"BPHS CH.43-44 AYURDAYA & MARAKA THRESHOLD ANALYSIS | {prof['name']}")
    print("=" * 98)
    print("Classical Tri-Dwandwa (Three-Pairs) Longevity Indication:")
    print(f"  * Pair 1 (Lagnesha {l1} [{SIGNS[natal[l1]['sign']]}] + 8L {l8} [{SIGNS[natal[l8]['sign']]}]) : {p1}")
    print(f"  * Pair 2 (Moon [{SIGNS[natal['Moon']['sign']]}] + Saturn [{SIGNS[natal['Saturn']['sign']]}])          : {p2}")
    print(f"  * Pair 3 (Lagna [{SIGNS[lag_s]}] + Hora Lagna [{SIGNS[hl_s]}])          : {p3}")
    for v in vriddhi:
        print(f"  * Kaksha-Vriddhi (Tier Elevation): {v}")
    print(f"\nStructural Maraka & Threshold Significators ({SIGNS[lag_s]} Lagna):")
    print(f"  * 2nd-Lord Maraka : {l2} | 7th-Lord Maraka : {l7} | Badhaka Lord : {bad_l}")
    print(f"  * 8th-Lord Randhra: {l8} | 12th-Lord Moksha: {l12} | 22nd Drekkana: {SIGNS[d22_s]} ({d22_l})")
    print("\nNote (BPHS Standard): Maraka / Dasha-Chhidra windows mark critical vitality thresholds")
    print("(Mrityu-tulya Kashta / potential transition gates), never deterministic death dates.\n")
    print(f"{'PEAK WINDOW':12s} | {'AGE':5s} | {'VIMSHOTTARI MD-AD-PD':22s} | {'YOGINI AD':16s} | {'PCT':3s} | {'SCORE':7s} | MARAKA/CHHIDRA LINK")
    print("-" * 98)

    maraka_set = {l2, l7, bad_l, l8, l12, d22_l}
    cur = datetime(start_year, 1, 1)
    end = datetime(end_year, 12, 31)
    while cur <= end:
        r = evaluate_window(prof, cur, 30)
        pct = window_percentile(r)
        vm = r["dashas"]["moon_vim"]
        links = [x for x in (vm["MD"], vm["AD"]) if x in maraka_set]
        if pct >= 80.0 and links:
            age = (cur - prof["dob"]).days / 365.2425
            sc10 = computed_score_10(pct)
            print(
                f"{cur:%Y-%m-%d}   | {age:4.1f}  | {vm['MD']}-{vm['AD']}-{vm['PD']:10s} | "
                f"{r['dashas']['yogini']['AD'][:16]:16s} | {pct:3.0f} | {sc10:4.1f}/10 | Active: {','.join(links)}"
            )
        cur += timedelta(days=45)


def main():
    parser = argparse.ArgumentParser(description="Parashari & Jaimini Jyotish Engine (v2, frozen rules)")
    parser.add_argument("--person", choices=sorted(PROFILES), default="example")
    parser.add_argument("--date", default="2026-12-14", help="Window start YYYY-MM-DD")
    parser.add_argument("--days", type=int, default=30, help="Window length in days")
    parser.add_argument("--family-lock", action="store_true", help="Cross-check the window across all three family charts")
    parser.add_argument("--focus", choices=["example"], default="example")
    parser.add_argument("--scan", action="store_true", help="Scan a timeline")
    parser.add_argument("--start", default="2026-01-01", help="Scan start YYYY-MM-DD")
    parser.add_argument("--end", default="2029-01-01", help="Scan end YYYY-MM-DD")
    parser.add_argument("--step", type=int, default=30, help="Scan step in days")
    parser.add_argument("--micro", action="store_true", help="TIMESCALE 1 (1-10 days): 2-Axis Daily Micro-Pulse, AM/Mid/Eve curve, Rahu Kaal & H/F/W/M headwinds")
    parser.add_argument("--meso", action="store_true", help="TIMESCALE 2 (2-10 weeks): Undiluted Acute Transit-Cluster vs Outpatient/12H Cushion diagnostic")
    parser.add_argument("--ayurdaya", action="store_true", help="Run BPHS Ch.43-44 Ayurdaya & Maraka threshold analysis")
    parser.add_argument("--shadbala", action="store_true", help="Run Sripati Bhava Chalit, 6-fold Shadbala & Vimshopaka Bala")
    parser.add_argument("--drekkana", action="store_true", help="Run Brihat Jataka 36-Drekkana anatomical body scan")
    parser.add_argument("--domain-scan", action="store_true", help="Run 6-domain Gain & Risk scan (Career, Wealth, Marriage, Children, Travel, Health)")
    parser.add_argument("--domain", choices=["all", "career", "wealth_property", "marriage_home", "children", "foreign_travel", "health_trauma"], default="all")
    parser.add_argument("--varshaphala", type=int, default=0, help="Run Tajika Varshaphala Solar Return & Mudda Dasha for YEAR (e.g. 2026)")
    parser.add_argument("--rectify", action="store_true", help="Run BPHS Pranapada, Kunda & Cancer-vs-Leo multi-domain rectification audit")
    parser.add_argument("--prashna", nargs="?", const="now", default=None, help="Run Live Prashna Kundali ('now' or 'YYYY-MM-DD HH:MM')")
    parser.add_argument("--rules-hash", action="store_true", help="Print the frozen rules hash and exit")
    args = parser.parse_args()

    if args.rules_hash:
        import jyotish_pandit_suite as jps
        print(f"{RULES_VERSION} {rules_hash()} | PanditSuite {jps.SUITE_VERSION} {jps.suite_hash()}")
    elif args.micro:
        import jyotish_pandit_suite as jps
        n_d = args.days if "--days" in sys.argv else 8
        jps.print_micro_report(PROFILES[args.person], datetime.strptime(args.date, "%Y-%m-%d"), n_d)
    elif args.meso:
        import jyotish_pandit_suite as jps
        n_d = args.days if "--days" in sys.argv else 35
        jps.print_meso_report(PROFILES[args.person], datetime.strptime(args.date, "%Y-%m-%d"), n_d)
    elif args.shadbala:
        import jyotish_pandit_suite as jps
        jps.print_shadbala_chalit_report(PROFILES[args.person])
    elif args.drekkana:
        import jyotish_pandit_suite as jps
        jps.print_drekkana_report(PROFILES[args.person], datetime.strptime(args.date, "%Y-%m-%d"), args.days)
    elif args.domain_scan:
        import jyotish_pandit_suite as jps
        jps.print_domain_scan(
            PROFILES[args.person],
            datetime.strptime(args.start, "%Y-%m-%d"),
            datetime.strptime(args.end, "%Y-%m-%d"),
            args.step,
            args.domain,
        )
    elif args.varshaphala:
        import jyotish_pandit_suite as jps
        jps.print_varshaphala_report(PROFILES[args.person], args.varshaphala)
    elif args.rectify:
        import jyotish_pandit_suite as jps
        jps.print_rectification_audit(PROFILES[args.person])
    elif args.prashna is not None:
        import jyotish_pandit_suite as jps
        pdt = datetime.now() if args.prashna == "now" else datetime.strptime(args.prashna, "%Y-%m-%d %H:%M")
        jps.print_prashna_report(PROFILES[args.person], pdt)
    elif args.ayurdaya:
        s_yr = int(args.start[:4])
        e_yr = int(args.end[:4])
        run_ayurdaya_report(args.person, s_yr, e_yr)
    elif args.scan:
        run_timeline_scan(
            args.person,
            datetime.strptime(args.start, "%Y-%m-%d"),
            datetime.strptime(args.end, "%Y-%m-%d"),
            args.step,
        )
    elif args.family_lock:
        run_family_lock(args.focus, datetime.strptime(args.date, "%Y-%m-%d"), args.days)
    else:
        res = evaluate_window(PROFILES[args.person], datetime.strptime(args.date, "%Y-%m-%d"), args.days)
        print_single_report(res)


if __name__ == "__main__":
    main()
