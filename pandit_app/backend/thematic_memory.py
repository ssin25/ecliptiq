"""
Continuous Background Chat Essence Analyzer, Fast Identifier Indexer &
Query-Selective Thematized Long-Term Memory Engine.

3-Layer Persistence Architecture in SQLite (`MultiUserDB`):
  1. Layer 1 — Bounded Raw Chat History (`chat_messages`, 30-day rolling window):
     Tracks `turn_id`, `analyzed_at`, and `essence_key` so zero substantive exchanges are missed.
  2. Layer 2 — Persistent Chat Essence Ledger (`chat_essences`):
     Continuously distills each substantive exchange (and merges follow-ups on the same topic!)
     into its actual **Crux, User Intent, Primary/Secondary Themes, Actionable Takeaway, Entities,
     and Status (`active` | `resolved` | `recurring`)** — surviving beyond the 30-day raw prune.
  3. Layer 3 — Fast Query-Search Identifier Layer (`essence_identifiers` + FTS5 `chat_essences_fts`
     + 7 `thematic_memories` buckets):
     Maintains `#identifier` handles (places, people, dates, topic slugs, intents, keywords) plus
     Porter-stemmed BM25 full-text search so next-time queries recall exact prior context in <2ms.
"""

from __future__ import annotations

import json
import logging
import queue
import re
import threading
import time
from datetime import datetime
from typing import Any

from db import (
    MEMORY_THEMES,
    MultiUserDB,
    format_display_tag,
    normalize_identifier,
    resolve_gemini_api_key,
    utc_now,
)

logger = logging.getLogger("pandit_app.thematic_memory")

THEME_KEYWORDS: dict[str, tuple[str, ...]] = {
    "career_work": (
        "job", "work", "office", "career", "promotion", "hike", "salary", "boss", "manager",
        "interview", "switch", "business", "startup", "project", "role", "colleague", "layoff",
    ),
    "health_vitality": (
        "health", "pain", "sleep", "gut", "gerd", "acidity", "stomach", "bp", "blood pressure",
        "heart", "lipid", "cholesterol", "knee", "back", "fever", "cold", "tired", "fatigue",
        "energy", "hospital", "doctor", "medicine", "anxiety", "stress", "thyroid",
    ),
    "family_relationships": (
        "wife", "husband", "spouse", "partner", "marriage", "married", "daughter", "son", "child",
        "kid", "baby", "mother", "mom", "father", "dad", "parents", "family", "home", "in-laws",
        "relationship", "love", "fight", "harmony", "crush", "lover",
    ),
    "travel_relocation": (
        "trip", "travel", "flight", "vacation", "holiday", "visit", "relocate", "move", "abroad",
        "foreign", "visa", "city", "drive", "hotel", "weekend", "tour", "hill", "mountains",
    ),
    "wealth_property": (
        "money", "wealth", "property", "house", "flat", "land", "buy", "loan", "emi", "invest",
        "stock", "gold", "finance", "savings", "car", "vehicle", "expense",
    ),
    "spiritual_habits": (
        "mantra", "puja", "sadhana", "meditation", "chalisa", "remedy", "upaya", "fasting",
        "routine", "habit", "gym", "swim", "workout", "temple", "spiritual",
    ),
}

_PERSON_ROLES = (
    "wife", "husband", "spouse", "partner", "lover", "crush", "girlfriend", "boyfriend",
    "daughter", "son", "child", "father", "dad", "mother", "mom", "parents", "brother", "sister", "friend",
)

_PLACE_STOPWORDS = frozenset({
    "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday",
    "January", "February", "March", "April", "May", "June", "July", "August",
    "September", "October", "November", "December", "Jan", "Feb", "Mar", "Apr",
    "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec", "Today", "Tomorrow", "Tonight",
    "Morning", "Midday", "Evening", "Night", "What", "When", "Where", "Which", "How",
    "Tell", "Show", "Explain", "Map", "Help", "About", "Orbit", "Moon", "Sun", "Mars",
    "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu", "Aries", "Taurus", "Gemini",
    "Cancer", "Leo", "Virgo", "Libra", "Scorpio", "Sagittarius", "Capricorn", "Aquarius", "Pisces",
})

_QUOTE_PREFIX_RE = re.compile(r"^About this part of your answer:\s*[“\"]([\s\S]+?)[”\"]\s*\n\n", re.I)
_HIGHLIGHT_RE = re.compile(r"==([^=\n]{4,140})==")
_CALLOUT_RE = re.compile(r"^>\s*\[!(?:TIP|KEY|WATCH|NOTE)\]\s*\n>\s*([^\n]+)", re.M | re.I)


