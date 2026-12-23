#!/usr/bin/env python3
"""
Classical Pandit Workstation & Multi-Domain Scan Suite (v3.0)
==============================================================
Pure Textbook Shastra Modules Extending jyotish_master_engine.py
(Zero Hardcoded Dates, Zero Retrospective Event Fitting).

Implements the 6 Advanced Pandit Modules:
  1. Sripati Bhava Chalit (Quadrant Trisection) + BPHS Ch.27 6-Fold Shadbala (Rupas)
     + Shadvarga / Dashavarga Vimshopaka Bala (20-point scale)
  2. Varahamihira's Brihat Jataka (Ch.5 v.24-25) 36-Drekkana Anatomical Body Map
     + Classical Naisargika Roga Karaka & D6 Shashthamsha Cross-Check
  3. 6-Domain Gain & Risk Scanner (Career, Wealth/Property + Indu Lagna,
     Marriage/Home, Children, Foreign Travel, Health/Trauma) — Dual 0-10 Scores
  4. Annual Tajika Varshaphala (Exact Solar Return, Muntha, Varsheshvara Candidates,
     Tajika Ithasala/Ishrafa Yogas, and 1-Year Vimshottari Mudda Dasha)
  5. Mathematical Birth-Time Rectification Audit (BPHS Pranapada Lagna, Kunda,
     Varga Cusp Corridor, and Comparison with the neighbouring sign)
  6. Live Prashna Kundali (Horary Chart + Janma-Prashna Samvad + Applying Aspects)
"""

import hashlib
import math
from datetime import datetime, timedelta
from pathlib import Path

import swisseph as swe

import jyotish_master_engine as jme

SUITE_VERSION = "v3.0"

# >>> FROZEN PANDIT SUITE V3 START

# BPHS Ch.27 Deep Exaltation Points (Sidereal Degrees 0..360)
DEEP_EXALT_LON = {
    "Sun": 10.0,         # Aries 10°
    "Moon": 33.0,        # Taurus 3°
    "Mars": 298.0,       # Capricorn 28°
    "Mercury": 165.0,    # Virgo 15°
    "Jupiter": 95.0,     # Cancer 5°
    "Venus": 357.0,      # Pisces 27°
    "Saturn": 200.0,     # Libra 20°
}

MOOLATRIKONA = {
    "Sun": (4, 0.0, 20.0),       # Leo 0-20°
    "Moon": (1, 3.0, 30.0),      # Taurus 3-30°
    "Mars": (0, 0.0, 12.0),      # Aries 0-12°
    "Mercury": (5, 15.0, 20.0),  # Virgo 15-20°
    "Jupiter": (8, 0.0, 10.0),   # Sagittarius 0-10°
    "Venus": (6, 0.0, 15.0),     # Libra 0-15°
    "Saturn": (10, 0.0, 20.0),   # Aquarius 0-20°
}

NATURAL_FRIENDS = {
    "Sun":     {"Moon", "Mars", "Jupiter"},
    "Moon":    {"Sun", "Mercury"},
    "Mars":    {"Sun", "Moon", "Jupiter"},
    "Mercury": {"Sun", "Venus"},
    "Jupiter": {"Sun", "Moon", "Mars"},
    "Venus":   {"Mercury", "Saturn"},
    "Saturn":  {"Mercury", "Venus"},
}

NATURAL_ENEMIES = {
    "Sun":     {"Venus", "Saturn"},
    "Moon":    set(),
    "Mars":    {"Mercury"},
    "Mercury": {"Moon"},
    "Jupiter": {"Mercury", "Venus"},
    "Venus":   {"Sun", "Moon"},
    "Saturn":  {"Sun", "Moon", "Mars"},
}

NAISARGIKA_BALA = {
    "Sun": 60.00, "Moon": 51.43, "Venus": 42.86, "Jupiter": 34.29,
    "Mercury": 25.71, "Mars": 17.14, "Saturn": 8.57,
}

MEAN_DAILY_SPEED = {
    "Mars": 0.5240, "Mercury": 1.3833, "Jupiter": 0.0831, "Venus": 1.2000, "Saturn": 0.0335,
}

BPHS_MIN_RUPAS = {
    "Sun": 5.0, "Moon": 6.0, "Mars": 5.0, "Mercury": 7.0,
    "Jupiter": 6.5, "Venus": 5.5, "Saturn": 5.0,
}

VARA_LORDS = ["Monday:Moon", "Tuesday:Mars", "Wednesday:Mercury", "Thursday:Jupiter",
              "Friday:Venus", "Saturday:Saturn", "Sunday:Sun"]
CHALDEAN_ORDER = ["Sun", "Venus", "Mercury", "Moon", "Saturn", "Jupiter", "Mars"]

# Kalidasa Uttara Kalamrita Indu Lagna Kalas
INDU_KALAS = {
    "Sun": 30, "Moon": 16, "Mars": 6, "Mercury": 8, "Jupiter": 10, "Venus": 12, "Saturn": 1,
}

# Varahamihira Brihat Jataka Ch.5 v.24-25 Exact 36-Drekkana Anatomical Table:
# (House 1..12, Decanate 1..3) -> Exact Classical Body Part (2..6 = Right side, 8..12 = Left side)
BRIHAT_JATAKA_36_DREKKANA = {
    # 1st Drekkana (0°-10°): Head & Face
    (1, 1): "Head / Cranium / Brain",
    (2, 1): "Right Eye",
    (3, 1): "Right Ear",
    (4, 1): "Right Nostril / Sinus",
    (5, 1): "Right Cheek / Face",
    (6, 1): "Right Jaw / Teeth",
    (7, 1): "Mouth / Tongue / Lips",
    (8, 1): "Left Jaw / Teeth",
    (9, 1): "Left Cheek / Face",
    (10, 1): "Left Nostril / Sinus",
    (11, 1): "Left Ear",
    (12, 1): "Left Eye",
    # 2nd Drekkana (10°-20°): Neck, Shoulders, Arms, Chest & Upper Organs
    (1, 2): "Neck / Throat / Thyroid",
    (2, 2): "Right Shoulder / Collarbone",
    (3, 2): "Right Arm / Forearm / Hand",
    (4, 2): "Right Side of Chest / Ribs",
    (5, 2): "Right Cardiac / Upper Stomach",
    (6, 2): "Right Lung / Liver / Epigastrium",
    (7, 2): "Navel / Mid-Abdomen",
    (8, 2): "Left Abdomen / Spleen / Pancreas",
    (9, 2): "Left Heart / Cardiac Ventricle",
    (10, 2): "Left Side of Chest / Ribs",
    (11, 2): "Left Shoulder / Collarbone",
    (12, 2): "Left Arm / Forearm / Hand",
    # 3rd Drekkana (20°-30°): Pelvis, Kidneys, Thighs, Knees, Calves & Feet
    (1, 3): "Pelvis / Urinary Bladder",
    (2, 3): "Urinary / Generative Tract",
    (3, 3): "Right Groin / Lower Quadrant",
    (4, 3): "Right Thigh",
    (5, 3): "Right Knee",
    (6, 3): "Right Calf / Shin",
    (7, 3): "Lumbar Spine / Kidneys / Lower Back",
    (8, 3): "Left Calf / Sciatic Tract",
    (9, 3): "Left Knee",
    (10, 3): "Left Thigh",
    (11, 3): "Left Groin / Left Kidney-Ureter",
    (12, 3): "Feet / Ankles / Sleep Bed (Shayana)",
}

ROGA_TISSUE_KARAKA = {
    "Sun": "Heart / Core Agni / Bone Vitality",
    "Moon": "Fluids / Lungs / Autonomic-Thermal",
    "Mars": "Acute Inflammation / Trauma-Fracture / Surgery / Pitta-Acid",
    "Mercury": "Thyroid-Endocrine / Nerves / Throat-Airways",
    "Jupiter": "Liver / Assimilation / Enteric-Glycemic",
    "Venus": "Renal-Kidneys / Urinary / Reproductive",
    "Saturn": "Bones / Knees-Joints / Chronic Compression (Vata)",
    "Rahu": "Viral / Atypical Surge / Diagnostic Obscurity",
    "Ketu": "Sudden Chills / Catabolic Drop / Subtle Infection",
}


# ============================================================================
# MODULE 1: SRIPATI BHAVA CHALIT & QUANTITATIVE SHADBALA / VIMSHOPAKA BALA
# ============================================================================

def _arc_fwd(a, b):
    return (b - a) % 360.0


def compute_sripati_bhava(jd, lat, lon_geo):
    """Exact Sripati Paddhati quadrant trisection from Sidereal Ascendant and MC."""
    _, ascmc = swe.houses_ex(jd, lat, lon_geo, b"P", swe.FLG_SIDEREAL)
    asc = ascmc[0] % 360.0
    mc = ascmc[1] % 360.0
    desc = (asc + 180.0) % 360.0
    ic = (mc + 180.0) % 360.0

    madhyas = [0.0] * 12
    # Quadrant 1: 1H (Asc) -> 4H (IC)
    q1 = _arc_fwd(asc, ic) / 3.0
    madhyas[0] = asc
    madhyas[1] = (asc + q1) % 360.0
    madhyas[2] = (asc + 2.0 * q1) % 360.0
    # Quadrant 2: 4H (IC) -> 7H (Desc)
    q2 = _arc_fwd(ic, desc) / 3.0
    madhyas[3] = ic
    madhyas[4] = (ic + q2) % 360.0
    madhyas[5] = (ic + 2.0 * q2) % 360.0
    # Quadrant 3: 7H (Desc) -> 10H (MC)
    q3 = _arc_fwd(desc, mc) / 3.0
    madhyas[6] = desc
    madhyas[7] = (desc + q3) % 360.0
    madhyas[8] = (desc + 2.0 * q3) % 360.0
    # Quadrant 4: 10H (MC) -> 1H (Asc)
    q4 = _arc_fwd(mc, asc) / 360.0 * 360.0 / 3.0
    madhyas[9] = mc
    madhyas[10] = (mc + q4) % 360.0
    madhyas[11] = (mc + 2.0 * q4) % 360.0

    # Bhava Sandhi[i] = start of House (i+1) = midpoint from Madhya[i-1] to Madhya[i]
    sandhis = [0.0] * 12
    for i in range(12):
        prev_m = madhyas[(i - 1) % 12]
        span = _arc_fwd(prev_m, madhyas[i])
        sandhis[i] = (prev_m + span / 2.0) % 360.0

    return {"madhyas": madhyas, "sandhis": sandhis, "asc": asc, "mc": mc}


def chalit_house_of(lon, sandhis):
    lon = lon % 360.0
    for i in range(12):
        s_start = sandhis[i]
        s_end = sandhis[(i + 1) % 12]
        if _arc_fwd(s_start, lon) < _arc_fwd(s_start, s_end):
            return i + 1
    return 1


