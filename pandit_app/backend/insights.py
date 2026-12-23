"""Week, month and year readings, the birth-chart portrait, life chapters and the daily almanac.

Everything here is calculated. `facts` is the plain list of findings the writer in readings.py may use,
and `draft` is the text shown when no writer is available.
"""

from __future__ import annotations

import calendar
import statistics
from datetime import datetime, timedelta
from functools import lru_cache
from typing import Any

import swisseph as swe

from astro_generalizer import (
    _HOUSE_THEME_SHORT, _SWE_LOCK, NAKS_27, build_engine_profile, jme, jps, living_profile, local_offset,
    ordinal, sky_events, sun_times, user_now_local,
)
from chart_text import (
    AREAS, CHAPTER, GUEST, KARANAS, LESSON, MOON, QUIET, RISING, RULED_BY, STAR, STRONG, THROUGH, TITHIS, YOGAS,
)

KENDRA, TRIKONA, HARD = {1, 4, 7, 10}, {1, 5, 9}, {6, 8, 12}
SEVEN = ("Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn")
SCORED = (("career", "Work"), ("wealth_property", "Money"), ("marriage_home", "Love and home"),
          ("children", "Creativity and children"), ("foreign_travel", "Travel"))
KINDS = ("week", "month", "year")


def _full(star: str) -> str:
    return star.replace("P.", "Purva ").replace("U.", "Uttara ")


def _star(lon: float) -> str:
    return NAKS_27[int(lon * 27 / 360) % 27][0]


def _day(d: datetime) -> str:
    return f"{d:%a} {d.day} {d:%b}"


# ---------------------------------------------------------------- Almanac

def almanac(row: dict[str, Any], day: datetime) -> dict[str, Any]:
    """Five limbs of the day at local sunrise, with the time each one ends."""
    tz, lat, lon = local_offset(row, day), float(row["current_lat"]), float(row["current_lon"])
    noon = jme.dt_to_jd(day.replace(hour=12, minute=0, second=0, microsecond=0), tz)

    def clock(jd: float, nearest: bool = True) -> str:
        when = jme.jd_to_dt(jd, tz) + timedelta(seconds=30 if nearest else 0)
        return f"{when:%H:%M}" + ("" if when.date() == day.date() else " next day" if when.date() > day.date() else "")

    with _SWE_LOCK:
        rise, down = sun_times(noon, lat, lon)

        def place(jd: float) -> tuple[float, float]:
            sky = jme.calc_positions(jd)
            return sky["Sun"]["lon"], sky["Moon"]["lon"]

        def ends(measure, part: float) -> tuple[int, str]:
            index, low, high = int(measure(*place(rise)) / part), rise, rise + 1.2
            if int(measure(*place(high)) / part) == index:
                return index, ""
            while high - low > 2e-4:
                middle = (low + high) / 2
                low, high = (middle, high) if int(measure(*place(middle)) / part) == index else (low, middle)
            return index, clock(low, nearest=False)

        gap = lambda sun, moon: (moon - sun) % 360
        tithi, tithi_end = ends(gap, 12)
        half, half_end = ends(gap, 6)
        star, star_end = ends(lambda sun, moon: moon, 360 / 27)
        yoga, yoga_end = ends(lambda sun, moon: (sun + moon) % 360, 360 / 27)

    karana = "Kimstughna" if half == 0 else KARANAS[(half - 1) % 7] if half < 57 else ("Shakuni", "Chatushpada", "Naga")[half - 57]
    name = "Purnima" if tithi == 14 else "Amavasya" if tithi == 29 else TITHIS[tithi % 15]
    part, middle = (down - rise) / 8, (rise + down) / 2
    rahu = rise + (jps.RAHU_KAAL_PART[day.weekday()] - 1) * part
    order = ("Udveg", "Char", "Labh", "Amrit", "Kaal", "Shubh", "Rog")
    first = {6: 0, 0: 3, 1: 6, 2: 2, 3: 5, 4: 1, 5: 4}[day.weekday()]
    good = {"Amrit": "best", "Shubh": "good", "Labh": "gain", "Char": "travel"}
    slots = [(order[(first + i) % 7], rise + i * part) for i in range(8)]
    return {
        "limbs": [
            {"name": "Tithi", "value": f"{'Shukla' if tithi < 15 else 'Krishna'} {name}", "until": tithi_end},
            {"name": "Nakshatra", "value": _full(NAKS_27[star % 27][0]), "until": star_end},
            {"name": "Yoga", "value": YOGAS[yoga % 27], "until": yoga_end},
            {"name": "Karana", "value": karana, "until": half_end},
        ],
        "sunrise": clock(rise), "sunset": clock(down),
        "rahu_kaal": f"{clock(rahu)}–{clock(rahu + part)}",
        # Tradition does not use Abhijit on Wednesdays.
        "abhijit": "" if day.weekday() == 2 else f"{clock(middle - (down - rise) / 30)}–{clock(middle + (down - rise) / 30)}",
        "choghadiya": [{"name": n, "use": good[n], "time": f"{clock(t)}–{clock(t + part)}"} for n, t in slots if n in good],
    }