def detect_relevant_themes(user_text: str, extra_themes: list[str] | None = None) -> list[str]:
    """Deterministically pick `core_identity` + up to 2 most relevant thematic memory buckets."""
    low = (user_text or "").lower()
    scored: list[tuple[int, str]] = []
    for theme, words in THEME_KEYWORDS.items():
        hits = sum(1 for w in words if w in low)
        if hits > 0:
            scored.append((hits, theme))
    scored.sort(reverse=True)
    chosen = ["core_identity"]
    for _, th in scored[:2]:
        if th not in chosen:
            chosen.append(th)
    for el in extra_themes or []:
        if el in MEMORY_THEMES and el not in chosen:
            chosen.append(el)
    return chosen[:3]


def retrieve_query_memory_bundle(
    db: MultiUserDB,
    user_id: str,
    relevant_themes: list[str],
    query_text: str = "",
) -> dict[str, Any]:
    """
    Assemble a surgical (<550 token) personalized context bundle combining:
      1. Selected 7-bucket `thematic_memories`
      2. Fast DB Identifier + FTS5 recall from `chat_essences` (crux, intent, prior takeaway, #tags)
      3. Immediate last 2 exchanges (`chat_messages`) for conversational continuity
    """
    memories = db.get_thematic_memories(user_id, themes=relevant_themes)
    blocks: list[str] = []

    if memories:
        mem_lines: list[str] = []
        for th in relevant_themes:
            item = memories.get(th)
            if not item:
                continue
            pts = item.get("key_points") or []
            summary = (item.get("summary_text") or "").strip()
            if not pts and not summary:
                continue
            mem_lines.append(f"• [{th}]: {summary}" + (f" | Key facts: {'; '.join(pts[-5:])}" if pts else ""))
        if mem_lines:
            blocks.append("[Personalized User Memory (Selected Themes Only)]\n" + "\n".join(mem_lines))

    matched_essences = db.search_chat_essences(
        user_id,
        query_text,
        themes=relevant_themes,
        limit=4,
        include_fallback_active=bool(query_text.strip()),
    )
    if matched_essences:
        ess_lines: list[str] = []
        for e in matched_essences:
            tags_s = ", ".join((e.get("identifiers") or [])[:5])
            take = f" | Prior takeaway: {e['takeaway']}" if e.get("takeaway") else ""
            ess_lines.append(
                f"• [{e['essence_key']} | {e['primary_theme']} | intent={e['user_intent']}]: "
                f"{e['title']} — {e['crux']}{take}" + (f" ({tags_s})" if tags_s else "")
            )
        blocks.append("[Recalled Conversation Essences (DB Identifier Index)]\n" + "\n".join(ess_lines))

    recent_msgs = db.get_recent_chat_messages(user_id, limit=4)
    if recent_msgs:
        rec_lines = [f"{m['role'].title()}: {m['content'][:320]}" for m in recent_msgs[-4:]]
        blocks.append("[Immediate Recent Context]\n" + "\n".join(rec_lines))

    return {
        "context_text": "\n\n".join(blocks),
        "matched_essences": [
            {
                "id": e["id"],
                "essence_key": e["essence_key"],
                "title": e["title"],
                "primary_theme": e["primary_theme"],
                "user_intent": e["user_intent"],
                "identifiers": (e.get("identifiers") or [])[:5],
                "matched_identifiers": e.get("matched_identifiers") or [],
            }
            for e in matched_essences
        ],
    }


def build_selective_memory_context(
    db: MultiUserDB,
    user_id: str,
    relevant_themes: list[str],
    query_text: str = "",
) -> str:
    """Backward-compatible string wrapper around `retrieve_query_memory_bundle`."""
    return retrieve_query_memory_bundle(db, user_id, relevant_themes, query_text=query_text)["context_text"]


def seed_initial_memory_from_onboarding(
    db: MultiUserDB,
    user_id: str,
    profile_row: dict[str, Any],
    events: list[dict[str, str]],
) -> None:
    """Seed clean initial thematic buckets right at onboarding from the user's stated life events!"""
    core_pts = [
        f"Lives in {profile_row['current_city']}",
        f"Rectified Lagna: {json.loads(profile_row.get('natal_summary_json') or '{}').get('lagna_sign', '')}",
    ]
    db.upsert_thematic_memory(
        user_id,
        "core_identity",
        f"{profile_row['full_name']} ({profile_row['gender']}), currently based in {profile_row['current_city']}.",
        core_pts,
    )

    cat_to_theme = {
        "career_breakthrough": "career_work",
        "job_switch_or_hike": "career_work",
        "marriage_relationship": "family_relationships",
        "childbirth": "family_relationships",
        "property_or_home": "wealth_property",
        "major_travel_relocation": "travel_relocation",
        "health_or_accident_crisis": "health_vitality",
    }
    grouped: dict[str, list[str]] = {}
    for ev in events:
        th = cat_to_theme.get(ev.get("category") or "")
        if th and ev.get("event_date"):
            grouped.setdefault(th, []).append(f"{ev.get('title') or ev['category']} ({ev['event_date']})")

    for th, pts in grouped.items():
        db.upsert_thematic_memory(
            user_id,
            th,
            f"Verified past milestones: {', '.join(pts[:5])}.",
            pts[:8],
        )