def _local_sunrise_sunset(jd_birth, lat, lon_geo):
    jd_search = jd_birth - 1.2
    sunrise_prev = jd_birth - 0.25
    sunrise_next = jd_birth + 0.75
    cur = jd_search
    rises = []
    for _ in range(4):
        res, tret = swe.rise_trans(cur, swe.SUN, swe.CALC_RISE | swe.BIT_DISC_CENTER, (lon_geo, lat, 0.0))
        if res == 0:
            rises.append(tret[0])
            cur = tret[0] + 0.5
        else:
            break
    for r in rises:
        if r <= jd_birth:
            sunrise_prev = r
        elif r > jd_birth:
            sunrise_next = r
            break
    res_s, tret_s = swe.rise_trans(sunrise_prev, swe.SUN, swe.CALC_SET | swe.BIT_DISC_CENTER, (lon_geo, lat, 0.0))
    sunset = tret_s[0] if res_s == 0 else (sunrise_prev + 0.5)
    return sunrise_prev, sunset, sunrise_next


def _extra_varga_sign(lon, div):
    """D16 (Shodashamsha) and D60 (Shashtiamsha) per BPHS Ch.6."""
    s = int(lon // 30.0) % 12
    d = lon % 30.0
    if div == 16:
        part = min(int(d // (30.0 / 16.0)), 15)
        mod = s % 3
        start = 0 if mod == 0 else (4 if mod == 1 else 8)
        return (start + part) % 12
    if div == 60:
        part = min(int(d * 2.0), 59)
        return (s + part) % 12
    return jme.varga_sign(lon, f"D{div}")


def _panchadha_virupa(planet, sign_idx, lon_in_d1, d1_signs, is_d1=False):
    if is_d1 and planet in MOOLATRIKONA:
        ms, d0, d1 = MOOLATRIKONA[planet]
        if sign_idx == ms and d0 <= (lon_in_d1 % 30.0) < d1:
            return 45.0, 18.0
    lord = jme.SIGN_LORDS[sign_idx]
    if lord == planet:
        return 30.0, 15.0
    nat_rel = 1 if lord in NATURAL_FRIENDS[planet] else (-1 if lord in NATURAL_ENEMIES[planet] else 0)
    dist = ((d1_signs[lord] - d1_signs[planet]) % 12) + 1
    temp_rel = 1 if dist in (2, 3, 4, 10, 11, 12) else -1
    tot = nat_rel + temp_rel
    if tot >= 2:
        return 22.5, 15.0   # Adhimitra
    if tot == 1:
        return 15.0, 10.0   # Mitra
    if tot == 0:
        return 7.5, 7.0     # Sama
    if tot == -1:
        return 3.75, 5.0    # Shatru
    return 1.875, 2.0       # Adhishatru


def _bphs_drik_unit(angle):
    """Continuous BPHS Ch.26 Drishti Virupa (0..60) from aspecting to aspected longitude."""
    a = angle % 360.0
    if a < 30.0 or a >= 300.0:
        return 0.0
    if a < 60.0:
        return (a - 30.0) / 2.0
    if a < 90.0:
        return (a - 60.0) + 15.0
    if a < 120.0:
        return (120.0 - a) / 2.0 + 30.0
    if a < 150.0:
        return 150.0 - a
    if a < 180.0:
        return (a - 150.0) * 2.0
    return (300.0 - a) / 2.0


def compute_shadbala_and_chalit(profile):
    """Compute Sripati Bhava Chalit, 6-fold BPHS Shadbala (Rupas), and Shadvarga/Dashavarga Vimshopaka."""
    bjd = jme.dt_to_jd(profile["dob"], profile["tz"])
    natal = jme.calc_positions(bjd, profile["lat"], profile["lon"])
    chalit = compute_sripati_bhava(bjd, profile["lat"], profile["lon"])
    sr_prev, sset, sr_next = _local_sunrise_sunset(bjd, profile["lat"], profile["lon"])
    is_day = sr_prev <= bjd <= sset

    lag_s = natal["Ascendant"]["sign"]
    d1_signs = {p: natal[p]["sign"] for p, _ in jme.PLANET_IDS}
    vargas = jme.compute_all_vargas(natal)

    # Declinations for Ayana Bala
    decl = {}
    for pname, pid in jme.PLANET_IDS:
        eq, _ = swe.calc_ut(bjd, pid, swe.FLG_MOSEPH | swe.FLG_EQUATORIAL)
        decl[pname] = eq[1]

    # Vara & Hora lords from exact local sunrise
    sr_dt_local = jme.jd_to_dt(sr_prev, profile["tz"])
    vara_lord = VARA_LORDS[sr_dt_local.weekday()].split(":")[1]
    hora_idx = int(((bjd - sr_prev) * 24.0) // 1.0)
    start_ch = CHALDEAN_ORDER.index(vara_lord)
    hora_lord = CHALDEAN_ORDER[(start_ch + max(0, hora_idx)) % 7]

    # Masa & Abda lords (solar month sign lord & birth year sunrise weekday lord)
    masa_lord = jme.SIGN_LORDS[natal["Sun"]["sign"]]
    ny_jd = swe.julday(profile["dob"].year, 1, 1, 1.5)
    abda_lord = VARA_LORDS[jme.jd_to_dt(ny_jd, profile["tz"]).weekday()].split(":")[1]

    # Tribhaga lord
    if is_day:
        frac = (bjd - sr_prev) / max(1e-6, (sset - sr_prev))
        tribhaga_p = "Mercury" if frac < 1 / 3 else ("Sun" if frac < 2 / 3 else "Saturn")
    else:
        frac = (bjd - sset) / max(1e-6, (sr_next - sset))
        tribhaga_p = "Moon" if frac < 1 / 3 else ("Venus" if frac < 2 / 3 else "Mars")

    # Midday / Midnight distance for Nathonnatha Bala
    midday = (sr_prev + sset) / 2.0
    midnight = (sset + sr_next) / 2.0
    dist_midnight_hrs = min(abs(bjd - midnight), abs(bjd - (midnight - 1.0))) * 24.0
    nathonnatha_day = min(60.0, max(0.0, dist_midnight_hrs * 5.0))

    # Waxing vs waning Moon phase (0..180)
    elong = jme.ang_diff(natal["Moon"]["lon"], natal["Sun"]["lon"])
    paksha_benefic = elong / 3.0  # 0..60

    shadbala = {}
    chalit_map = {}
    for pname in ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu"]:
        lon = natal[pname]["lon"]
        rh = jme.house_from(natal[pname]["sign"], lag_s)
        ch = chalit_house_of(lon, chalit["sandhis"])
        chalit_map[pname] = {"rashi_house": rh, "chalit_house": ch, "shifted": rh != ch}

    for pname, _ in jme.PLANET_IDS:
        lon = natal[pname]["lon"]
        s = natal[pname]["sign"]
        d_in_s = lon % 30.0
        ch_h = chalit_map[pname]["chalit_house"]

        # 1. Sthana Bala
        uchcha = (180.0 - jme.ang_diff(lon, DEEP_EXALT_LON[pname])) / 3.0
        sapta = 0.0
        for vn in ("D1", "D2", "D3", "D7", "D9", "D12", "D30"):
            vs = vargas[vn][pname]
            vir, _ = _panchadha_virupa(pname, vs, lon, d1_signs, is_d1=(vn == "D1"))
            sapta += vir
        d9_s = vargas["D9"][pname]
        if pname in ("Moon", "Venus"):
            ojha = (15.0 if s % 2 == 1 else 0.0) + (15.0 if d9_s % 2 == 1 else 0.0)
        else:
            ojha = (15.0 if s % 2 == 0 else 0.0) + (15.0 if d9_s % 2 == 0 else 0.0)
        kendradi = 60.0 if ch_h in (1, 4, 7, 10) else (30.0 if ch_h in (2, 5, 8, 11) else 15.0)
        dec = int(d_in_s // 10.0) + 1
        drek_b = 15.0 if (
            (pname in ("Sun", "Mars", "Jupiter") and dec == 1)
            or (pname in ("Mercury", "Saturn") and dec == 2)
            or (pname in ("Moon", "Venus") and dec == 3)
        ) else 0.0
        sthana = uchcha + sapta + ojha + kendradi + drek_b

        # 2. Dig Bala
        zero_pt = {
            "Jupiter": (chalit["asc"] + 180.0) % 360.0,
            "Mercury": (chalit["asc"] + 180.0) % 360.0,
            "Sun": (chalit["mc"] + 180.0) % 360.0,
            "Mars": (chalit["mc"] + 180.0) % 360.0,
            "Saturn": chalit["asc"],
            "Moon": chalit["mc"],
            "Venus": chalit["mc"],
        }[pname]
        dig = jme.ang_diff(lon, zero_pt) / 3.0

        # 3. Kala Bala
        if pname == "Mercury":
            nath = 60.0
        elif pname in ("Sun", "Jupiter", "Venus"):
            nath = nathonnatha_day
        else:
            nath = 60.0 - nathonnatha_day

        is_waxing = ((natal["Moon"]["lon"] - natal["Sun"]["lon"]) % 360.0) < 180.0
        nat_ben = pname in ("Jupiter", "Venus") or (pname == "Moon" and is_waxing) or (pname == "Mercury" and not natal["Mercury"]["combust"])
        paksha = paksha_benefic if nat_ben else (60.0 - paksha_benefic)
        if pname == "Moon":
            paksha *= 2.0
        trib = (60.0 if pname == "Jupiter" else 0.0) + (60.0 if pname == tribhaga_p else 0.0)
        vmha = (
            (15.0 if pname == abda_lord else 0.0)
            + (30.0 if pname == masa_lord else 0.0)
            + (45.0 if pname == vara_lord else 0.0)
            + (60.0 if pname == hora_lord else 0.0)
        )
        # Ayana Bala from declination (-24..+24)
        dec_val = decl[pname]
        if pname == "Mercury":
            ayana = (24.0 + abs(dec_val)) * 1.25
        elif pname in ("Sun", "Mars", "Jupiter", "Venus"):
            ayana = max(0.0, min(60.0, (24.0 + dec_val) * 1.25))
            if pname == "Sun":
                ayana *= 2.0
        else:
            ayana = max(0.0, min(60.0, (24.0 - dec_val) * 1.25))
        kala = nath + paksha + trib + vmha + ayana

        # 4. Chesta Bala
        if pname == "Sun":
            chesta = ayana / 2.0
        elif pname == "Moon":
            chesta = paksha / 2.0
        else:
            spd = natal[pname]["speed"]
            m_spd = MEAN_DAILY_SPEED[pname]
            if spd < 0:
                chesta = 60.0  # Vakra (Retrograde) carries peak Chesta Bala in BPHS!
            elif abs(spd) < 0.10 * m_spd:
                chesta = 15.0  # Vikala / Stationary
            elif spd < 0.85 * m_spd:
                chesta = 22.5  # Manda
            elif spd <= 1.25 * m_spd:
                chesta = 35.0  # Sama
            else:
                chesta = 45.0  # Chara / Atichara

        # 5. Naisargika Bala
        naisargika = NAISARGIKA_BALA[pname]

        # 6. Drik Bala
        drik = 0.0
        for ap, _ in jme.PLANET_IDS:
            if ap == pname:
                continue
            ang = (lon - natal[ap]["lon"]) % 360.0
            base_dr = _bphs_drik_unit(ang)
            # Special full aspect overrides (Mars 4/8, Jupiter 5/9, Saturn 3/10)
            if ap == "Mars" and (90.0 <= ang < 120.0 or 210.0 <= ang < 240.0):
                base_dr = 60.0
            elif ap == "Jupiter" and (120.0 <= ang < 150.0 or 240.0 <= ang < 270.0):
                base_dr = 60.0
            elif ap == "Saturn" and (60.0 <= ang < 90.0 or 270.0 <= ang < 300.0):
                base_dr = 60.0
            ap_ben = ap in ("Jupiter", "Venus") or (ap == "Moon" and is_waxing) or (ap == "Mercury" and not natal["Mercury"]["combust"])
            drik += (base_dr / 4.0) if ap_ben else -(base_dr / 4.0)

        total_virupas = sthana + dig + kala + chesta + naisargika + drik
        rupas = total_virupas / 60.0
        req = BPHS_MIN_RUPAS[pname]

        # Shadvarga & Dashavarga Vimshopaka Bala (0..20 scale)
        shad_w = [("D1", 6.0), ("D2", 2.0), ("D3", 4.0), ("D9", 5.0), ("D12", 2.0), ("D30", 1.0)]
        dasha_w = [("D1", 3.0), ("D2", 1.5), ("D3", 1.5), ("D7", 1.5), ("D9", 3.0),
                   ("D10", 1.5), ("D12", 1.5), ("D16", 2.0), ("D30", 1.5), ("D60", 3.0)]
        vim_shad = 0.0
        for vn, vw in shad_w:
            vs = vargas[vn][pname]
            if s == jme.EXALT_SIGN[pname] and vn == "D1":
                pts20 = 20.0
            elif vs == jme.EXALT_SIGN[pname]:
                pts20 = 20.0
            else:
                _, pts20 = _panchadha_virupa(pname, vs, lon, d1_signs, is_d1=(vn == "D1"))
            vim_shad += vw * (pts20 / 20.0)

        vim_dasha = 0.0
        for vn, vw in dasha_w:
            div_n = int(vn[1:])
            vs = vargas[vn][pname] if vn in vargas else _extra_varga_sign(lon, div_n)
            if vs == jme.EXALT_SIGN[pname]:
                pts20 = 20.0
            else:
                _, pts20 = _panchadha_virupa(pname, vs, lon, d1_signs, is_d1=(vn == "D1"))
            vim_dasha += vw * (pts20 / 20.0)

        shadbala[pname] = {
            "sthana": round(sthana, 1),
            "dig": round(dig, 1),
            "kala": round(kala, 1),
            "chesta": round(chesta, 1),
            "naisargika": round(naisargika, 1),
            "drik": round(drik, 1),
            "virupas": round(total_virupas, 1),
            "rupas": round(rupas, 2),
            "min_rupas": req,
            "ratio_pct": round(100.0 * rupas / req, 1),
            "vimshopaka_shadvarga": round(vim_shad, 2),
            "vimshopaka_dashavarga": round(vim_dasha, 2),
        }

    return {
        "profile": profile,
        "natal": natal,
        "chalit": chalit,
        "chalit_map": chalit_map,
        "shadbala": shadbala,
        "vara_lord": vara_lord,
        "hora_lord": hora_lord,
        "is_day_birth": is_day,
    }


# ============================================================================
# MODULE 2: BRIHAT JATAKA 36-DREKKANA ANATOMICAL & PATHOLOGY SCANNER
# ============================================================================

def compute_36_drekkana_scan(profile, start_dt, num_days=30):
    """
    Pure classical Varahamihira Brihat Jataka (Ch.5 v.24-25) 36-Drekkana body scanner.
    Combines:
      1. Exact (<1.5°) malefic conj/opp onto natal planets -> lights up that natal planet's (House, Decanate)
      2. Combust/Retrograde Dasha/Karaka organ affliction (e.g. combust 3L Mercury -> Neck/Thyroid)
      3. Low-BAV / malefic-afflicted slow transit (House, Decanate)
    """
    bjd = jme.dt_to_jd(profile["dob"], profile["tz"])
    natal = jme.calc_positions(bjd, profile["lat"], profile["lon"])
    bav, _, _ = jme.compute_ashtakavarga(natal)
    lag_s = natal["Ascendant"]["sign"]

    mid_dt = start_dt + timedelta(days=max(0, num_days - 1) / 2.0, hours=12)
    vm = jme.eval_vimshottari_at(profile["dob"], natal["Moon"]["lon"], mid_dt)
    active_lords = {vm["MD"], vm["AD"], vm["PD"]}

    cell_scores = {}  # (house, dec) -> {"score": float, "reasons": set()}
    step = 1 if num_days <= 31 else 3

    def add_cell(h, dec, pts, reason):
        rec = cell_scores.setdefault((h, dec), {"score": 0.0, "reasons": set()})
        rec["score"] = max(rec["score"], pts) if reason in rec["reasons"] else rec["score"] + pts
        rec["reasons"].add(reason)

    # Precompute natal (house, decanate) for every natal planet + Lagna
    natal_cells = {}
    for np_name, info in natal.items():
        nh = jme.house_from(info["sign"], lag_s)
        ndec = min(int((info["lon"] % 30.0) // 10.0) + 1, 3)
        natal_cells[np_name] = (nh, ndec)

    best_pair_seen = {}
    for d in range(0, max(1, num_days), step):
        dt = start_dt + timedelta(days=d, hours=12)
        tr = jme.calc_positions(jme.dt_to_jd(dt, profile["tz"]))

        # 1. Malefic conj/opp (<1.5°) onto natal planets (Brihat Jataka Ch.5 + Prashna Marga)
        for tp, tw in [("Saturn", 2.2), ("Mars", 2.0), ("Rahu", 1.9), ("Ketu", 1.9), ("Sun", 1.0)]:
            tlon = tr[tp]["lon"]
            for np_name, (nh, ndec) in natal_cells.items():
                if np_name in ("Ketu",):
                    continue
                nlon = natal[np_name]["lon"]
                orb_c = jme.ang_diff(tlon, nlon)
                orb_o = abs(((tlon - nlon) % 360.0) - 180.0)
                orb = min(orb_c, orb_o)
                if orb <= 1.5:
                    rel = "conj" if orb_c <= 1.5 else "opp"
                    d_mult = 1.25 if np_name in active_lords else 1.0
                    pts = tw * d_mult * (1.0 - orb / 2.0)
                    pair_k = (tp, np_name, rel)
                    if pair_k not in best_pair_seen or pts > best_pair_seen[pair_k][0]:
                        best_pair_seen[pair_k] = (
                            pts, nh, ndec,
                            f"Transit {tp} ({jme.short_deg(tlon)}) {rel} natal {np_name} ({jme.short_deg(nlon)}, orb {orb:.2f}°) -> {ROGA_TISSUE_KARAKA.get(tp, tp)}"
                        )

        # 2. Combust or Retrograde 3rd-lord / Mercury / Sun-Mars-Ketu in throat/neck (1H-dec2 or 2H/3H)
        if tr["Mercury"]["combust"] or tr["Mercury"]["retro"]:
            mh = jme.house_from(tr["Mercury"]["sign"], lag_s)
            mdec = min(int((tr["Mercury"]["lon"] % 30.0) // 10.0) + 1, 3)
            if mh in (1, 2, 3, 6, 8):
                key_c = ("Mer_CombRetro", (1, 2))
                pts = 1.6 if (tr["Mercury"]["combust"] and tr["Mercury"]["retro"]) else 1.1
                best_pair_seen[key_c] = (
                    max(pts, best_pair_seen.get(key_c, (0,))[0]),
                    1, 2,
                    f"Combust/Retrograde Mercury in {mh}H -> Neck/Throat/Thyroid Karaka ({ROGA_TISSUE_KARAKA['Mercury']})"
                )
                best_pair_seen[("Mer_Loc", (mh, mdec))] = (0.9, mh, mdec, f"Afflicted Mercury in ({mh}H, Drek-{mdec})")

    for _, (pts, nh, ndec, reason) in best_pair_seen.items():
        add_cell(nh, ndec, pts, reason)

    # 3. Mid-window slow malefic occupancy in (house, decanate) modulated by BAV
    trm = jme.calc_positions(jme.dt_to_jd(mid_dt, profile["tz"]))
    for tp in ("Saturn", "Rahu", "Ketu", "Mars"):
        ts = trm[tp]["sign"]
        th = jme.house_from(ts, lag_s)
        tdec = min(int((trm[tp]["lon"] % 30.0) // 10.0) + 1, 3)
        b_val = bav[tp][ts] if tp in bav else 3
        if b_val <= 2 or th in (1, 6, 8, 12):
            pts = 1.1 if b_val <= 2 else 0.7
            add_cell(th, tdec, pts, f"Transit {tp} occupying ({th}H, Drek-{tdec}, BAV={b_val})")

    ranked = sorted(
        [
            {
                "house": h,
                "decanate": dec,
                "body_part": BRIHAT_JATAKA_36_DREKKANA[(h, dec)],
                "score": round(info["score"], 2),
                "reasons": sorted(info["reasons"]),
            }
            for (h, dec), info in cell_scores.items()
        ],
        key=lambda x: x["score"],
        reverse=True,
    )
    return ranked[:5]


# ============================================================================
# MODULE 3: MULTI-DOMAIN GAIN & RISK SCANNER (6 CLASSICAL DOMAINS)
# ============================================================================

def compute_indu_lagna(natal):
    """Classical Kalidasa Uttara Kalamrita Indu Lagna (Wealth Magnet Sign)."""
    lag_s = natal["Ascendant"]["sign"]
    moon_s = natal["Moon"]["sign"]
    l9_lag = jme.SIGN_LORDS[(lag_s + 8) % 12]
    l9_moon = jme.SIGN_LORDS[(moon_s + 8) % 12]
    rem = (INDU_KALAS[l9_lag] + INDU_KALAS[l9_moon]) % 12
    if rem == 0:
        rem = 12
    indu_s = (moon_s + rem - 1) % 12
    return indu_s, l9_lag, l9_moon


DOMAIN_SPECS = {
    "career": {
        "title": "Career, Authority & Promotion (10H + D10 + AmK + AL)",
        "houses": (10, 6, 11, 1),
        "primary_house": 10,
        "varga": "D10",
        "karaka_ck": "AmK",
        "natural_karakas": ("Sun", "Saturn", "Mercury", "Mars"),
        "arudha": "AL",
    },
    "wealth_property": {
        "title": "Wealth, Hike, Property & Vehicles (2H/4H/11H + D4 + Indu Lagna)",
        "houses": (2, 4, 11, 9),
        "primary_house": 4,
        "varga": "D4",
        "karaka_ck": "AmK",
        "natural_karakas": ("Venus", "Jupiter", "Mars"),
        "arudha": "AL",
    },
    "marriage_home": {
        "title": "Marriage, Spouse & Domestic Harmony (7H/4H + D9 + UL)",
        "houses": (7, 4, 2),
        "primary_house": 7,
        "varga": "D9",
        "karaka_ck": "DK",
        "natural_karakas": ("Venus", "Jupiter", "Moon"),
        "arudha": "UL",
    },
    "children": {
        "title": "Children, Joy & Creativity (5H/9H + D7 + PK)",
        "houses": (5, 9, 11),
        "primary_house": 5,
        "varga": "D7",
        "karaka_ck": "PK",
        "natural_karakas": ("Jupiter", "Venus", "Moon"),
        "arudha": "UL",
    },
    "foreign_travel": {
        "title": "Foreign / Long-Distance Travel & Global Work (12H/9H/3H)",
        "houses": (12, 9, 3, 7),
        "primary_house": 12,
        "varga": "D9",
        "karaka_ck": "AK",
        "natural_karakas": ("Rahu", "Venus", "Moon", "Mercury"),
        "arudha": "AL",
    },
    "health_trauma": {
        "title": "Physical Vitality vs. Illness/Trauma (1H/6H/8H + 36-Drekkana)",
        "houses": (1, 9, 5),
        "primary_house": 1,
        "varga": "D6",
        "karaka_ck": "GK",
        "natural_karakas": ("Sun", "Moon", "Jupiter"),
        "arudha": "A6",
    },
}


def evaluate_domains_at(profile, start_dt, num_days=30):
    """
    Compute pure classical Gain (0..10) and Risk/Friction (0..10) across all 6 life domains.
    Uses:
      - Active Vimshottari MD/AD/PD + Yogini + Chara Rashi Dasha links to domain houses, lords, Varga lords & Indu Lagna
      - Double Transit (Jupiter + Saturn) onto primary domain house & its lord (K.N. Rao classical timing lock!)
      - SAV / BAV strength and benefic vs. malefic exact transit degree contacts
    """
    bjd = jme.dt_to_jd(profile["dob"], profile["tz"])
    natal = jme.calc_positions(bjd, profile["lat"], profile["lon"])
    vargas = jme.compute_all_vargas(natal)
    bav, sav, _ = jme.compute_ashtakavarga(natal)
    sp = jme.compute_special_points(natal)
    indu_s, _, _ = compute_indu_lagna(natal)
    lag_s = natal["Ascendant"]["sign"]

    mid_dt = start_dt + timedelta(days=max(0, num_days - 1) / 2.0, hours=12)
    vm = jme.eval_vimshottari_at(profile["dob"], natal["Moon"]["lon"], mid_dt)
    yog = jme.eval_yogini_at(profile["dob"], natal["Moon"]["lon"], mid_dt)
    chara = jme.eval_jaimini_chara_at(profile["dob"], natal, mid_dt)
    trm = jme.calc_positions(jme.dt_to_jd(mid_dt, profile["tz"]))

    # Also compute v2 health score for health_trauma domain
    v2_res = jme.evaluate_window(profile, start_dt, num_days, 0)
    v2_pct = jme.window_percentile(v2_res)
    v2_risk_10 = jme.computed_score_10(v2_pct)

    jup_reach = {trm["Jupiter"]["sign"]} | jme.parashari_aspects("Jupiter", trm["Jupiter"]["sign"])
    sat_reach = {trm["Saturn"]["sign"]} | jme.parashari_aspects("Saturn", trm["Saturn"]["sign"])

    results = {}
    for dkey, spec in DOMAIN_SPECS.items():
        if dkey == "health_trauma":
            drek_top = compute_36_drekkana_scan(profile, start_dt, num_days)
            vitality_gain = round(max(1.5, min(9.5, 10.0 - 0.8 * v2_risk_10 + 1.5 * v2_res["protection_value"])), 1)
            results[dkey] = {
                "title": spec["title"],
                "gain": vitality_gain,
                "risk": v2_risk_10,
                "drivers": [
                    f"Health Risk {v2_risk_10}/10 (pct {v2_pct:.0f})",
                    f"Top 36-Drekkana: {drek_top[0]['body_part']}" if drek_top else "Clean baseline",
                ],
            }
            continue

        dom_signs = {(lag_s + h - 1) % 12 for h in spec["houses"]}
        if dkey == "wealth_property":
            dom_signs.add(indu_s)
        prim_s = (lag_s + spec["primary_house"] - 1) % 12
        prim_lord = jme.SIGN_LORDS[prim_s]
        dom_lords = {jme.SIGN_LORDS[s] for s in dom_signs}

        # Varga Lagna & primary house lord in Varga
        v_map = vargas[spec["varga"]]
        v_lag = v_map["Ascendant"]
        v_prim_s = (v_lag + spec["primary_house"] - 1) % 12
        v_lords = {jme.SIGN_LORDS[v_lag], jme.SIGN_LORDS[v_prim_s]}
        ck_planet = sp["chara_karakas"][spec["karaka_ck"]]
        ar_sign = sp["arudhas"][spec["arudha"]]

        gain_pts = 1.2
        risk_pts = 1.0
        drivers = []

        # 1. Vimshottari MD/AD/PD domain activation (weighted: AD=1.4, PD=1.3, MD=0.9)
        for role_w, pl in [(0.9, vm["MD"]), (1.4, vm["AD"]), (1.3, vm["PD"])]:
            pl_s = natal[pl]["sign"]
            linked = (
                pl in dom_lords
                or pl_s in dom_signs
                or pl in v_lords
                or pl == ck_planet
                or pl in spec["natural_karakas"]
            )
            if linked:
                dig_bonus = 1.25 if natal[pl]["dignity"] in ("Exalted", "OwnSign") else 1.0
                gain_pts += 1.05 * role_w * dig_bonus
                if role_w >= 1.3:
                    drivers.append(f"Active {pl} activates {dkey}")
            # Check 6/8/12 dusthana-from-domain friction
            rel_to_prim = ((pl_s - prim_s) % 12) + 1
            if rel_to_prim in (6, 8, 12) and pl in ("Saturn", "Rahu", "Ketu", "Mars", "Sun") and dkey != "foreign_travel":
                risk_pts += 0.8 * role_w

        # 2. Jaimini Chara AD sign aspecting/occupying primary house or Arudha
        if chara["AD_sign"] in (prim_s, ar_sign) or (dkey == "wealth_property" and chara["AD_sign"] == indu_s):
            gain_pts += 1.1
            drivers.append(f"Chara AD {jme.SIGNS[chara['AD_sign']]} hits {spec['arudha']}/domain")

        # 3. K.N. Rao Classical Double Transit (Jupiter + Saturn) on Primary House or Primary Lord
        prim_lord_s = natal[prim_lord]["sign"]
        j_hit = (prim_s in jup_reach) or (prim_lord_s in jup_reach)
        s_hit = (prim_s in sat_reach) or (prim_lord_s in sat_reach)
        if j_hit and s_hit:
            gain_pts += 1.9
            drivers.append(f"Double Transit (Jup+Sat) locks on {spec['primary_house']}H/{prim_lord}")
        elif j_hit:
            gain_pts += 1.0

        # 4. Fast/Medium Benefic Transit (Jupiter, Venus, or Domain Lord) over Primary House / Arudha / Natal Domain Lord
        for bp in ("Jupiter", "Venus", prim_lord):
            bs = trm[bp]["sign"]
            if bs in (prim_s, ar_sign) or jme.ang_diff(trm[bp]["lon"], natal[prim_lord]["lon"]) <= 3.0:
                gain_pts += 0.65
                break

        # 5. SAV cushion on Primary House
        if sav[prim_s] >= 30:
            gain_pts += 0.55

        # 6. Domain-Specific Malefic Transit Friction (Mars/Rahu/Ketu/Saturn in primary house or hitting primary lord)
        for mp in ("Saturn", "Rahu", "Ketu", "Mars"):
            ms = trm[mp]["sign"]
            orb_l = jme.ang_diff(trm[mp]["lon"], natal[prim_lord]["lon"])
            if ms == prim_s:
                if dkey == "foreign_travel" and mp in ("Rahu", "Mars"):
                    gain_pts += 0.9  # Mars/Rahu in 12H/9H actually triggers foreign travel!
                else:
                    risk_pts += 1.5 + (0.6 if trm[mp]["stationary"] else 0.0)
                    drivers.append(f"Transit {mp} in {spec['primary_house']}H friction")
            if orb_l <= 2.5 and dkey != "foreign_travel":
                risk_pts += 1.3
                drivers.append(f"Transit {mp} hits {spec['primary_house']}L {prim_lord} ({orb_l:.1f}°)")

        if yog["ad_lord"] in ("Rahu", "Saturn", "Mars") and dkey != "foreign_travel":
            risk_pts += 0.8

        results[dkey] = {
            "title": spec["title"],
            "gain": round(min(9.8, max(1.0, gain_pts)), 1),
            "risk": round(min(9.8, max(1.0, risk_pts)), 1),
            "drivers": drivers[:3],
        }

    return results


# ============================================================================
# MODULE 4: ANNUAL TAJIKA VARSHAPHALA (SOLAR RETURN, MUNTHA & MUDDA DASHA)
# ============================================================================

def find_solar_return_jd(natal_sun_lon, target_year, birth_month, birth_day):
    """Exact Swiss-Ephemeris bisection (<0.01 sec) for Sidereal Solar Return in target_year."""
    jd_approx = swe.julday(target_year, birth_month, min(birth_day, 28), 6.0)
    # Coarse 6-hour bracket scan across +/- 3 days
    lo, hi = jd_approx - 3.0, jd_approx + 3.0
    cur = lo
    while cur < hi:
        s1 = (jme.calc_positions(cur)["Sun"]["lon"] - natal_sun_lon + 180.0) % 360.0 - 180.0
        s2 = (jme.calc_positions(cur + 0.25)["Sun"]["lon"] - natal_sun_lon + 180.0) % 360.0 - 180.0
        if s1 <= 0.0 <= s2 and abs(s2 - s1) < 5.0:
            lo, hi = cur, cur + 0.25
            break
        cur += 0.25

    for _ in range(52):
        mid = (lo + hi) / 2.0
        diff = (jme.calc_positions(mid)["Sun"]["lon"] - natal_sun_lon + 180.0) % 360.0 - 180.0
        if diff < 0:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def compute_varshaphala(profile, target_year):
    """Compute Tajika Varshaphala chart, Muntha, Varsheshvara candidates, Tajika Yogas, and Mudda Dasha."""
    bjd = jme.dt_to_jd(profile["dob"], profile["tz"])
    natal = jme.calc_positions(bjd, profile["lat"], profile["lon"])
    sr_jd = find_solar_return_jd(natal["Sun"]["lon"], target_year, profile["dob"].month, profile["dob"].day)
    sr_dt = jme.jd_to_dt(sr_jd, profile["tz"])
    varsha = jme.calc_positions(sr_jd, profile["lat"], profile["lon"])

    age_completed = target_year - profile["dob"].year
    nat_lag_s = natal["Ascendant"]["sign"]
    var_lag_s = varsha["Ascendant"]["sign"]

    # Classical Muntha: progresses 1 sign per completed solar year from Natal Lagna
    muntha_s = (nat_lag_s + age_completed) % 12
    muntha_house_varsha = jme.house_from(muntha_s, var_lag_s)
    muntha_house_natal = jme.house_from(muntha_s, nat_lag_s)
    muntha_lord = jme.SIGN_LORDS[muntha_s]

    if muntha_house_varsha in (9, 10, 11):
        muntha_verdict = "AUSPICIOUS PEAK (9H/10H/11H — Career rise, gains & dharma)"
    elif muntha_house_varsha in (1, 2, 3, 5):
        muntha_verdict = "CONSTRUCTIVE / SUPPORTIVE (1H/2H/3H/5H — Initiative, wealth & learning)"
    else:
        muntha_verdict = "CAUTION / PACE HOUSE (4H/6H/7H/8H/12H — Watch health, workload & domestic stress)"

    # Tajika Aspect check (Sextile 60°, Square 90°, Trine 120°, Opposition 180°, Conjunction 0° within 8° orb)
    # Ithasala = faster planet has lower degree-in-sign than slower planet (applying!); Ishrafa = separating.
    speed_rank = ["Moon", "Mercury", "Venus", "Sun", "Mars", "Jupiter", "Saturn"]
    var_lag_lord = jme.SIGN_LORDS[var_lag_s]
    var_10_lord = jme.SIGN_LORDS[(var_lag_s + 9) % 12]
    var_8_lord = jme.SIGN_LORDS[(var_lag_s + 7) % 12]

    tajika_yogas = []
    key_pairs = [
        (var_lag_lord, var_10_lord, "Lagnesha-10L (Career/Authority)"),
        (var_lag_lord, muntha_lord, "Lagnesha-Munthesha (Annual Vitality/Success)"),
        (var_lag_lord, var_8_lord, "Lagnesha-8L (Health/Sudden Stress)"),
    ]
    for p1, p2, label in key_pairs:
        if p1 == p2:
            tajika_yogas.append(f"{label}: Same planet ({p1} in {jme.house_from(varsha[p1]['sign'], var_lag_s)}H)")
            continue
        s_diff = abs(varsha[p1]["sign"] - varsha[p2]["sign"])
        s_dist = min(s_diff, 12 - s_diff)
        d1, d2 = varsha[p1]["lon"] % 30.0, varsha[p2]["lon"] % 30.0
        if s_dist in (0, 2, 3, 4, 6) and abs(d1 - d2) <= 9.0:
            fast = p1 if speed_rank.index(p1) < speed_rank.index(p2) else p2
            slow = p2 if fast == p1 else p1
            kind = "ITHASALA (Applying -> Manifests!)" if (varsha[fast]["lon"] % 30.0) <= (varsha[slow]["lon"] % 30.0) else "ISHRAFA (Separating)"
            harmony = "Friendly/Open" if s_dist in (0, 2, 4) else "Friction-Driven (90°/180°)"
            tajika_yogas.append(f"{label} ({p1}-{p2}): {kind} [{harmony}, Δ={abs(d1 - d2):.1f}°]")

    # Classical 1-Year Vimshottari Mudda Dasha:
    # Starting Nakshatra index = (Natal_Moon_Nak_1_to_27 + age_completed - 1) -> mod 9 into VIM_LORDS (Ashwini=Ketu=0)
    nat_nak_0 = int(natal["Moon"]["lon"] // (360.0 / 27.0)) % 27
    frac_rem = 1.0 - ((natal["Moon"]["lon"] % (360.0 / 27.0)) / (360.0 / 27.0))
    start_vim_idx = (nat_nak_0 + age_completed) % 9

    next_sr_jd = find_solar_return_jd(natal["Sun"]["lon"], target_year + 1, profile["dob"].month, profile["dob"].day)
    year_len_days = next_sr_jd - sr_jd

    mudda = []
    # First lord runs remaining fraction; last wraps opening fraction
    cur_dt = sr_dt
    first_lord, first_yrs = jme.VIM_LORDS[start_vim_idx]
    d0 = year_len_days * (first_yrs / 120.0) * frac_rem
    mudda.append((first_lord, cur_dt, cur_dt + timedelta(days=d0)))
    cur_dt += timedelta(days=d0)
    for k in range(1, 9):
        ln, ly = jme.VIM_LORDS[(start_vim_idx + k) % 9]
        dk = year_len_days * (ly / 120.0)
        mudda.append((ln, cur_dt, cur_dt + timedelta(days=dk)))
        cur_dt += timedelta(days=dk)
    if frac_rem < 0.999:
        d_tail = year_len_days * (first_yrs / 120.0) * (1.0 - frac_rem)
        mudda.append((first_lord, cur_dt, cur_dt + timedelta(days=d_tail)))

    return {
        "year": target_year,
        "age": age_completed,
        "sr_dt": sr_dt,
        "natal": natal,
        "varsha": varsha,
        "varsha_lagna_sign": var_lag_s,
        "varsha_in_natal_house": jme.house_from(var_lag_s, nat_lag_s),
        "muntha_sign": muntha_s,
        "muntha_house_varsha": muntha_house_varsha,
        "muntha_house_natal": muntha_house_natal,
        "muntha_lord": muntha_lord,
        "muntha_verdict": muntha_verdict,
        "tajika_yogas": tajika_yogas,
        "mudda": mudda,
    }


# ============================================================================
# MODULE 5: MATHEMATICAL BIRTH-TIME RECTIFICATION AUDIT (PRANAPADA & KUNDA)
# ============================================================================

def compute_pranapada_and_kunda(dt_local, tz, lat, lon_geo):
    """
    Classical BPHS Ch.3 v.71-74 Pranapada Lagna & BPHS Kunda (Lagna * 81).
      - Elapsed hours from exact local sunrise -> Vighatikas = hours * 150
      - Base = Sun_lon (if Sun in Movable sign), Sun_lon + 240° (Fixed), Sun_lon + 120° (Dual)
      - Pranapada = (Base + Vighatikas / 15.0) % 360.0
      - Human birth rule (BPHS): Pranapada in 1st, 5th, or 9th (or 2nd/4th/10th in Jaimini) from Lagna/Moon in D1/D9.
      - Kunda rule: Kunda = (Asc_lon * 81) % 360 -> Kunda Nakshatra trinal (same lord) or identical to Moon/Lagna Nakshatra.
    """
    jd = jme.dt_to_jd(dt_local, tz)
    pos = jme.calc_positions(jd, lat, lon_geo)
    sr_prev, _, _ = _local_sunrise_sunset(jd, lat, lon_geo)
    vighatikas = (jd - sr_prev) * 24.0 * 150.0  # 1 hour = 2.5 Ghatis = 150 Vighatikas
    sun_lon = pos["Sun"]["lon"]
    sun_mod = pos["Sun"]["sign"] % 3  # 0=Movable, 1=Fixed, 2=Dual
    offset = 0.0 if sun_mod == 0 else (240.0 if sun_mod == 1 else 120.0)
    pp_lon = (sun_lon + offset + (vighatikas / 15.0)) % 360.0

    asc_s = pos["Ascendant"]["sign"]
    moon_s = pos["Moon"]["sign"]
    pp_s = int(pp_lon // 30.0) % 12
    pp_d9 = jme.varga_sign(pp_lon, "D9")
    asc_d9 = jme.varga_sign(pos["Ascendant"]["lon"], "D9")
    moon_d9 = jme.varga_sign(pos["Moon"]["lon"], "D9")

    d1_trine = jme.house_from(pp_s, asc_s) in (1, 5, 9) or jme.house_from(pp_s, moon_s) in (1, 5, 9)
    d9_trine = jme.house_from(pp_d9, asc_d9) in (1, 5, 9) or jme.house_from(pp_d9, moon_d9) in (1, 5, 9)

    kunda_lon = (pos["Ascendant"]["lon"] * 81.0) % 360.0
    k_nak = int(kunda_lon // (360.0 / 27.0)) % 27
    m_nak = int(pos["Moon"]["lon"] // (360.0 / 27.0)) % 27
    kunda_match = (k_nak % 9) == (m_nak % 9)

    return {
        "dt": dt_local,
        "asc_lon": pos["Ascendant"]["lon"],
        "asc_sign": asc_s,
        "d9_sign": asc_d9,
        "d10_sign": jme.varga_sign(pos["Ascendant"]["lon"], "D10"),
        "d7_sign": jme.varga_sign(pos["Ascendant"]["lon"], "D7"),
        "pranapada_lon": pp_lon,
        "pranapada_sign": pp_s,
        "pranapada_d9": pp_d9,
        "pp_d1_trine": d1_trine,
        "pp_d9_trine": d9_trine,
        "kunda_lon": kunda_lon,
        "kunda_nak": jme.NAKS[k_nak][0],
        "kunda_trine_moon": kunda_match,
    }


# ============================================================================
# MODULE 6: LIVE PRASHNA KUNDALI (HORARY + JANMA-PRASHNA SAMVAD)
# ============================================================================

def evaluate_prashna(profile, prashna_dt, lat=28.65, lon_geo=77.37, tz=5.5):
    """
    Classical Prashna Marga Horary Diagnostic combined with Natal Chart (Janma-Prashna Samvad).
    """
    bjd = jme.dt_to_jd(profile["dob"], profile["tz"])
    natal = jme.calc_positions(bjd, profile["lat"], profile["lon"])
    pjd = jme.dt_to_jd(prashna_dt, tz)
    prashna = jme.calc_positions(pjd, lat, lon_geo)

    p_lag_lon = prashna["Ascendant"]["lon"]
    p_lag_s = prashna["Ascendant"]["sign"]
    p_deg = p_lag_lon % 30.0
    p_lag_lord = jme.SIGN_LORDS[p_lag_s]
    p_6_lord = jme.SIGN_LORDS[(p_lag_s + 5) % 12]
    p_8_lord = jme.SIGN_LORDS[(p_lag_s + 7) % 12]
    p_10_lord = jme.SIGN_LORDS[(p_lag_s + 9) % 12]

    # Shatpanchasika rising degree stage
    if p_deg < 3.0:
        stage = f"EARLY ONSET ({p_deg:.1f}°) — Matter/symptom has just started; take early preventive steps."
    elif p_deg > 27.0:
        stage = f"EXITING / RESOLVING ({p_deg:.1f}°) — Current phase is already passing into the next sign."
    else:
        stage = f"MID-ACTIVE ({p_deg:.1f}°) — Issue is mid-stream; steady execution governs outcome."

    # Janma-Prashna Samvad: Which Natal House & Moon-House is rising in Prashna right now?
    rising_in_natal_lag = jme.house_from(p_lag_s, natal["Ascendant"]["sign"])
    rising_in_natal_moon = jme.house_from(p_lag_s, natal["Moon"]["sign"])

    # Prashna Moon Tara Bala from Natal Moon
    nat_nak = int(natal["Moon"]["lon"] // (360.0 / 27.0)) % 27
    p_nak = int(prashna["Moon"]["lon"] // (360.0 / 27.0)) % 27
    tara_names = ["1-Janma", "2-Sampat", "3-Vipat", "4-Kshema", "5-Pratyak", "6-Sadhana", "7-Naidhana", "8-Mitra", "9-Parama Mitra"]
    tara = tara_names[((p_nak - nat_nak) % 27) % 9]

    # Benefics vs Malefics in Prashna Kendras (1, 4, 7, 10) & Trikonas (5, 9) — Prashna Marga Ch.2
    kendras_ben, kendras_mal = [], []
    for bp in ("Jupiter", "Venus", "Mercury", "Moon"):
        if jme.house_from(prashna[bp]["sign"], p_lag_s) in (1, 4, 7, 10, 5, 9):
            kendras_ben.append(f"{bp}({jme.house_from(prashna[bp]['sign'], p_lag_s)}H)")
    for mp in ("Saturn", "Mars", "Rahu", "Ketu", "Sun"):
        if jme.house_from(prashna[mp]["sign"], p_lag_s) in (1, 4, 7, 8, 12):
            kendras_mal.append(f"{mp}({jme.house_from(prashna[mp]['sign'], p_lag_s)}H)")

    # Check Moon's next aspect/application within current sign (recovery vs. drag)
    m_deg = prashna["Moon"]["lon"] % 30.0
    m_s = prashna["Moon"]["sign"]
    applying = []
    for pl in ("Jupiter", "Venus", "Mercury", "Sun", "Mars", "Saturn"):
        s_diff = abs(m_s - prashna[pl]["sign"])
        if min(s_diff, 12 - s_diff) in (0, 2, 3, 4, 6) and m_deg < (prashna[pl]["lon"] % 30.0) <= m_deg + 10.0:
            applying.append(f"Moon applying to {pl} (Δ={(prashna[pl]['lon'] % 30.0) - m_deg:.1f}°)")

    return {
        "dt": prashna_dt,
        "prashna": prashna,
        "lagna_sign": p_lag_s,
        "lagna_lord": p_lag_lord,
        "lord_6": p_6_lord,
        "lord_8": p_8_lord,
        "lord_10": p_10_lord,
        "stage": stage,
        "rising_in_natal_lagna": rising_in_natal_lag,
        "rising_in_natal_moon": rising_in_natal_moon,
        "tara_from_janma": tara,
        "kendra_trikona_benefics": kendras_ben,
        "kendra_8_12_malefics": kendras_mal,
        "moon_applying": applying,
    }


# ============================================================================
# MODULE 7: MICRO (1-10 DAY) 2-AXIS PULSE & 4-DOMAIN HEADWIND ENGINE
# ============================================================================

MICRO_TARA_SCORE = {0: -4, 1: +14, 2: -10, 3: +12, 4: -8, 5: +14, 6: -16, 7: +10, 8: +16}
MICRO_CHANDRA_MOON = {1: +4, 2: +2, 3: +10, 4: -6, 5: +2, 6: +12, 7: +8, 8: -18, 9: +4, 10: +10, 11: +14, 12: -12}
MICRO_SD_TONE = {"Venus": +10, "Jupiter": +10, "Moon": +6, "Mercury": +2, "Mars": -2, "Sun": -4, "Saturn": -8, "Rahu": -8, "Ketu": -12}
# Rahu Kaal 8th-slice index (1..8 of daytime) for Python weekday (Mon=0 .. Sun=6)
RAHU_KAAL_PART = {0: 2, 1: 7, 2: 5, 3: 6, 4: 4, 5: 3, 6: 8}
TARA_LABELS = ["1-Janma", "2-Sampat", "3-Vipat", "4-Kshema", "5-Pratyak", "6-Sadhana", "7-Naidhana", "8-Mitra", "9-ParamaMitra"]


def _rahu_kaal_str(dt_day, tz=5.5):
    # Used by the command-line report only. The app works out Rahu Kaal for each user's city.
    wk, lat, lon_g = dt_day.weekday(), 28.61, 77.21
    jd_noon = jme.dt_to_jd(datetime(dt_day.year, dt_day.month, dt_day.day, 12, 0), tz)
    sr, ss, _ = _local_sunrise_sunset(jd_noon, lat, lon_g)
    part_len = (ss - sr) / 8.0
    idx = RAHU_KAAL_PART[wk] - 1
    rk_s = jme.jd_to_dt(sr + idx * part_len, tz)
    rk_e = jme.jd_to_dt(sr + (idx + 1) * part_len, tz)
    return f"{rk_s:%H:%M}-{rk_e:%H:%M}"


def compute_micro_pulse(profile, start_dt, num_days=8):
    """
    Winning 1-to-10 Day Micro Analysis Engine:
      - Day Pulse (0..100, 50 = typical day) + AM(08:30) / Mid(13:30) / Eve(19:30) slices
      - Tracks BOTH Mean & True Nodes, Lagnesha Moon contacts, 180° oppositions, Sookshmadasha (SD) shifts,
        Vishti (Bhadra) Karana, Stationary & Gandanta planets, Rahu Kaal, and 4 Domain Headwinds (H/F/W/M).
    """
    bjd = jme.dt_to_jd(profile["dob"], profile["tz"])
    natal = jme.calc_positions(bjd, profile["lat"], profile["lon"])
    bav, _, _ = jme.compute_ashtakavarga(natal)
    lag_s = natal["Ascendant"]["sign"]
    moon_nat_s = natal["Moon"]["sign"]
    nat_nak = int(natal["Moon"]["lon"] // (360.0 / 27.0)) % 27
    l7_planet = jme.SIGN_LORDS[(lag_s + 6) % 12]

    days_out = []
    for i in range(max(1, num_days)):
        d_cur = start_dt + timedelta(days=i)
        slice_scores = []
        notes = []
        headwinds = {"Health": 0.0, "Family": 0.0, "Work": 0.0, "Mind": 0.0}
        sd_seen = []

        for hr in (8.5, 13.5, 19.5):
            dt_h = datetime(d_cur.year, d_cur.month, d_cur.day) + timedelta(hours=hr)
            jdh = jme.dt_to_jd(dt_h, profile["tz"])
            tr = jme.calc_positions(jdh, use_true_node=True)
            vm = jme.eval_vimshottari_at(profile["dob"], natal["Moon"]["lon"], dt_h)
            if not sd_seen or sd_seen[-1][0] != f"{vm['PD']}-{vm['SD']}":
                sd_seen.append((f"{vm['PD']}-{vm['SD']}", vm["sd_range"][1]))

            m_lon = tr["Moon"]["lon"]
            m_s = tr["Moon"]["sign"]
            nak_i = int(m_lon // (360.0 / 27.0)) % 27
            tara_i = ((nak_i - nat_nak) % 27) % 9
            ch_m = jme.house_from(m_s, moon_nat_s)
            ch_l = jme.house_from(m_s, lag_s)
            m_bav = bav["Moon"][m_s]

            # Karana check for Vishti (Bhadra): Karana index 0..59 = floor(((Moon - Sun) % 360) / 6)
            elong = (m_lon - tr["Sun"]["lon"]) % 360.0
            kar_idx = int(elong // 6.0)
            is_vishti = kar_idx in (7, 14, 21, 28, 35, 42, 49, 56)
            if is_vishti:
                notes.append("Vishti(Bhadra)")

            sc = 50.0 + MICRO_TARA_SCORE[tara_i] + MICRO_CHANDRA_MOON[ch_m] + (m_bav - 4) * 3.5
            sc += MICRO_SD_TONE[vm["SD"]] + 0.5 * MICRO_SD_TONE[vm["PD"]]
            if is_vishti:
                sc -= 10.0

            # Mean + True Node proximity to Lagna & 7L
            ketu_lag_orb = min(
                jme.ang_diff(tr["Ketu"]["lon"], natal["Ascendant"]["lon"]),
                jme.ang_diff(tr["Ketu"]["mean_lon"], natal["Ascendant"]["lon"]),
            )
            rahu_7l_orb = min(
                jme.ang_diff(tr["Rahu"]["lon"], natal[l7_planet]["lon"]),
                jme.ang_diff(tr["Rahu"]["mean_lon"], natal[l7_planet]["lon"]),
            )
            if ketu_lag_orb <= 1.2:
                sc -= 6.0
                headwinds["Health"] += 1.6
                notes.append(f"Ketu on Lagna ({ketu_lag_orb:.1f}°)")
            if rahu_7l_orb <= 1.5:
                headwinds["Family"] += 1.2

            # Gandanta, Stationary & Combustion micro-flags
            if tr["Sun"]["gandanta"] == "TIGHT_GANDANTA":
                sc -= 6.0
                headwinds["Health"] += 1.5
                notes.append(f"Sun Gandanta ({jme.short_deg(tr['Sun']['lon'])})")
            for sp_p in ("Saturn", "Jupiter", "Mars", "Mercury", "Venus"):
                if tr[sp_p]["stationary"]:
                    notes.append(f"{sp_p} Stationary")
                    if sp_p in ("Saturn", "Mars"):
                        headwinds["Health"] += 1.0
                        headwinds["Mind"] += 1.0
            if tr["Mercury"]["combust"]:
                headwinds["Work"] += 0.8
                headwinds["Health"] += 0.6

            # 5H digestion hot-zone (Sun/Mars/Mercury within 2° of natal 5H Rahu)
            for gp in ("Sun", "Mars", "Mercury"):
                if jme.ang_diff(tr[gp]["lon"], natal["Rahu"]["lon"]) <= 2.0:
                    headwinds["Health"] += 1.3
                    notes.append(f"{gp} on natal Rahu (digestion watch)")

            # 4H/7H Marital/Domestic friction check (Mars/Sun/Retro-Mer opposing 7L or in 4H)
            mars_7l_opp = abs(((tr["Mars"]["lon"] - natal[l7_planet]["lon"]) % 360.0) - 180.0)
            if mars_7l_opp <= 4.0 or (jme.house_from(tr["Sun"]["sign"], lag_s) == 4 and tr["Mercury"]["retro"]):
                headwinds["Family"] += 2.2
                notes.append("4H/7L Marital-Tone Watch")

            # Fast Moon micro-contacts (<2.6°, ~5-hr real orb) to transit & natal grahas (including Mean Node & 180° oppositions)
            for p, w in [("Venus", +10), ("Jupiter", +10), ("Rahu", -13), ("Ketu", -13), ("Saturn", -11), ("Mars", -9)]:
                t_lon = tr[p]["mean_lon"] if p in ("Rahu", "Ketu") else tr[p]["lon"]
                if jme.ang_diff(m_lon, t_lon) <= 2.6 or jme.ang_diff(m_lon, tr[p]["lon"]) <= 2.6:
                    sc += w
                    if w < 0:
                        notes.append(f"Moon conj tr-{p}")
                        headwinds["Mind"] += 1.5
                        if p in ("Rahu", "Saturn"):
                            headwinds["Family"] += 1.5
                        if p in ("Ketu", "Saturn", "Mars"):
                            headwinds["Health"] += 1.2
                    else:
                        notes.append(f"Moon conj tr-{p}(+)")
                if jme.ang_diff(m_lon, natal[p]["lon"]) <= 2.6:
                    sc += w * 0.85
                    if w < 0:
                        notes.append(f"Moon conj nat-{p}")
                        if p == l7_planet:
                            headwinds["Family"] += 1.8
                if p == "Mars" and abs(((m_lon - tr["Mars"]["lon"]) % 360.0) - 180.0) <= 3.0:
                    sc -= 9.0
                    headwinds["Work"] += 1.4
                    headwinds["Health"] += 1.1
                    notes.append("Moon opp Mars (drive/temper care)")

            if ch_m == 8 or ch_l == 8:
                headwinds["Mind"] += 1.8
                headwinds["Work"] += 1.2
            if tara_i == 6:  # 7-Naidhana
                headwinds["Work"] += 1.4
                headwinds["Health"] += 1.0

            # Work shield from Jupiter aspecting 10H
            s10 = (lag_s + 9) % 12
            if s10 in ({tr["Jupiter"]["sign"]} | jme.parashari_aspects("Jupiter", tr["Jupiter"]["sign"])):
                headwinds["Work"] = max(0.0, headwinds["Work"] - 1.2)

            slice_scores.append(int(max(2, min(96, round(sc)))))

        # Noon snapshot for Tara & Moon label
        tr12 = jme.calc_positions(jme.dt_to_jd(datetime(d_cur.year, d_cur.month, d_cur.day, 12, 0), profile["tz"]))
        n12 = int(tr12["Moon"]["lon"] // (360.0 / 27.0)) % 27
        tara12 = TARA_LABELS[((n12 - nat_nak) % 27) % 9]

        def hw_label(val):
            return "HIGH" if val >= 3.2 else ("MOD" if val >= 1.6 else "LOW")

        drek_day = compute_36_drekkana_scan(profile, d_cur, 1)
        top_sym = drek_day[0]["body_part"] if drek_day else "-"

        days_out.append({
            "date": d_cur,
            "day_score": int(round(sum(slice_scores) / 3.0)),
            "slices": slice_scores,  # [AM, Mid, Eve]
            "moon_noon": jme.short_deg(tr12["Moon"]["lon"]),
            "tara": tara12,
            "sd_chain": sd_seen,
            "rahu_kaal": _rahu_kaal_str(d_cur, profile["tz"]),
            "headwinds": {k: hw_label(v) for k, v in headwinds.items()},
            "top_drekkana": top_sym,
            "notes": list(dict.fromkeys(notes))[:4],
        })
    return days_out


# ============================================================================
# MODULE 8: MESO (2-10 WEEK) ACUTE TRANSIT-CLUSTER & OUTPATIENT CUSHION ENGINE
# ============================================================================

def compute_meso_episode(profile, start_dt, num_days=35):
    """
    Winning 2-to-10 Week Meso Analysis Engine:
      Evaluates UNDILUTED Acute Transit-Cluster Intensity (0..10) alongside Macro Dasha/12H Cushion,
      so 3-6 week outpatient illnesses are never masked by a benefic MD/AD.
    """
    bjd = jme.dt_to_jd(profile["dob"], profile["tz"])
    natal = jme.calc_positions(bjd, profile["lat"], profile["lon"])
    lag_s = natal["Ascendant"]["sign"]
    v2_res = jme.evaluate_window(profile, start_dt, num_days, 0)
    v2_pct = jme.window_percentile(v2_res)
    v2_macro_10 = jme.computed_score_10(v2_pct)

    step = 1 if num_days <= 30 else 2
    best_contacts = {}
    combust_retro_flags = set()
    shayana_12h_benefic = False

    for d in range(0, max(1, num_days), step):
        dt = start_dt + timedelta(days=d, hours=12)
        tr = jme.calc_positions(jme.dt_to_jd(dt, profile["tz"]))
        for bp in ("Jupiter", "Venus"):
            if jme.house_from(tr[bp]["sign"], lag_s) == 12:
                shayana_12h_benefic = True
        if tr["Mercury"]["retro"] and tr["Mercury"]["combust"]:
            combust_retro_flags.add("Mercury Retrograde + Combust (diagnostic/medication caution)")
        elif tr["Mercury"]["combust"] and jme.house_from(tr["Mercury"]["sign"], lag_s) in (1, 2, 3, 6, 8):
            combust_retro_flags.add(f"Combust Mercury in {jme.house_from(tr['Mercury']['sign'], lag_s)}H")

        for tp, tw in [("Saturn", 1.5), ("Mars", 1.4), ("Rahu", 1.3), ("Ketu", 1.3), ("Sun", 0.7)]:
            tlon = tr[tp]["lon"]
            for np_n in ("Ascendant", "Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu"):
                oc = jme.ang_diff(tlon, natal[np_n]["lon"])
                oo = abs(((tlon - natal[np_n]["lon"]) % 360.0) - 180.0)
                orb = min(oc, oo)
                if orb <= 1.5:
                    rel = "conj" if oc <= 1.5 else "opp"
                    val = tw * (1.0 - orb / 2.0)
                    key = (tp, np_n, rel)
                    if key not in best_contacts or val > best_contacts[key][0]:
                        best_contacts[key] = (val, orb, dt, tlon)

    top_c = sorted(best_contacts.items(), key=lambda kv: kv[1][0], reverse=True)
    cluster_raw = 1.5 + sum(v[0] for _, v in top_c[:5]) + 0.8 * len(combust_retro_flags)
    vm = v2_res["dashas"]["moon_vim"]
    if jme.stress_weight(vm["PD"], lag_s, natal) >= 0.75:
        cluster_raw += 0.9
    if v2_res["transit_parts"]["eclipse"] > 0:
        cluster_raw += 1.2
    meso_intensity = round(min(9.8, max(1.0, cluster_raw)), 1)

    md_ad_ben = (
        jme.stress_weight(vm["MD"], lag_s, natal) <= 0.5
        and jme.stress_weight(vm["AD"], lag_s, natal) <= 0.25
    )
    if v2_macro_10 >= 7.5:
        verdict = "HIGH MACRO CRISIS LOCK -> Acute Inpatient / Major Life-Threshold Watch"
    elif meso_intensity >= 6.0 and (md_ad_ben or shayana_12h_benefic or v2_res["protection_value"] >= 0.33):
        verdict = "HIGH MESO CLUSTER + STRONG DASHA/12H CUSHION -> Outpatient / Home Bed-Rest Episode (Non-ICU)"
    elif meso_intensity >= 5.5:
        verdict = "MODERATE MESO FLARE -> 2-6 Week Work/Relationship/Health Drag"
    else:
        verdict = "CLEAN MESO BASELINE -> Routine Flow"

    return {
        "window": (start_dt, start_dt + timedelta(days=max(0, num_days - 1))),
        "meso_score": meso_intensity,
        "macro_score": v2_macro_10,
        "macro_pct": v2_pct,
        "dasha_str": f"{vm['MD']}-{vm['AD']}-{vm['PD']}",
        "shayana_12h": shayana_12h_benefic,
        "combust_flags": sorted(combust_retro_flags),
        "top_contacts": top_c[:5],
        "drekkana": compute_36_drekkana_scan(profile, start_dt, num_days)[:3],
        "verdict": verdict,
    }

# <<< FROZEN PANDIT SUITE V3 END


_S_START = "# >>> FROZEN " + "PANDIT SUITE V3 START"
_S_END = "# <<< FROZEN " + "PANDIT SUITE V3 END"


def suite_hash():
    src = Path(__file__).read_text(encoding="utf-8")
    return hashlib.sha256(src[src.index(_S_START):src.index(_S_END)].encode("utf-8")).hexdigest()


# ============================================================================
# FORMATTED PANDIT REPORTS
# ============================================================================

def print_shadbala_chalit_report(profile):
    res = compute_shadbala_and_chalit(profile)
    ch = res["chalit"]
    print("=" * 102)
    print(f"SRIPATI BHAVA CHALIT, BPHS SHADBALA & VIMSHOPAKA BALA | {profile['name']}")
    print(f"Suite {SUITE_VERSION} (hash {suite_hash()[:12]}) | {'Day' if res['is_day_birth'] else 'Night'} Birth | Vara: {res['vara_lord']} | Hora: {res['hora_lord']}")
    print("=" * 102)
    print(f"Sidereal Ascendant: {jme.fmt_deg(ch['asc'])}  |  10th Cusp (MC): {jme.fmt_deg(ch['mc'])}")
    print("\n1. RASHI (WHOLE-SIGN) VS. SRIPATI BHAVA CHALIT HOUSE PLACEMENTS:")
    for p in ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu"]:
        cm = res["chalit_map"][p]
        shift_tag = f"  <-- SHIFTS {cm['rashi_house']}H -> {cm['chalit_house']}H in Chalit!" if cm["shifted"] else ""
        print(f"   * {p:9s}: {jme.short_deg(res['natal'][p]['lon']):11s} | Rashi={cm['rashi_house']:2d}H | Chalit={cm['chalit_house']:2d}H{shift_tag}")

    print("\n2. BPHS CH.27 SIX-FOLD SHADBALA (RUPAS) & VIMSHOPAKA BALA (/20):")
    print(f"{'GRAHA':9s} | {'STHANA':6s} | {'DIG':5s} | {'KALA':6s} | {'CHESTA':6s} | {'NAIS':5s} | {'DRIK':6s} | {'RUPAS':6s} | {'MIN':4s} | {'%REQ':6s} | {'SHAD/20':7s} | {'DASHA/20'}")
    print("-" * 102)
    ranked = sorted(res["shadbala"].items(), key=lambda kv: kv[1]["ratio_pct"], reverse=True)
    for p, sb in ranked:
        print(
            f"{p:9s} | {sb['sthana']:6.1f} | {sb['dig']:5.1f} | {sb['kala']:6.1f} | {sb['chesta']:6.1f} | "
            f"{sb['naisargika']:5.1f} | {sb['drik']:+6.1f} | {sb['rupas']:6.2f} | {sb['min_rupas']:4.1f} | "
            f"{sb['ratio_pct']:5.1f}% | {sb['vimshopaka_shadvarga']:6.2f}  | {sb['vimshopaka_dashavarga']:6.2f}"
        )


def print_drekkana_report(profile, start_dt, num_days=30):
    ranked = compute_36_drekkana_scan(profile, start_dt, num_days)
    w_end = start_dt + timedelta(days=max(0, num_days - 1))
    print("=" * 98)
    print(f"BRIHAT JATAKA 36-DREKKANA ANATOMICAL BODY SCAN | {profile['name']} | {start_dt:%d %b %Y} -> {w_end:%d %b %Y}")
    print("=" * 98)
    for i, item in enumerate(ranked, 1):
        print(f"  #{i}. ({item['house']:2d}H, Drek-{item['decanate']}) {item['body_part']:38s} | Wt = {item['score']:.2f}")
        for r in item["reasons"]:
            print(f"       -> {r}")


def print_domain_scan(profile, start_dt, end_dt, step_days=30, domain_filter="all"):
    indu_s, l9l, l9m = compute_indu_lagna(jme.calc_positions(jme.dt_to_jd(profile["dob"], profile["tz"]), profile["lat"], profile["lon"]))
    print("=" * 116)
    print(f"MULTI-DOMAIN GAIN & RISK SCAN ({SUITE_VERSION}) | {profile['name']} | {start_dt:%Y-%m-%d} -> {end_dt:%Y-%m-%d}")
    print(f"Wealth Magnet (Indu Lagna): {jme.SIGNS[indu_s]} (via 9L={l9l} + Moon-9L={l9m}) | Dual Scores: Gain(G)/Risk(R) on 0-10 scale")
    print("=" * 116)
    if domain_filter == "all":
        print(f"{'START':10s} | {'VIM MD-AD-PD':16s} | {'CAREER G/R':10s} | {'WEALTH G/R':10s} | {'MARRIAGE':10s} | {'CHILD G/R':10s} | {'TRAVEL G/R':10s} | {'HEALTH R':8s} | PEAK SIGNAL")
        print("-" * 116)
        cur = start_dt
        while cur <= end_dt:
            doms = evaluate_domains_at(profile, cur, step_days)
            bjd = jme.dt_to_jd(profile["dob"], profile["tz"])
            nat = jme.calc_positions(bjd, profile["lat"], profile["lon"])
            vm = jme.eval_vimshottari_at(profile["dob"], nat["Moon"]["lon"], cur + timedelta(days=step_days / 2))
            v_str = f"{vm['MD'][:3]}-{vm['AD'][:3]}-{vm['PD'][:3]}"
            best_g = max(
                [(k, v["gain"]) for k, v in doms.items() if k != "health_trauma"],
                key=lambda x: x[1],
            )
            sig = f"★ {best_g[0]} ({best_g[1]})" if best_g[1] >= 7.0 else ""
            if doms["health_trauma"]["risk"] >= 7.0:
                sig = (sig + f" ⚠ health({doms['health_trauma']['risk']})").strip()
            print(
                f"{cur:%Y-%m-%d} | {v_str:16s} | "
                f"{doms['career']['gain']:4.1f}/{doms['career']['risk']:<4.1f}  | "
                f"{doms['wealth_property']['gain']:4.1f}/{doms['wealth_property']['risk']:<4.1f}  | "
                f"{doms['marriage_home']['gain']:4.1f}/{doms['marriage_home']['risk']:<4.1f}  | "
                f"{doms['children']['gain']:4.1f}/{doms['children']['risk']:<4.1f}  | "
                f"{doms['foreign_travel']['gain']:4.1f}/{doms['foreign_travel']['risk']:<4.1f}  | "
                f"  {doms['health_trauma']['risk']:4.1f}   | {sig}"
            )
            cur += timedelta(days=step_days)
    else:
        print(f"Focused Domain: {DOMAIN_SPECS[domain_filter]['title']}")
        print(f"{'START':10s} | {'GAIN /10':9s} | {'RISK /10':9s} | {'NET':6s} | ACTIVE DRIVERS")
        print("-" * 116)
        cur = start_dt
        while cur <= end_dt:
            d = evaluate_domains_at(profile, cur, step_days)[domain_filter]
            net = d["gain"] - d["risk"]
            print(f"{cur:%Y-%m-%d} |   {d['gain']:4.1f}    |   {d['risk']:4.1f}    | {net:+5.1f}  | {'; '.join(d['drivers'])}")
            cur += timedelta(days=step_days)


def print_varshaphala_report(profile, target_year):
    vp = compute_varshaphala(profile, target_year)
    print("=" * 100)
    print(f"TAJIKA VARSHAPHALA (SOLAR RETURN {vp['year']} — AGE {vp['age']}) | {profile['name']}")
    print("=" * 100)
    print(f"Exact Sidereal Solar Return : {vp['sr_dt']:%d %b %Y %H:%M:%S} IST")
    print(f"Varsha Lagna                : {jme.fmt_deg(vp['varsha']['Ascendant']['lon'])} (Natal {vp['varsha_in_natal_house']}H rising)")
    print(f"Annual Muntha               : {jme.SIGNS[vp['muntha_sign']]} (Lord: {vp['muntha_lord']}) -> {vp['muntha_house_varsha']}H in Varsha / {vp['muntha_house_natal']}H in Natal")
    print(f"Muntha Classical Verdict    : {vp['muntha_verdict']}")

    print("\n1. VARSHA PLANETARY PLACEMENTS (from Varsha Lagna):")
    for p in ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu"]:
        vh = jme.house_from(vp["varsha"][p]["sign"], vp["varsha_lagna_sign"])
        print(f"   * {p:9s}: {jme.fmt_deg(vp['varsha'][p]['lon'])} | Varsha {vh:2d}H | {vp['varsha'][p]['dignity']}")

    print("\n2. KEY TAJIKA YOGAS (ITHASALA = APPLYING MANIFESTATION / ISHRAFA = SEPARATING):")
    for y in vp["tajika_yogas"] or ["No tight (<9°) orb aspect among Lagnesha, Munthesha, 10L and 8L"]:
        print(f"   * {y}")

    print("\n3. 1-YEAR VIMSHOTTARI MUDDA DASHA TIMELINE:")
    for lord, s_dt, e_dt in vp["mudda"]:
        vh = jme.house_from(vp["varsha"][lord]["sign"], vp["varsha_lagna_sign"])
        tag = "★ Rise/Gain" if vh in (1, 2, 4, 5, 9, 10, 11) else ("◆ Active/Travel/7H-3H" if vh in (3, 7) else "⚠ Pace (6H/8H/12H)")
        print(f"   * Mudda {lord:8s} (Varsha {vh:2d}H): {s_dt:%d %b %Y} -> {e_dt:%d %b %Y}  [{tag}]")


def print_rectification_audit(profile):
    print("=" * 106)
    print(f"MATHEMATICAL BIRTH-TIME RECTIFICATION AUDIT (PRANAPADA, KUNDA & MULTI-DOMAIN LOCK) | {profile['name']}")
    print("=" * 106)
    base_dt = profile["dob"]
    print(f"{'TIME IST':10s} | {'D1 LAGNA':14s} | {'D9':9s} | {'D10':9s} | {'D7':9s} | {'PRANAPADA':13s} | {'PP-D1':5s} | {'PP-D9':5s} | {'KUNDA-NAK'}")
    print("-" * 106)
    for offset_sec in [-120, -60, -30, -15, 0, 15, 18, 20, 30, 60, 180]:
        dt = base_dt + timedelta(seconds=offset_sec)
        rk = compute_pranapada_and_kunda(dt, profile["tz"], profile["lat"], profile["lon"])
        print(
            f"{dt:%H:%M:%S}   | {jme.short_deg(rk['asc_lon']):14s} | {jme.SIGNS[rk['d9_sign']][:9]:9s} | "
            f"{jme.SIGNS[rk['d10_sign']][:9]:9s} | {jme.SIGNS[rk['d7_sign']][:9]:9s} | "
            f"{jme.short_deg(rk['pranapada_lon']):13s} | {'YES' if rk['pp_d1_trine'] else 'no ':5s} | "
            f"{'YES' if rk['pp_d9_trine'] else 'no ':5s} | {rk['kunda_nak']}{'*' if rk['kunda_trine_moon'] else ''}"
        )



def print_prashna_report(profile, prashna_dt):
    pr = evaluate_prashna(profile, prashna_dt)
    print("=" * 98)
    print(f"PRASHNA KUNDALI (HORARY + JANMA-PRASHNA SAMVAD) | {profile['name']} | {pr['dt']:%d %b %Y %H:%M} IST")
    print("=" * 98)
    print(f"Prashna Udaya Lagna : {jme.fmt_deg(pr['prashna']['Ascendant']['lon'])} (Lord: {pr['lagna_lord']})")
    print(f"Rising Stage        : {pr['stage']}")
    print(f"Janma-Prashna Link  : Natal {pr['rising_in_natal_lagna']}H (from Lagna) & {pr['rising_in_natal_moon']}H (from Moon) rising now")
    print(f"Prashna Moon & Tara : {jme.fmt_deg(pr['prashna']['Moon']['lon'])} | Tara from Janma: {pr['tara_from_janma']}")
    print(f"Support in Kendras  : {', '.join(pr['kendra_trikona_benefics']) or 'None'}")
    print(f"Pressure in 1/4/7/8/12: {', '.join(pr['kendra_8_12_malefics']) or 'None'}")
    print(f"Moon Applying Aspects : {', '.join(pr['moon_applying']) or 'Moon separating / clean onward path'}")


def print_micro_report(profile, start_dt, num_days=8):
    days = compute_micro_pulse(profile, start_dt, num_days)
    w_end = start_dt + timedelta(days=max(0, num_days - 1))
    avg_sc = round(sum(d["day_score"] for d in days) / len(days))
    print("=" * 122)
    print(f"MICRO 2-AXIS DAILY PULSE (50 = TYPICAL DAY) | {profile['name']} | {start_dt:%d %b %Y} -> {w_end:%d %b %Y} | Avg = {avg_sc}/100")
    print("=" * 122)
    print(f"{'DATE':11s} | {'PULSE (AM/MID/EVE)':19s} | {'MOON & TARA':22s} | {'RAHU KAAL':11s} | {'H / F / W / M':19s} | KEY MICRO TRIGGERS & SD")
    print("-" * 122)
    for d in days:
        sl = d["slices"]
        hw = d["headwinds"]
        hw_s = f"{hw['Health'][0]}/{hw['Family'][0]}/{hw['Work'][0]}/{hw['Mind'][0]}"
        sd_s = " -> ".join(f"{name}(to {end:%d/%b %H:%M})" for name, end in d["sd_chain"])
        trig = "; ".join([sd_s] + d["notes"])
        print(
            f"{d['date']:%a %d %b} | {d['day_score']:2d}/100 ({sl[0]:2d}/{sl[1]:2d}/{sl[2]:2d})  | "
            f"{d['moon_noon']:9s} {d['tara']:12s} | {d['rahu_kaal']:11s} | H:{hw['Health']:4s} F:{hw['Family']:4s} W:{hw['Work']:4s} | {trig}"
        )


def print_meso_report(profile, start_dt, num_days=35):
    m = compute_meso_episode(profile, start_dt, num_days)
    w0, w1 = m["window"]
    print("=" * 102)
    print(f"MESO (2-10 WEEK) EPISODE & OUTPATIENT CUSHION DIAGNOSTIC | {profile['name']} | {w0:%d %b %Y} -> {w1:%d %b %Y}")
    print("=" * 102)
    print(f"Active Vimshottari        : {m['dasha_str']}  |  12H Benefic Shayana Cushion: {'YES' if m['shayana_12h'] else 'no'}")
    print(f"Undiluted Meso Cluster    : {m['meso_score']:4.1f} / 10.0  (Fast/Medium Transit + Combust + Opposition Intensity)")
    print(f"Macro 5-Dasha Crisis Lock : {m['macro_score']:4.1f} / 10.0  (Lifetime Percentile {m['macro_pct']:.0f}%)")
    print(f"Combined Meso Verdict     : {m['verdict']}")
    if m["combust_flags"]:
        print("Diagnostic / Med Caution  : " + " | ".join(m["combust_flags"]))
    print("\nTop Exact (<1.5°) Conjunction & Opposition Contacts:")
    for (tp, np_n, rel), (val, orb, dt, tlon) in m["top_contacts"]:
        print(f"  * Transit {tp:7s} ({jme.short_deg(tlon)}) {rel:4s} natal {np_n:9s} [orb {orb:.2f}° around {dt:%d %b %Y}]")
    print("\nTop 36-Drekkana Body / Organ Indicators:")
    for d_item in m["drekkana"]:
        print(f"  * ({d_item['house']:2d}H, Drek-{d_item['decanate']}) {d_item['body_part']} (wt {d_item['score']:.2f})")