# ---------------------------------------------------------------- Week, month, year

def period_span(kind: str, offset: int, today: datetime) -> tuple[datetime, int, str, str]:
    """Start, length, key and label. Weeks run Sunday to Saturday; a year is twelve months from this one."""
    today = today.replace(hour=0, minute=0, second=0, microsecond=0)
    if kind == "week":
        start = today - timedelta(days=(today.weekday() + 1) % 7) + timedelta(weeks=offset)
        end = start + timedelta(days=6)
        label = f"{start.day}{'' if start.month == end.month else f' {start:%b}'} – {end.day} {end:%b}"
        return start, 7, f"{start:%Y-%m-%d}", label
    months = today.year * 12 + today.month - 1 + (offset if kind == "month" else 0)
    start = datetime(months // 12, months % 12 + 1, 1)
    if kind == "month":
        return start, calendar.monthrange(start.year, start.month)[1], f"{start:%Y-%m}", f"{start:%B %Y}"
    last = datetime((months + 11) // 12, (months + 11) % 12 + 1, 1)
    end = last + timedelta(days=calendar.monthrange(last.year, last.month)[1])
    return start, (end - start).days, f"{start:%Y-%m}", f"{start:%b %Y} – {last:%b %Y}"


@lru_cache(maxsize=64)
def _usual_scores(dob: datetime, tz: float, lat: float, lon: float, year: int) -> tuple[int, ...]:
    """A full year of daily scores for one chart, so a week is compared with that person's own weeks."""
    prof = {"name": "", "dob": dob, "tz": tz, "lat": lat, "lon": lon, "place": "", "gender": "O"}
    return tuple(d["day_score"] for d in jps.compute_micro_pulse(prof, datetime(year, 1, 1), 364))


def _versus_usual(prof: dict[str, Any], start: datetime, days: int, average: float) -> dict[str, Any]:
    scores = _usual_scores(prof["dob"], prof["tz"], prof["lat"], prof["lon"], start.year)
    windows = [statistics.mean(scores[i:i + days]) for i in range(0, len(scores) - days + 1, max(1, days // 7))]
    rank = round(100 * sum(w <= average for w in windows) / len(windows))
    words = ("one of your quieter {}s", "a little below your usual {}", "about usual for you",
             "a little above your usual {}", "one of your stronger {}s")[min(4, rank // 20)]
    return {"rank": rank, "words": words.format("week" if days == 7 else "month")}


def _why(driver: str, area: str) -> str:
    """Turn an engine rule name into a reason a reader can follow."""
    word = driver.split()
    if driver.startswith("Active "):
        return f"your {word[1]} period supports {area.lower()}"
    if driver.startswith("Double Transit"):
        return "Jupiter and Saturn both reach this area"
    if driver.startswith("Chara AD"):
        return f"your {word[2]} sign period touches this area"
    if driver.startswith("Transit ") and " in " in driver:
        return f"{word[1]} passing through adds friction"
    if driver.startswith("Transit ") and " hits " in driver:
        return f"{word[1]} is close to {word[4]}, which rules this area"
    return ""


def _reasons(drivers: list[str], area: str) -> list[str]:
    """Up to two reasons, with supporting periods joined into one."""
    lords = list(dict.fromkeys(d.split()[1] for d in drivers if d.startswith("Active ")))[:2]
    joined = [f"your {' and '.join(lords)} periods support {area.lower()}"] if len(lords) > 1 else []
    rest = [_why(d, area) for d in drivers if not (joined and d.startswith("Active "))]
    return list(dict.fromkeys(filter(None, joined + rest)))[:2]


def _areas(prof: dict[str, Any], start: datetime, days: int) -> dict[str, dict[str, Any]]:
    found = jps.evaluate_domains_at(prof, start, days)
    return {
        key: {"name": name, "support": found[key]["gain"], "pressure": found[key]["risk"],
              "why": _reasons(found[key]["drivers"], name)}
        for key, name in SCORED
    }


def _pace(score: int) -> str:
    """Words for a daily score. Cut points follow how often each level occurs across many charts."""
    return "a strong" if score >= 67 else "a good" if score >= 58 else "an ordinary" if score >= 46 else "a slow" if score >= 34 else "a weak"


def _level(support: float, pressure: float) -> str:
    backing = "well supported" if support >= 6 else "moderately supported" if support >= 4.5 else "thinly supported"
    return f"{backing}, with {'heavy' if pressure >= 4 else 'some' if pressure >= 2.5 else 'little'} pressure"


def _picks(days: list[dict[str, Any]]) -> list[dict[str, str]]:
    """The clearest day for demanding work, for people, and the one to keep light."""
    if len(days) < 2:
        return []
    work = max(days, key=lambda d: (d["load"]["Work"] != "HIGH", d["score"]))
    others = [d for d in days if d is not work]
    people = max(others, key=lambda d: (d["load"]["Family"] != "HIGH", d["slices"][2], d["score"]))
    light = min(days, key=lambda d: d["score"])
    rows = [("Demanding work", work, f"index {work['score']}"), ("Time with people", people, f"evening {people['slices'][2]}")]
    if light is not work and light is not people:
        rows.append(("Keep it light", light, f"index {light['score']}"))
    return [{"for": name, "date": d["iso"], "day": d["label"], "note": note} for name, d, note in rows]


def period_reading(row: dict[str, Any], kind: str, offset: int = 0, plans: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    now = user_now_local(row)
    start, length, key, label = period_span(kind, offset, now)
    base, prof, tz = build_engine_profile(row), living_profile(row, start), local_offset(row, start)
    end = start + timedelta(days=length - 1)
    out: dict[str, Any] = {"kind": kind, "offset": offset, "key": key, "label": label, "start": f"{start:%Y-%m-%d}",
                           "end": f"{end:%Y-%m-%d}", "today": f"{now:%Y-%m-%d}"}
    facts = [f"Period: {label} ({_day(start)} to {_day(end)} {end.year})."]

    with _SWE_LOCK:
        natal = jme.calc_positions(jme.dt_to_jd(base["dob"], base["tz"]), base["lat"], base["lon"])
        lagna = natal["Ascendant"]["sign"]
        if kind == "year":
            out["shifts"] = sky_events(base, natal, start, length, tz, bodies=("Saturn", "Jupiter", "Rahu"),
                                       stations=False, moon_phases=False, sub_periods=False)
        else:
            out["shifts"] = sky_events(base, natal, start, length, tz)
        cycle = jme.eval_vimshottari_at(prof["dob"], natal["Moon"]["lon"], start + timedelta(days=length / 2))
        facts.append(f"Life period: {cycle['MD']} main period ({CHAPTER[cycle['MD']]}), {cycle['AD']} sub-period ({CHAPTER[cycle['AD']]}).")

        if kind == "year":
            months = []
            for i in range(12):
                m = start.month - 1 + i
                first = datetime(start.year + m // 12, m % 12 + 1, 1)
                size = calendar.monthrange(first.year, first.month)[1]
                scores = _usual_scores(prof["dob"], prof["tz"], prof["lat"], prof["lon"], first.year)
                at = (first - datetime(first.year, 1, 1)).days
                months.append({"start": f"{first:%Y-%m-%d}", "name": f"{first:%b %Y}", "areas": _areas(base, first, size),
                               "average": round(statistics.mean(scores[at:at + size]))})
            out["outlook"] = {"areas": [name for _, name in SCORED],
                              "rows": [{"start": m["start"], "areas": [[a["support"], a["pressure"]] for a in m["areas"].values()]} for m in months]}
            out["highs"] = []
            for area, name in SCORED:
                best = max(months, key=lambda m: m["areas"][area]["support"] - m["areas"][area]["pressure"] / 2)
                hard = max(months, key=lambda m: m["areas"][area]["pressure"] - m["areas"][area]["support"] / 2)
                a, b = best["areas"][area], hard["areas"][area]
                a = {**a, "why": [w for w in a["why"] if "friction" not in w]}
                out["highs"].append({"name": name, "best": best["name"], "support": a["support"], "why": a["why"],
                                     "care": hard["name"] if hard is not best else "", "pressure": b["pressure"]})
                facts.append(f"The best month for {name.lower()} is {best['name']}" + (f", because {' and '.join(a['why'])}" if a["why"] else "") + "."
                             + (f" The month that asks for most care with {name.lower()} is {hard['name']}." if hard is not best else ""))
            birthday = base["dob"].replace(year=start.year, day=min(base["dob"].day, 28))
            solar = jps.compute_varshaphala(base, start.year if birthday >= start else start.year + 1)
            house = solar["muntha_house_natal"]
            out["birthday"] = {"date": f"{solar['sr_dt']:%Y-%m-%d}", "house": house, "theme": _HOUSE_THEME_SHORT[house]}
            facts.append(f"Birthday year from {solar['sr_dt'].day} {solar['sr_dt']:%b %Y}: annual focus (Muntha) in the {ordinal(house)} house, {_HOUSE_THEME_SHORT[house]}.")
        else:
            raw = jps.compute_micro_pulse(prof, start, length)
            days = []
            for d in raw:
                noon = jme.dt_to_jd(d["date"].replace(hour=12), tz)
                sky = jme.calc_positions(noon)
                rise, fall = sun_times(noon, float(row["current_lat"]), float(row["current_lon"]))
                pause = rise + (jps.RAHU_KAAL_PART[d["date"].weekday()] - 1) * (fall - rise) / 8
                days.append({
                    "iso": f"{d['date']:%Y-%m-%d}", "label": _day(d["date"]), "day": f"{d['date']:%a %d %b}", "score": d["day_score"],
                    "slices": list(d["slices"]), "tara": d["tara"].split("-", 1)[-1], "moon": d["moon_noon"],
                    "house": jme.house_from(sky["Moon"]["sign"], lagna), "pace": _pace(d["day_score"]).split()[1],
                    "pause": "-".join(f"{jme.jd_to_dt(t, tz) + timedelta(seconds=30):%H:%M}" for t in (pause, pause + (fall - rise) / 8)), "load": {k: d["headwinds"][k] for k in ("Health", "Family", "Work")},
                })
            average = round(statistics.mean(d["score"] for d in days))
            out.update(days=days, average=average, usual=_versus_usual(prof, start, length, average),
                       steady=[k for k in ("Health", "Family", "Work") if sum(d["load"][k] == "HIGH" for d in days) > length * .55])
            out["picks"] = _picks(days)
            ahead = [d for d in days if d["iso"] >= out["today"]]
            out["picks_ahead"] = _picks(ahead) if 1 < len(ahead) < len(days) else []
            facts.append(f"Overall this is {out['usual']['words']}." if out["usual"]["words"].startswith("one") else f"Overall the pace is {out['usual']['words']}.")
            if out["steady"]:
                facts.append("Areas that need a gentler pace for most of the period: " + ", ".join(
                    {"Health": "health habits and rest", "Family": "home and family", "Work": "work"}[k] for k in out["steady"]) + ".")
            meaning = {"Demanding work": "The best day to do demanding work", "Time with people": "The best evening for time with people",
                       "Keep it light": f"The slowest day of the {kind}, so plan little on it"}
            facts += [f"{meaning[p['for']]}: {p['day']}." for p in out["picks"]]
            if kind == "week":
                parts = ("morning", "midday", "evening")
                for d in days:
                    top, low = max(range(3), key=d["slices"].__getitem__), min(range(3), key=d["slices"].__getitem__)
                    swing = f", best in the {parts[top]} and slowest in the {parts[low]}" if d["slices"][top] - d["slices"][low] >= 16 else ""
                    facts.append(f"{d['label']} is {_pace(d['score'])} day{swing}. Attention goes to {_HOUSE_THEME_SHORT[d['house']]}.")
            else:
                ranked = sorted(days, key=lambda d: d["score"])
                facts.append("The strongest days: " + ", ".join(d["label"] for d in sorted(ranked[-4:], key=lambda d: d["iso"])) + ".")
                facts.append("The weakest days, to keep light: " + ", ".join(d["label"] for d in sorted(ranked[:4], key=lambda d: d["iso"])) + ".")
                before = start - timedelta(days=1)
                last = _areas(base, before.replace(day=1), before.day)
                out["areas"] = [{**a, "change": round(a["support"] - last[k]["support"], 1)} for k, a in _areas(base, start, length).items()]
                for a in out["areas"]:
                    moved = f"{'better' if a['change'] > 0 else 'less'} supported than last month" if abs(a["change"]) >= .5 else "much like last month"
                    facts.append(f"This month {a['name'].lower()} is {_level(a['support'], a['pressure'])}. It is {moved}." + (f" Reason: {' and '.join(a['why'])}." if a["why"] else ""))

    for e in out["shifts"]:
        when = datetime.strptime(e["date"], "%Y-%m-%d")
        e["day"] = _day(when) if kind != "year" else f"{when.day} {when:%b %Y}"
        facts.append(f"{e['day']}: {e['title']}. {e['meaning']}")
    out["plans"] = [p for p in plans or [] if any(out["start"] <= d <= out["end"] for d in p["dates"])][:3] if kind != "year" else []
    facts += [f"The user's own saved plan, for {_day(datetime.fromisoformat(p['dates'][0]))}: {p['title']}." for p in out["plans"]]
    for d in out.get("days", []):
        d["theme"] = _HOUSE_THEME_SHORT[d["house"]]
    out["facts"] = facts
    out["draft"] = _draft(out)
    return out


def _draft(r: dict[str, Any]) -> dict[str, str]:
    """Plain text from the same findings, for when the writer is unavailable."""
    turn = next((s for s in r["shifts"] if s["badge"] != "MOON"), None)
    shift = f" {turn['title']} on {turn['day']}. {turn['meaning']}" if turn else ""
    if r["kind"] == "year":
        area = {h["name"]: h for h in r["highs"]}
        say = lambda n: f"{area[n]['best']} carries the most support" + (f", and {area[n]['care']} asks for more care." if area[n]["care"] else ".")
        return {"headline": f"A year about {r['birthday']['theme']}", "story": f"From your birthday, the annual focus moves to your {ordinal(r['birthday']['house'])} house.{shift}",
                "work": say("Work"), "money": say("Money"), "love": say("Love and home"), "question": "Which one thing do you want this year to be remembered for?"}
    pick = {p["for"]: p for p in r["picks"]}
    unit = "week" if r["kind"] == "week" else "month"
    text = {"headline": f"{r['usual']['words'][0].upper()}{r['usual']['words'][1:]}",
            "story": f"The daily index averages {r['average']}, where 50 is typical.{shift}",
            "work": f"Put demanding work on {pick['Demanding work']['day']}."}
    if unit == "week":
        light = pick.get("Keep it light")
        return {**text, "people": f"{pick['Time with people']['day']} has the easiest evening for company.",
                "rest": f"Keep {light['day']} light." if light else "No day stands out as heavy, so spread rest evenly.",
                "question": "What would make this week feel finished?"}
    area = {a["name"]: a for a in r["areas"]}
    say = lambda n: f"{n} is {_level(area[n]['support'], area[n]['pressure'])}."
    return {**text, "money": say("Money"), "love": say("Love and home"), "question": "What do you want to be true by the end of this month?"}


# ---------------------------------------------------------------- Birth chart

def _houses_ruled(planet: str, lagna: int) -> list[int]:
    return sorted(jme.house_from(s, lagna) for s in range(12) if jme.SIGN_LORDS[s] == planet)


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def combinations(natal: dict[str, Any]) -> list[dict[str, str]]:
    """Named yogas whose textbook condition this chart meets. The condition is shown with each."""
    lagna, moon = natal["Ascendant"]["sign"], natal["Moon"]["sign"]
    house = {p: jme.house_from(natal[p]["sign"], lagna) for p in SEVEN}
    lord = {h: jme.SIGN_LORDS[(lagna + h - 1) % 12] for h in range(1, 13)}
    found: list[dict[str, str]] = []
    add = lambda name, meaning, rule: found.append({"name": name, "meaning": meaning, "rule": rule})

    for planet, name, meaning in (("Mars", "Ruchaka", "courage and drive"), ("Mercury", "Bhadra", "skill with words and numbers"),
                                  ("Jupiter", "Hamsa", "good judgement and goodwill"), ("Venus", "Malavya", "charm and comfort"),
                                  ("Saturn", "Shasha", "endurance and authority earned over time")):
        if house[planet] in KENDRA and natal[planet]["dignity"] in ("Exalted", "OwnSign"):
            add(f"{name} yoga", f"Traditionally linked to {meaning}.",
                f"{planet} is {'exalted' if natal[planet]['dignity'] == 'Exalted' else 'in its own sign'} in the {ordinal(house[planet])} house.")
    from_moon = jme.house_from(natal["Jupiter"]["sign"], moon)
    if from_moon in KENDRA:
        add("Gajakesari yoga", "Traditionally linked to being respected and well advised.", f"Jupiter is {ordinal(from_moon)} from the Moon.")
    if natal["Sun"]["sign"] == natal["Mercury"]["sign"]:
        add("Budhaditya yoga", "Traditionally linked to a quick, capable mind.", f"The Sun and Mercury share {jme.SIGNS[natal['Sun']['sign']]}.")
    if (natal["Mars"]["sign"] - moon) % 12 in (0, 6):
        add("Chandra-Mangala yoga", "Traditionally linked to earning through your own push.", "The Moon and Mars are together or opposite.")
    for planet in SEVEN:
        ruled = set(_houses_ruled(planet, lagna))
        if ruled & {4, 7, 10} and ruled & {5, 9}:
            add(f"{planet} as yogakaraka", "One planet carries both effort and luck, so its periods tend to matter more.",
                f"{planet} rules your {_join([ordinal(h) for h in sorted(ruled)])} houses.")
    pairs: set[frozenset[str]] = set()
    for a in (4, 7, 10):
        for b in (5, 9):
            pair = frozenset((lord[a], lord[b]))
            if len(pair) == 2 and pair not in pairs and natal[lord[a]]["sign"] == natal[lord[b]]["sign"]:
                pairs.add(pair)
                add("Raja yoga", "Traditionally linked to rising through responsibility.",
                    f"{lord[a]} ({ordinal(a)} lord) and {lord[b]} ({ordinal(b)} lord) share your {ordinal(house[lord[a]])} house.")
    for h, name in ((6, "Harsha"), (8, "Sarala"), (12, "Vimala")):
        if house[lord[h]] in HARD:
            add(f"{name} yoga", "Traditionally linked to gaining from a setback.", f"The {ordinal(h)} lord {lord[h]} is in the {ordinal(house[lord[h]])} house.")
    for planet in SEVEN:
        if natal[planet]["dignity"] != "Debilitated":
            continue
        sign = natal[planet]["sign"]
        rescuers = {jme.SIGN_LORDS[sign]} | {p for p, s in jme.EXALT_SIGN.items() if s == sign and p in SEVEN}
        hero = next((r for r in sorted(rescuers) if r != planet and (house[r] in KENDRA or jme.house_from(natal[r]["sign"], moon) in KENDRA)), None)
        if hero:
            add("Neecha bhanga", "Traditionally, a weak start that turns into a strength.", f"{planet} is debilitated, and {hero} stands in an angle to support it.")
    return found


@lru_cache(maxsize=48)
def _saturn_near_moon(moon: int, today: str) -> tuple[tuple[str, str, int], ...]:
    """Saturn's passes through the signs before, on and after the Moon, from 32 years back to 32 ahead."""
    def step(jd: float) -> int:
        return ((int(swe.calc_ut(jd, swe.SATURN, jme.SWE_FLAGS)[0][0] // 30) - moon + 1) % 12) + 1

    jd, spans, open_at = jme.dt_to_jd(datetime.strptime(today, "%Y-%m-%d") - timedelta(days=11688)), [], None
    stop, last = jd + 23376, step(jd)
    if last <= 3:
        open_at = jd
    while jd < stop:
        jd += 8
        now = step(jd)
        if now == last:
            continue
        low, high = jd - 8, jd
        while high - low > .02:
            middle = (low + high) / 2
            low, high = (middle, high) if step(middle) == last else (low, middle)
        if last <= 3 and open_at:
            spans.append((f"{jme.jd_to_dt(open_at):%Y-%m-%d}", f"{jme.jd_to_dt(high):%Y-%m-%d}", last))
        open_at, last = high if now <= 3 else None, now
    return tuple(spans)


def checks(natal: dict[str, Any], today: datetime) -> list[dict[str, Any]]:
    """Three checks people ask about, with the rule used and no alarm."""
    moon, mars = natal["Moon"]["sign"], natal["Mars"]["sign"]
    spans = _saturn_near_moon(moon, f"{today:%Y-%m-%d}")
    rounds: list[list[tuple[str, str, int]]] = []
    for s in spans:  # Saturn backs out and returns, so passes within three years belong to one round.
        near = rounds and (datetime.strptime(s[0], "%Y-%m-%d") - datetime.strptime(rounds[-1][-1][1], "%Y-%m-%d")).days < 1000
        rounds[-1].append(s) if near else rounds.append([s])
    iso = f"{today:%Y-%m-%d}"
    month = lambda d: f"{datetime.strptime(d, '%Y-%m-%d'):%b %Y}"
    current = next((r for r in rounds if r[0][0] <= iso <= r[-1][1]), None)
    if current:
        phase = next((s for s in current if s[0] <= iso <= s[1]), None)
        part = {1: "first", 2: "middle", 3: "last"}[phase[2]] if phase else ""
        left = [s for s in current if s[2] == phase[2]][-1][1] if phase else ""
        sade = {"name": "Sade Sati", "on": True, "result": f"Running, {month(current[0][0])} to {month(current[-1][1])}",
                "detail": (f"You are in the {part} part, until {month(left)}. " if phase else "Saturn has stepped out for now and returns. ")
                + "Tradition treats it as a stretch of responsibility and simplifying. Everyone has it about every 30 years."}
    else:
        ahead = next((r for r in rounds if r[0][0] > iso), None)
        sade = {"name": "Sade Sati", "on": False, "result": "Not running" + (f". Next from {month(ahead[0][0])}" if ahead else ""),
                "detail": "It runs while Saturn passes the signs before, on and after your Moon."}

    counts = [f"your {name} ({ordinal(h)})" for name, ref in (("rising sign", natal["Ascendant"]["sign"]), ("Moon", moon), ("Venus", natal["Venus"]["sign"]))
              if (h := jme.house_from(mars, ref)) in (1, 2, 4, 7, 8, 12)]
    eased = []
    if natal["Mars"]["dignity"] in ("Exalted", "OwnSign"):
        eased.append("Mars is strong in its sign")
    if mars == natal["Jupiter"]["sign"] or mars in jme.parashari_aspects("Jupiter", natal["Jupiter"]["sign"]):
        eased.append("Jupiter influences Mars")
    mangal = {"name": "Mangal Dosha", "on": bool(counts), "result": f"Counts from {_join(counts)}" if counts else "Not present",
              "detail": (f"Commonly set aside because {_join(eased)}. " if counts and eased else "")
              + "It is used when matching charts for marriage, and schools differ on the rule. It does not predict how a marriage goes."}

    side = [(natal[p]["lon"] - natal["Rahu"]["lon"]) % 360 < 180 for p in SEVEN]
    kaal = {"name": "Kaal Sarp", "on": len(set(side)) == 1, "result": "Present" if len(set(side)) == 1 else "Not present",
            "detail": "It applies when all seven planets sit on one side of the line between Rahu and Ketu. Older texts do not describe it."}
    return [sade, mangal, kaal]


def chapters(prof: dict[str, Any], natal: dict[str, Any], today: datetime) -> dict[str, Any]:
    """Main periods from birth to two beyond the current one, and the sub-periods of the current one."""
    lagna, moon = natal["Ascendant"]["sign"], natal["Moon"]["lon"]

    def describe(planet: str) -> str:
        house = jme.house_from(natal[planet]["sign"], lagna)
        ruled = _houses_ruled(planet, lagna)
        return (f"{CHAPTER[planet][0].upper()}{CHAPTER[planet][1:]}. In your chart {planet} sits in the {ordinal(house)} house"
                + (f" and rules the {_join([ordinal(h) for h in ruled])}" if ruled else "") + f", so it works through {THROUGH[house]}.")

    def item(planet: str, span: tuple[datetime, datetime]) -> dict[str, Any]:
        begin = max(span[0], prof["dob"])
        state = "past" if span[1] <= today else "now" if span[0] <= today else "next"
        return {"planet": planet, "start": f"{begin:%Y-%m-%d}", "end": f"{span[1]:%Y-%m-%d}", "state": state, "text": describe(planet),
                "progress": round(100 * (today - begin) / (span[1] - begin)) if state == "now" else None}

    main, when, beyond = [], prof["dob"], 0
    while beyond < 3:
        v = jme.eval_vimshottari_at(prof["dob"], moon, when)
        main.append(item(v["MD"], v["md_range"]))
        when = v["md_range"][1] + timedelta(hours=1)
        beyond += main[-1]["state"] != "past"
    now = jme.eval_vimshottari_at(prof["dob"], moon, today)
    parts, when = [], max(now["md_range"][0], prof["dob"]) + timedelta(hours=1)
    while when < now["md_range"][1] - timedelta(hours=2):
        v = jme.eval_vimshottari_at(prof["dob"], moon, when)
        parts.append(item(v["AD"], v["ad_range"]))
        when = v["ad_range"][1] + timedelta(hours=1)
    return {"main": main, "parts": parts}


def portrait(row: dict[str, Any]) -> dict[str, Any]:
    prof, now = build_engine_profile(row), user_now_local(row)
    with _SWE_LOCK:
        natal = jme.calc_positions(jme.dt_to_jd(prof["dob"], prof["tz"]), prof["lat"], prof["lon"])
        power = {p: v["ratio_pct"] for p, v in jps.compute_shadbala_and_chalit(prof)["shadbala"].items() if p in SEVEN}
        life = chapters(prof, natal, now)
        tests = checks(natal, now)
    lagna = natal["Ascendant"]["sign"]
    sign = {p: jme.SIGNS[v["sign"]] for p, v in natal.items()}
    house = {p: jme.house_from(v["sign"], lagna) for p, v in natal.items()}
    star, rising_star = _star(natal["Moon"]["lon"]), _star(natal["Ascendant"]["lon"])
    lesson = max(SEVEN, key=lambda p: natal[p]["lon"] % 30)
    order = sorted(power, key=power.get, reverse=True)
    edge = natal["Ascendant"]["lon"] % 30
    other = jme.SIGNS[(lagna + (1 if edge > 15 else -1)) % 12] if min(edge, 30 - edge) < .5 else ""

    traits = [
        {"key": "rising", "name": "How you come across", "text": RISING[sign["Ascendant"]], "from": f"{sign['Ascendant']} rising, in {_full(rising_star)}"},
        {"key": "moon", "name": "How you feel and settle", "text": MOON[sign["Moon"]], "from": f"Moon in {sign['Moon']}, {ordinal(house['Moon'])} house"},
        {"key": "star", "name": "Your instinct", "text": STAR[star], "from": f"Birth star {_full(star)}"},
        {"key": "lesson", "name": "What you keep learning", "text": f"Life keeps asking you {LESSON[lesson]}.", "from": f"{lesson} has the highest degree in its sign (Atmakaraka)"},
        {"key": "strength", "name": "What you can lean on", "text": f"{STRONG[order[0]]} {STRONG[order[1]]}",
         "from": f"{order[0]} and {order[1]} are your strongest planets ({power[order[0]]:.0f}% and {power[order[1]]:.0f}% of the traditional minimum)"},
        {"key": "watch", "name": "What needs more care", "text": QUIET[order[-1]], "from": f"{order[-1]} is your quietest planet ({power[order[-1]]:.0f}% of the traditional minimum)"},
    ]
    if other:
        traits[0]["note"] = f"Your rising sign is very close to {other}. If the {other} description fits better, check your birth time."

    areas = []
    for key, name, h in AREAS:
        s = (lagna + h - 1) % 12
        ruler, guests = jme.SIGN_LORDS[s], [p for p in (*SEVEN, "Rahu", "Ketu") if house[p] == h]
        text = RULED_BY[key][ruler] + (" Its ruler is at home here, which steadies it." if house[ruler] == h else f" It opens up through {THROUGH[house[ruler]]}.")
        text += "".join(f" {p} here {GUEST[p]}." for p in guests[:2])
        dignity = {"Exalted": ", exalted", "OwnSign": ", in its own sign", "Debilitated": ", debilitated"}.get(natal[ruler]["dignity"], "")
        areas.append({"key": key, "name": name, "text": text, "from": f"{ordinal(h)} house {jme.SIGNS[s]}; its ruler {ruler} is in the {ordinal(house[ruler])} house, {sign[ruler]}{dignity}"
                      + (f"; {_join(guests)} here" if guests else "")})
    yogas = combinations(natal)
    chapter = next(c for c in life["main"] if c["state"] == "now")
    facts = [f"{t['name']} [{t['key']}]: {t['text']} (from: {t['from']})" for t in traits]
    facts += [f"{a['name']} [{a['key']}]: {a['text']} (from: {a['from']})" for a in areas]
    facts += [f"{y['name']}: {y['meaning']} ({y['rule']})" for y in yogas]
    facts.append(f"Current life chapter: {chapter['planet']} main period, {chapter['start'][:4]} to {chapter['end'][:4]}. {chapter['text']}")
    first, second = RISING[sign["Ascendant"]], MOON[sign["Moon"]]
    return {
        "kind": "portrait", "key": "birth", "title": f"{sign['Ascendant']} rising, {sign['Moon']} Moon", "traits": traits, "areas": areas,
        "strengths": [{"planet": p, "percent": round(power[p]), "text": STRONG[p] if power[p] >= 100 else QUIET[p]} for p in order],
        "combinations": yogas, "checks": tests, "chapters": life, "facts": facts,
        "draft": {"headline": first.split(". ")[0] + ".", "story": f"{first}\n\n{second} {STAR[star]}\n\n{STRONG[order[0]]} {QUIET[order[-1]]}",
                  **{t["key"]: t["text"] for t in traits}, **{a["key"]: a["text"] for a in areas}},
    }