def _strip_reply_markup(reply_text: str) -> str:
    txt = re.sub(r"```followups[\s\S]*?```", "", reply_text or "")
    txt = re.sub(r"```\w*\n?[\s\S]*?```", "", txt)
    txt = re.sub(r"^\s*\{\{[^}]+\}\}\s*$", "", txt, flags=re.M)
    txt = re.sub(r"</?(?:details|summary)>", "", txt)
    txt = re.sub(r"\n{3,}", "\n\n", txt)
    return txt.strip()


def _infer_primary_and_secondary_themes(user_text: str, touched_themes: list[str] | None = None) -> tuple[str, list[str]]:
    low = (user_text or "").lower()
    scored: list[tuple[int, str]] = []
    for theme, words in THEME_KEYWORDS.items():
        hits = sum(1 for w in words if re.search(r"(?<!\w)" + re.escape(w) + r"(?!\w)", low))
        if hits > 0:
            scored.append((hits, theme))
    scored.sort(reverse=True)
    ordered = [th for _, th in scored]
    for th in touched_themes or []:
        if th in MEMORY_THEMES and th not in ("core_identity", "spiritual_habits") and th not in ordered:
            ordered.append(th)
    if not ordered:
        for th in touched_themes or []:
            if th in MEMORY_THEMES and th != "core_identity" and th not in ordered:
                ordered.append(th)
    primary = ordered[0] if ordered else "core_identity"
    secondary = [t for t in ordered[1:3] if t != primary]
    return primary, secondary


def _infer_user_intent(user_text: str, intent_tier: str, primary_theme: str) -> str:
    low = (user_text or "").lower()
    if re.search(r"\b(trip|travel|drive|flight|vacation|holiday|visit|relocat|hotel)\b", low):
        return "trip_planning"
    if re.search(r"\b(decide|decision|option|compare|vs\b|versus|should\s+i|whether|confused|weighing)\b", low):
        return "decision_weighing"
    if re.search(r"\b(birth\s+chart|houses?|lagna|rising|nakshatra|dasha|placements?|explain\s+my\s+chart)\b", low):
        return "chart_understanding"
    if primary_theme == "career_work" or re.search(r"\b(career|job|promotion|hike|salary|switch|role|interview)\b", low):
        return "career_growth"
    if primary_theme == "wealth_property" or re.search(r"\b(property|house|flat|land|money|wealth|invest|loan)\b", low):
        return "wealth_property"
    if primary_theme == "health_vitality" or re.search(r"\b(health|sleep|gerd|acidity|pain|energy|stress|knee|gut)\b", low):
        return "health_vitality"
    if intent_tier == "relationship_or_person" or primary_theme == "family_relationships":
        return "relationship_harmony"
    if intent_tier in ("daily_check", "acute_prashna"):
        return "daily_timing"
    if intent_tier == "short_window":
        return "window_planning"
    if intent_tier == "long_term_macro":
        return "macro_outlook"
    return "general_guidance"


def _extract_deterministic_essence(
    db: MultiUserDB,
    user_id: str,
    user_text: str,
    reply_text: str,
    touched_themes: list[str] | None = None,
    intent_tier: str = "",
    created_at_iso: str = "",
) -> dict[str, Any]:
    """Zero-latency deterministic extractor guaranteeing rich crux & #identifiers even offline."""
    clean_q = _QUOTE_PREFIX_RE.sub("", (user_text or "").strip()).strip()
    low_q = clean_q.lower()
    clean_r = _strip_reply_markup(reply_text)

    primary_theme, secondary_themes = _infer_primary_and_secondary_themes(clean_q, touched_themes)
    user_intent = _infer_user_intent(clean_q, intent_tier, primary_theme)
    intent_theme_anchor = {
        "trip_planning": "travel_relocation",
        "career_growth": "career_work",
        "wealth_property": "wealth_property",
        "health_vitality": "health_vitality",
    }.get(user_intent)
    if intent_theme_anchor and intent_theme_anchor != primary_theme:
        secondary_themes = [
            t for t in [primary_theme, *secondary_themes]
            if t != intent_theme_anchor and t != "core_identity"
        ][:2]
        primary_theme = intent_theme_anchor

    # 1. Extract People (Orbit contacts + family roles)
    people: list[str] = []
    seen_p: set[str] = set()
    try:
        for c in db.resolve_contacts_mentioned(user_id, clean_q):
            for nm in (c["name"], c["relationship"]):
                if nm and nm.casefold() not in seen_p:
                    seen_p.add(nm.casefold())
                    people.append(nm)
    except Exception:
        pass
    for role in _PERSON_ROLES:
        if re.search(r"(?<!\w)" + re.escape(role) + r"(?!\w)", low_q) and role not in seen_p:
            seen_p.add(role)
            people.append(role)

    # 2. Extract Places (preposition-anchored destination/city names, including lowercase chat typing!)
    places: list[str] = []
    seen_pl: set[str] = set()
    _NON_PLACE_WORDS = {
        "me", "my", "us", "our", "you", "him", "her", "them", "it", "this", "that", "there", "here",
        "work", "office", "home", "job", "bed", "gym", "sleep", "peace", "short", "detail", "hindi",
        "english", "table", "diagram", "timeline", "now", "today", "tomorrow", "tonight", "next",
        "know", "see", "go", "do", "make", "plan", "talk", "buy", "switch", "move", "stay", "leave",
        "wife", "husband", "daughter", "son", "father", "mother", "dad", "mom", "parents", "family",
        "partner", "friend", "kids", "child", "orbit", "chart",
    }
    for m in re.finditer(
        r"\b(?:to|in|near|around|from|visit(?:ing)?|towards)\s+([A-Za-z][a-zA-Z]{3,22}(?:\s+[A-Z][a-zA-Z]{2,20})?)\b",
        clean_q,
    ):
        cand = m.group(1).strip()
        first_w = cand.split()[0]
        if (
            first_w.title() in _PLACE_STOPWORDS
            or cand.lower() in _NON_PLACE_WORDS
            or first_w.lower() in _NON_PLACE_WORDS
        ):
            continue
        # Accept capitalized proper nouns OR destination nouns after 'to'/'in'/'near' in travel queries
        is_cap = cand[0].isupper()
        is_travel_dest = user_intent == "trip_planning" and m.group(0).lower().startswith(("to ", "in ", "near ", "visit"))
        if (is_cap or is_travel_dest) and cand.casefold() not in seen_pl:
            seen_pl.add(cand.casefold())
            places.append(cand.title() if not is_cap else cand)

    # 3. Extract Dates / Time Windows
    dates: list[str] = []
    for dm in re.findall(r"\b(20\d{2}-\d{2}(?:-\d{2})?)\b", clean_q):
        if dm not in dates:
            dates.append(dm)
    for ym in re.findall(r"\b(20\d{2})\b", clean_q):
        if ym not in dates and not any(d.startswith(ym) for d in dates):
            dates.append(ym)
    if not dates:
        ref_iso = (created_at_iso or utc_now().isoformat())[:7]
        if re.match(r"^20\d{2}-\d{2}$", ref_iso) and user_intent in ("trip_planning", "daily_timing", "window_planning"):
            dates.append(ref_iso)

    # 4. Extract Salient Domain Topics
    topics: list[str] = []
    for words in THEME_KEYWORDS.values():
        for w in words:
            if re.search(r"(?<!\w)" + re.escape(w) + r"(?!\w)", low_q) and w not in topics and w not in seen_p:
                topics.append(w)
                if len(topics) >= 4:
                    break
        if len(topics) >= 4:
            break

    # 5. Build Takeaway & Crux
    hl = _HIGHLIGHT_RE.search(reply_text or "")
    co = _CALLOUT_RE.search(reply_text or "")
    first_sent = ""
    if clean_r:
        plain_one = re.sub(r"[*_`#>]+|==", "", clean_r).strip()
        first_sent = re.split(r"(?<=[.!?])\s+|\n+", plain_one)[0].strip()[:210]
    takeaway = (hl.group(1).strip() if hl else (co.group(1).strip() if co else first_sent))[:240]

    q_compact = re.sub(r"\s+", " ", clean_q).strip()
    if len(q_compact) > 135:
        q_compact = q_compact[:132].rsplit(" ", 1)[0] + "..."
    crux = f"Asked: {q_compact}" + (f" — Key guidance: {first_sent}" if first_sent else "")
    crux = crux[:380]

    # 6. Build Title & Canonical `essence_key` (reusing existing active essence if topic matches!)
    slug_parts: list[str] = []
    for pl in places[:1]:
        slug_parts.append(normalize_identifier(pl))
    for tp in topics[:2]:
        nt = normalize_identifier(tp)
        if nt and nt not in slug_parts:
            slug_parts.append(nt)
    for pp in people[:1]:
        np_id = normalize_identifier(pp)
        if np_id and np_id not in slug_parts and len(slug_parts) < 3:
            slug_parts.append(np_id)
    if not slug_parts:
        slug_parts.append(normalize_identifier(user_intent.replace("_", "-")))
    if dates and len(slug_parts) < 4:
        slug_parts.append(normalize_identifier(dates[0][:7]))

    candidate_key = "-".join(p for p in slug_parts if p)[:46] or "chat-essence"

    # Check if an existing active essence for this user clearly represents the SAME ongoing thread
    existing_essences = db.list_chat_essences(user_id, limit=15)
    cand_tokens = set(
        normalize_identifier(x)
        for x in [*places, *people, *topics]
        if normalize_identifier(x)
    )
    matched_existing_key = ""
    best_overlap = 0.0
    for ex in existing_essences:
        if ex.get("status") == "resolved":
            continue
        ex_ent = ex.get("entities") or {}
        ex_places = {normalize_identifier(x) for x in (ex_ent.get("places") or []) if normalize_identifier(x)}
        ex_all = {
            normalize_identifier(t)
            for t in [*(ex.get("identifiers") or []), *(ex_ent.get("people") or []), *(ex_ent.get("topics") or [])]
            if normalize_identifier(t)
        } | ex_places
        score = 0.0
        if places and ex_places.intersection({normalize_identifier(p) for p in places}):
            score += 3.0
        shared = cand_tokens.intersection(ex_all)
        score += len(shared) * 1.15
        if ex.get("primary_theme") == primary_theme and primary_theme != "core_identity":
            score += 0.75
        if score >= 2.8 and score > best_overlap:
            best_overlap = score
            matched_existing_key = ex["essence_key"]

    essence_key = matched_existing_key or candidate_key

    if places and user_intent == "trip_planning":
        who = f" with {' & '.join(p.title() for p in people[:2])}" if people else ""
        title = f"Trip to {places[0]}{who}"
    elif people and primary_theme == "family_relationships":
        title = f"{' & '.join(p.title() for p in people[:2])} · {user_intent.replace('_', ' ').title()}"
    elif topics:
        title = f"{' & '.join(t.title() for t in topics[:2])} ({user_intent.replace('_', ' ').title()})"
    else:
        title = q_compact[:64]

    raw_identifiers: list[str] = [
        *places[:2],
        *people[:3],
        *topics[:3],
        user_intent.replace("_", "-"),
        *dates[:2],
    ]
    identifiers: list[str] = []
    for ri in raw_identifiers:
        ft = format_display_tag(ri)
        if ft and ft not in identifiers:
            identifiers.append(ft)

    return {
        "essence_key": essence_key,
        "title": title[:88],
        "crux": crux,
        "user_intent": user_intent,
        "primary_theme": primary_theme,
        "secondary_themes": secondary_themes,
        "takeaway": takeaway,
        "status": "active",
        "identifiers": identifiers[:8],
        "entities": {
            "people": people[:5],
            "places": places[:4],
            "dates": dates[:4],
            "topics": topics[:5],
        },
        "analysis_source": "deterministic",
    }


def analyze_exchange_sync(
    db: MultiUserDB,
    user_id: str,
    user_text: str,
    reply_text: str,
    touched_themes: list[str] | None = None,
    *,
    intent_tier: str = "",
    msg_ids: list[int] | None = None,
    created_at_iso: str = "",
    allow_llm: bool = True,
) -> dict[str, Any] | None:
    """
    Distill one `(user, pandit)` chat exchange into:
      1. Persistent `chat_essences` row + `essence_identifiers` + FTS5 index
      2. Updated 7-bucket `thematic_memories` (when durable personal context was shared)
      3. `chat_messages.analyzed_at` + `essence_key` audit stamp
    """
    u_clean = (user_text or "").strip()
    r_clean = (reply_text or "").strip()
    if not u_clean or intent_tier in ("casual_chat", "followup_explain"):
        if msg_ids:
            db.mark_chat_pair_analyzed(user_id, msg_ids, "")
        return None

    base_essence = _extract_deterministic_essence(
        db,
        user_id,
        u_clean,
        r_clean,
        touched_themes=touched_themes,
        intent_tier=intent_tier,
        created_at_iso=created_at_iso,
    )
    if msg_ids:
        base_essence["source_msg_ids"] = [int(x) for x in msg_ids if x]
    if created_at_iso:
        base_essence["created_at"] = created_at_iso

    api_key = resolve_gemini_api_key() if allow_llm else ""
    if api_key:
        try:
            from google import genai
            from google.genai._gaos.utils.retries import BackoffStrategy, RetryConfig

            existing_themes = db.get_thematic_memories(user_id, themes=list(MEMORY_THEMES.keys()))
            compact_themes = {
                k: {"summary": v["summary_text"], "key_points": v["key_points"]}
                for k, v in existing_themes.items()
            }
            recent_essences = [
                {
                    "essence_key": e["essence_key"],
                    "title": e["title"],
                    "primary_theme": e["primary_theme"],
                    "identifiers": e["identifiers"][:5],
                }
                for e in db.list_chat_essences(user_id, limit=10)
            ]

            prompt = f"""You run Continuous Background Chat Essence & Identifier Analysis for ECLIPTIQ.
Valid themes: {list(MEMORY_THEMES.keys())}

Existing Recent Conversation Essences (reuse `essence_key` ONLY if this new turn continues the exact same topic/plan):
{json.dumps(recent_essences, ensure_ascii=False)}

Current 7 Long-Term Theme Buckets:
{json.dumps(compact_themes, ensure_ascii=False)}

Latest Chat Exchange:
User: {u_clean[:700]}
Assistant: {_strip_reply_markup(r_clean)[:850]}

Tasks:
1. Extract the conversation's true `essence`:
   - `essence_key`: reuse an existing `essence_key` if continuing that exact thread, else a crisp 2-4 word kebab-case slug (e.g. "shimla-family-trip", "h1-2027-career-hike", "chart-core-strengths").
   - `title`: crisp human title <= 55 chars.
   - `crux`: 1-2 sentences capturing what the user really asked/faced, their underlying concern or goal, and the core answer (<= 260 chars).
   - `user_intent`: snake_case intent (e.g. "trip_planning", "decision_weighing", "career_growth", "relationship_harmony", "health_vitality", "wealth_property", "daily_timing", "chart_understanding").
   - `primary_theme`: best matching theme from Valid themes.
   - `secondary_themes`: 0-2 additional relevant Valid themes.
   - `takeaway`: single most actionable guidance or date/window to recall next time (<= 180 chars).
   - `status`: "active" (ongoing plan/watch), "recurring" (habit/ongoing life area), or "resolved" (one-off answered question).
   - `identifiers`: 4 to 7 short lowercase search tags (without spaces, e.g. ["#shimla", "#wife", "#daughter", "#family-trip", "#2026-12"]) that make this thread effortless to find on future queries.
   - `entities`: {{"people":[...],"places":[...],"dates":[...],"topics":[...]}}
2. `updates`: If the user revealed ANY durable personal fact, plan, date, family detail, health sensitivity, career context, or habit preference, update ONLY the 1-2 touched theme buckets (merge cleanly with existing bucket summary <= 60 words & key_points <= 8 bullets). Otherwise `[]`.

Return ONLY valid JSON:
{{
  "essence": {{
    "essence_key": "...",
    "title": "...",
    "crux": "...",
    "user_intent": "...",
    "primary_theme": "...",
    "secondary_themes": [],
    "takeaway": "...",
    "status": "active",
    "identifiers": ["#tag1", "#tag2"],
    "entities": {{"people": [], "places": [], "dates": [], "topics": []}}
  }},
  "updates": [
    {{"theme": "...", "summary_text": "...", "key_points": ["..."]}}
  ]
}}"""
            client = genai.Client(api_key=api_key)
            client.interactions.sdk_configuration.retry_config = RetryConfig(
                "none", BackoffStrategy(1, 1, 1.0, 1), False
            )
            resp = client.interactions.create(
                model="gemini-3.1-flash-lite",
                input=prompt,
                store=False,
                generation_config={"thinking_level": "minimal", "max_output_tokens": 650},
                timeout=14.0,
            )
            raw = (getattr(resp, "output_text", None) or "").strip()
            m = re.search(r"\{.*\}", raw, re.DOTALL)
            if m:
                data = json.loads(m.group(0))
                ai_ess = data.get("essence")
                if isinstance(ai_ess, dict):
                    if ai_ess.get("essence_key"):
                        base_essence["essence_key"] = normalize_identifier(str(ai_ess["essence_key"])) or base_essence["essence_key"]
                    if ai_ess.get("title"):
                        base_essence["title"] = str(ai_ess["title"]).strip()[:88]
                    if ai_ess.get("crux"):
                        base_essence["crux"] = str(ai_ess["crux"]).strip()[:400]
                    if ai_ess.get("user_intent"):
                        base_essence["user_intent"] = str(ai_ess["user_intent"]).strip()
                    if ai_ess.get("primary_theme") in MEMORY_THEMES:
                        base_essence["primary_theme"] = ai_ess["primary_theme"]
                    if isinstance(ai_ess.get("secondary_themes"), list):
                        base_essence["secondary_themes"] = [
                            t for t in ai_ess["secondary_themes"] if t in MEMORY_THEMES
                        ][:2]
                    if ai_ess.get("takeaway"):
                        base_essence["takeaway"] = str(ai_ess["takeaway"]).strip()[:260]
                    if ai_ess.get("status") in ("active", "resolved", "recurring"):
                        base_essence["status"] = ai_ess["status"]

                    # Merge AI identifiers + deterministic entity identifiers so exact names/places never drop
                    merged_idents: list[str] = []
                    for tg in [*(ai_ess.get("identifiers") or []), *(base_essence.get("identifiers") or [])]:
                        ft = format_display_tag(str(tg))
                        if ft and ft not in merged_idents:
                            merged_idents.append(ft)
                    base_essence["identifiers"] = merged_idents[:9]

                    ai_ent = ai_ess.get("entities") if isinstance(ai_ess.get("entities"), dict) else {}
                    for ek in ("people", "places", "dates", "topics"):
                        comb: list[str] = []
                        seen_e: set[str] = set()
                        for v in [*(ai_ent.get(ek) or []), *(base_essence["entities"].get(ek) or [])]:
                            sv = str(v).strip()
                            if sv and sv.casefold() not in seen_e:
                                seen_e.add(sv.casefold())
                                comb.append(sv)
                        base_essence["entities"][ek] = comb[:6]
                    base_essence["analysis_source"] = "ai"

                for upd in data.get("updates") or []:
                    th = upd.get("theme")
                    if th in MEMORY_THEMES:
                        pts = [str(x).strip() for x in (upd.get("key_points") or []) if str(x).strip()]
                        db.upsert_thematic_memory(user_id, th, str(upd.get("summary_text") or ""), pts)
        except Exception as exc:
            logger.debug("AI background essence synthesis fell back to deterministic extractor: %s", exc)

    saved_essence = db.upsert_chat_essence(user_id, base_essence)
    if msg_ids:
        db.mark_chat_pair_analyzed(user_id, msg_ids, saved_essence["essence_key"])
    return saved_essence


# ============================================================================
# SERIALIZED CONTINUOUS BACKGROUND WORKER QUEUE & LIVE TELEMETRY
# ============================================================================

class _ContinuousEssenceWorker:
    def __init__(self) -> None:
        self._queue: queue.Queue[dict[str, Any]] = queue.Queue()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._in_flight_keys: set[str] = set()
        self._active_users: set[str] = set()
        self._pending_by_user: dict[str, int] = {}
        self._last_by_user: dict[str, dict[str, Any]] = {}

    def _ensure_started(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self._run_loop, name="ecliptiq-essence-analyzer", daemon=True)
            self._thread.start()

    def enqueue(self, job: dict[str, Any]) -> bool:
        uid = str(job["user_id"])
        dedup_key = str(job.get("dedup_key") or f"{uid}:{job.get('msg_ids')}:{time.monotonic_ns()}")
        with self._lock:
            if dedup_key in self._in_flight_keys:
                return False
            self._in_flight_keys.add(dedup_key)
            self._pending_by_user[uid] = self._pending_by_user.get(uid, 0) + 1
        job["dedup_key"] = dedup_key
        self._ensure_started()
        self._queue.put(job)
        return True

    def _run_loop(self) -> None:
        while True:
            job = self._queue.get()
            uid = str(job["user_id"])
            dedup_key = str(job.get("dedup_key") or "")
            delay_s = float(job.get("delay_s") or 0.0)
            if delay_s > 0:
                time.sleep(delay_s)
            with self._lock:
                self._active_users.add(uid)
            try:
                saved = analyze_exchange_sync(
                    job["db"],
                    uid,
                    job["user_text"],
                    job["reply_text"],
                    job.get("touched_themes"),
                    intent_tier=str(job.get("intent_tier") or ""),
                    msg_ids=job.get("msg_ids"),
                    created_at_iso=str(job.get("created_at") or ""),
                    allow_llm=bool(job.get("allow_llm", True)),
                )
                if saved:
                    with self._lock:
                        self._last_by_user[uid] = {
                            "essence_key": saved["essence_key"],
                            "title": saved["title"],
                            "primary_theme": saved["primary_theme"],
                            "identifiers": saved["identifiers"][:5],
                            "analyzed_at": saved["updated_at"],
                        }
            except Exception as exc:
                logger.debug("Background chat essence job error: %s", exc)
            finally:
                with self._lock:
                    self._active_users.discard(uid)
                    self._in_flight_keys.discard(dedup_key)
                    rem = max(0, self._pending_by_user.get(uid, 1) - 1)
                    if rem:
                        self._pending_by_user[uid] = rem
                    else:
                        self._pending_by_user.pop(uid, None)
                self._queue.task_done()

    def status_for_user(self, db: MultiUserDB, user_id: str) -> dict[str, Any]:
        with self._lock:
            pending = self._pending_by_user.get(user_id, 0)
            running = user_id in self._active_users or pending > 0
            last = self._last_by_user.get(user_id)
        essences = db.list_chat_essences(user_id, limit=1)
        if not last and essences:
            top = essences[0]
            last = {
                "essence_key": top["essence_key"],
                "title": top["title"],
                "primary_theme": top["primary_theme"],
                "identifiers": top["identifiers"][:5],
                "analyzed_at": top["updated_at"],
            }
        unanalyzed = db.count_unanalyzed_turns(user_id)
        total_essences = len(db.list_chat_essences(user_id, limit=200))
        return {
            "running": running,
            "pending_count": pending,
            "unanalyzed_turns": unanalyzed,
            "total_essences": total_essences,
            "last_analyzed_at": last["analyzed_at"] if last else None,
            "last_essence": last,
        }


_WORKER = _ContinuousEssenceWorker()


def schedule_async_thematic_update(
    db: MultiUserDB,
    user_id: str,
    user_text: str,
    reply_text: str,
    touched_themes: list[str],
    *,
    intent_tier: str = "",
    msg_ids: list[int] | None = None,
    delay_s: float = 0.8,
) -> None:
    """Enqueue non-blocking continuous essence + identifier + thematic memory distillation (`0 ms` user wait)."""
    dedup = f"{user_id}:{','.join(str(x) for x in (msg_ids or []))}" if msg_ids else ""
    _WORKER.enqueue(
        {
            "db": db,
            "user_id": user_id,
            "user_text": user_text,
            "reply_text": reply_text,
            "touched_themes": touched_themes,
            "intent_tier": intent_tier,
            "msg_ids": msg_ids or [],
            "delay_s": delay_s,
            "dedup_key": dedup,
            "allow_llm": True,
        }
    )


def enqueue_unanalyzed_backlog(
    db: MultiUserDB,
    user_id: str | None = None,
    *,
    sync: bool = False,
    allow_llm: bool = True,
    limit: int = 30,
) -> int:
    """
    Scan `chat_messages` for any unanalyzed substantive exchanges (e.g. pre-existing history
    or turns interrupted by a server restart) and distill them into `chat_essences` + `essence_identifiers`.
    """
    pairs = db.get_unanalyzed_chat_pairs(user_id=user_id, limit=limit)
    count = 0
    for pair in pairs:
        m_ids = [int(x) for x in (pair.get("user_msg_id"), pair.get("pandit_msg_id")) if x]
        if sync:
            res = analyze_exchange_sync(
                db,
                pair["user_id"],
                pair["user_text"],
                pair["reply_text"],
                pair.get("themes") or [],
                intent_tier=pair.get("intent_tier") or "",
                msg_ids=m_ids,
                created_at_iso=pair.get("created_at") or "",
                allow_llm=allow_llm,
            )
            if res:
                count += 1
        else:
            queued = _WORKER.enqueue(
                {
                    "db": db,
                    "user_id": pair["user_id"],
                    "user_text": pair["user_text"],
                    "reply_text": pair["reply_text"],
                    "touched_themes": pair.get("themes") or [],
                    "intent_tier": pair.get("intent_tier") or "",
                    "msg_ids": m_ids,
                    "created_at": pair.get("created_at") or "",
                    "delay_s": 0.15,
                    "dedup_key": f"{pair['user_id']}:{','.join(str(x) for x in m_ids)}",
                    "allow_llm": allow_llm,
                }
            )
            if queued:
                count += 1
    return count


def get_analyzer_status(db: MultiUserDB, user_id: str) -> dict[str, Any]:
    return _WORKER.status_for_user(db, user_id)

