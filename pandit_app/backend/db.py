"""
Multi-User SQLite / Postgres-Ready Persistence Layer for Vedic Pandit Android App.

Tables:
  1. `users`: Registered accounts (verified via Email OTP)
  2. `email_otps`: Short-lived hashed 6-digit OTP challenges
  3. `birth_profiles`: Raw + Second-by-Second Rectified Birth Chart, Cusp Shadow, & Current City
  4. `life_events`: Major dated life events supplied during calibration
  5. `chat_messages`: Bounded 30-day rolling chat history (older raw turns auto-pruned!)
  6. `thematic_memories`: Permanent, lightweight Theme-Bucketed Summaries & Key Points
     (`core_identity`, `career_work`, `health_vitality`, `family_relationships`,
      `travel_relocation`, `wealth_property`, `spiritual_habits`)
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import uuid
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from dotenv import dotenv_values, load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent
ASTRO_ROOT = BACKEND_DIR.parent.parent
POCKET_ENV = ASTRO_ROOT / "pocket_pandit" / ".env"
APP_ENV = BACKEND_DIR / ".env"

if APP_ENV.exists():
    load_dotenv(APP_ENV, override=False)
if POCKET_ENV.exists():
    load_dotenv(POCKET_ENV, override=False)


def resolve_gemini_api_key() -> str:
    """Resolve valid GEMINI_API_KEY, ignoring template placeholders and falling back to pocket_pandit/.env."""
    candidates = [
        os.getenv("GEMINI_API_KEY"),
        os.getenv("GOOGLE_API_KEY"),
    ]
    if APP_ENV.exists():
        vals = dotenv_values(APP_ENV)
        candidates.extend([vals.get("GEMINI_API_KEY"), vals.get("GOOGLE_API_KEY")])
    if POCKET_ENV.exists():
        pvals = dotenv_values(POCKET_ENV)
        candidates.extend([pvals.get("GEMINI_API_KEY"), pvals.get("GOOGLE_API_KEY")])
    for c in candidates:
        k = (c or "").strip()
        if k and k != "PASTE_YOUR_AI_STUDIO_API_KEY_HERE":
            os.environ["GEMINI_API_KEY"] = k
            return k
    return ""

DATA_DIR = Path((os.getenv("ECLIPTIQ_DATA_DIR") or "").strip() or str(BACKEND_DIR / "data")).resolve()
BASELINES_DIR = Path((os.getenv("ECLIPTIQ_BASELINES_DIR") or "").strip() or str(DATA_DIR / "baselines")).resolve()
DB_PATH = Path((os.getenv("ECLIPTIQ_DB_PATH") or "").strip() or str(DATA_DIR / "pandit_multiuser.db")).resolve()
BACKUPS_DIR = DATA_DIR / "backups"
DATA_DIR.mkdir(parents=True, exist_ok=True)
BASELINES_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH.parent.mkdir(parents=True, exist_ok=True)

MEMORY_THEMES: dict[str, str] = {
    "core_identity": "Daily lifestyle rhythm, personality, communication preferences & recurring priorities",
    "career_work": "Role, projects, office/team dynamics, promotions, job switches & business ideas",
    "health_vitality": "Energy, digestion/gut, BP, joints/knees, sleep patterns & physical sensitivities",
    "family_relationships": "Spouse/partner, children, parents' health & home harmony",
    "travel_relocation": "Upcoming short/long trips, travel dates, relocations & vehicle plans",
    "wealth_property": "Savings, investments, real estate/home plans & major purchases",
    "spiritual_habits": "Sadhana, mantras, workouts, discipline & remedial practices",
}


_SEARCH_STOPWORDS = frozenset({
    "a", "an", "and", "any", "are", "as", "at", "be", "been", "being", "but", "by", "can",
    "could", "did", "do", "does", "doing", "for", "from", "get", "give", "go", "going",
    "had", "has", "have", "having", "he", "her", "here", "him", "his", "how", "i", "if",
    "in", "into", "is", "it", "its", "just", "know", "like", "look", "looking", "looks",
    "make", "may", "me", "might", "more", "most", "much", "my", "need", "now", "of", "on",
    "only", "or", "other", "our", "out", "over", "please", "right", "same", "see", "she",
    "should", "show", "so", "some", "still", "such", "take", "tell", "than", "that", "the",
    "their", "them", "then", "there", "these", "they", "this", "those", "through", "time",
    "to", "today", "tomorrow", "tonight", "too", "under", "up", "us", "very", "want", "was",
    "way", "we", "well", "were", "what", "when", "where", "which", "while", "who", "why",
    "will", "with", "would", "you", "your",
})

_QUERY_SYNONYM_MAP: dict[str, tuple[str, ...]] = {
    "wife": ("spouse", "partner", "marriage"),
    "wifey": ("wife", "spouse", "partner"),
    "husband": ("spouse", "partner", "marriage"),
    "hubby": ("husband", "spouse", "partner"),
    "spouse": ("wife", "husband", "partner"),
    "daughter": ("child", "kid", "family"),
    "son": ("child", "kid", "family"),
    "kid": ("child", "daughter", "son"),
    "child": ("daughter", "son", "kid"),
    "mom": ("mother", "parents"),
    "mummy": ("mother", "parents"),
    "maa": ("mother", "parents"),
    "mother": ("mom", "parents"),
    "dad": ("father", "parents"),
    "papa": ("father", "parents"),
    "pitaji": ("father", "parents"),
    "father": ("dad", "parents"),
    "parents": ("father", "mother", "dad", "mom"),
    "gf": ("girlfriend", "partner", "lover"),
    "bf": ("boyfriend", "partner", "lover"),
    "lover": ("partner", "crush"),
    "hike": ("salary", "promotion", "career"),
    "job": ("career", "work", "role"),
    "promotion": ("career", "hike", "role"),
    "trip": ("travel", "vacation", "drive"),
    "vacation": ("trip", "travel", "holiday"),
    "acidity": ("gerd", "gut", "stomach"),
    "gerd": ("acidity", "gut", "reflux"),
}


def normalize_identifier(raw: str) -> str:
    """Normalize any tag, slug, entity, or phrase into a compact DB lookup handle."""
    s = (raw or "").strip().lstrip("#").lower()
    s = re.sub(r"[\s_./]+", "-", s)
    s = re.sub(r"[^a-z0-9-]+", "", s)
    s = re.sub(r"-{2,}", "-", s).strip("-")
    return s[:48]


def format_display_tag(raw: str) -> str:
    ident = normalize_identifier(raw)
    return f"#{ident}" if ident else ""


def extract_query_identifiers(query_text: str) -> tuple[list[str], list[str]]:
    """
    Extract (exact_or_expanded_handles, fts_stem_tokens) from any natural-language user query
    or `#tag` search in <0.2ms for fast DB lookup.
    """
    raw = (query_text or "").strip().lower()
    if not raw:
        return [], []

    explicit_tags = [normalize_identifier(m) for m in re.findall(r"#([a-z0-9_-]{2,48})", raw)]
    iso_dates = re.findall(r"\b(20\d{2}-\d{2}(?:-\d{2})?)\b", raw)
    years = re.findall(r"\b(20\d{2})\b", raw)

    words = [
        w for w in re.findall(r"[a-z0-9]{2,32}", raw)
        if w not in _SEARCH_STOPWORDS and not (len(w) == 2 and not w.isdigit() and w not in ("bp", "ai", "gf", "bf"))
    ]

    handles: list[str] = []
    seen_h: set[str] = set()

    def _add_h(val: str) -> None:
        nv = normalize_identifier(val)
        if nv and len(nv) >= 2 and nv not in seen_h:
            seen_h.add(nv)
            handles.append(nv)

    for t in explicit_tags:
        _add_h(t)
    for d in iso_dates:
        _add_h(d)
        if len(d) == 10:
            _add_h(d[:7])
    for y in years:
        _add_h(y)
    for idx, w in enumerate(words[:14]):
        _add_h(w)
        for syn in _QUERY_SYNONYM_MAP.get(w, ()):
            _add_h(syn)
        if idx + 1 < len(words[:14]):
            _add_h(f"{w}-{words[idx + 1]}")

    fts_tokens: list[str] = []
    seen_f: set[str] = set()
    for tok in [*explicit_tags, *words[:12]]:
        clean = re.sub(r"[^a-z0-9]", "", tok)
        if len(clean) >= 2 and clean not in seen_f:
            seen_f.add(clean)
            fts_tokens.append(clean)

    return handles[:28], fts_tokens[:12]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def get_retention_days() -> int:
    try:
        return max(1, int(os.getenv("CHAT_HISTORY_RETENTION_DAYS") or "30"))
    except ValueError:
        return 30


class MultiUserDB:
    def __init__(self, db_path: Path = DB_PATH) -> None:
        self.db_path = db_path
        self._lock = threading.Lock()
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(str(self.db_path), timeout=15.0)) as conn, conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            yield conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    email TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL,
                    last_login_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS email_otps (
                    email TEXT PRIMARY KEY,
                    otp_hash TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS birth_profiles (
                    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                    full_name TEXT NOT NULL,
                    gender TEXT NOT NULL,
                    raw_dob_iso TEXT NOT NULL,
                    rectified_dob_iso TEXT NOT NULL,
                    shadow_dob_iso TEXT,
                    uncertainty_minutes INTEGER NOT NULL DEFAULT 10,
                    birth_place TEXT NOT NULL,
                    birth_lat REAL NOT NULL,
                    birth_lon REAL NOT NULL,
                    birth_tz_name TEXT NOT NULL,
                    birth_tz_offset REAL NOT NULL,
                    current_city TEXT NOT NULL,
                    current_lat REAL NOT NULL,
                    current_lon REAL NOT NULL,
                    current_tz_name TEXT NOT NULL,
                    current_tz_offset REAL NOT NULL,
                    rectification_confidence REAL NOT NULL DEFAULT 0.0,
                    rectification_json TEXT NOT NULL DEFAULT '{}',
                    natal_charter_text TEXT NOT NULL DEFAULT '',
                    natal_summary_json TEXT NOT NULL DEFAULT '{}',
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS life_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    category TEXT NOT NULL,
                    event_date TEXT NOT NULL,
                    title TEXT NOT NULL,
                    notes TEXT NOT NULL DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS chat_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    intent_tier TEXT NOT NULL DEFAULT '',
                    themes_json TEXT NOT NULL DEFAULT '[]',
                    meta_json TEXT NOT NULL DEFAULT '{}',
                    turn_id TEXT NOT NULL DEFAULT '',
                    essence_key TEXT NOT NULL DEFAULT '',
                    analyzed_at TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_chat_user_time ON chat_messages(user_id, created_at);

                CREATE TABLE IF NOT EXISTS thematic_memories (
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    theme TEXT NOT NULL,
                    summary_text TEXT NOT NULL DEFAULT '',
                    key_points_json TEXT NOT NULL DEFAULT '[]',
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (user_id, theme)
                );

                CREATE TABLE IF NOT EXISTS chat_essences (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    essence_key TEXT NOT NULL,
                    title TEXT NOT NULL,
                    crux TEXT NOT NULL,
                    user_intent TEXT NOT NULL DEFAULT 'general_guidance',
                    primary_theme TEXT NOT NULL DEFAULT 'core_identity',
                    secondary_themes_json TEXT NOT NULL DEFAULT '[]',
                    takeaway TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'active',
                    identifiers_json TEXT NOT NULL DEFAULT '[]',
                    entities_json TEXT NOT NULL DEFAULT '{}',
                    turn_count INTEGER NOT NULL DEFAULT 1,
                    source_msg_ids_json TEXT NOT NULL DEFAULT '[]',
                    last_msg_id INTEGER,
                    pinned INTEGER NOT NULL DEFAULT 0,
                    analysis_source TEXT NOT NULL DEFAULT 'deterministic',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(user_id, essence_key)
                );
                CREATE INDEX IF NOT EXISTS idx_essences_user_updated
                    ON chat_essences(user_id, pinned DESC, updated_at DESC);
                CREATE INDEX IF NOT EXISTS idx_essences_user_theme
                    ON chat_essences(user_id, primary_theme, updated_at DESC);

                CREATE TABLE IF NOT EXISTS essence_identifiers (
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    identifier TEXT NOT NULL,
                    kind TEXT NOT NULL DEFAULT 'keyword',
                    essence_id TEXT NOT NULL REFERENCES chat_essences(id) ON DELETE CASCADE,
                    weight REAL NOT NULL DEFAULT 1.0,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (user_id, identifier, essence_id)
                );
                CREATE INDEX IF NOT EXISTS idx_essence_ident_lookup
                    ON essence_identifiers(user_id, identifier);
                CREATE INDEX IF NOT EXISTS idx_essence_ident_kind
                    ON essence_identifiers(user_id, kind, identifier);

                CREATE TABLE IF NOT EXISTS readings (
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    kind TEXT NOT NULL,
                    period TEXT NOT NULL,
                    facts_key TEXT NOT NULL,
                    text_json TEXT NOT NULL,
                    model TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (user_id, kind, period)
                );

                CREATE TABLE IF NOT EXISTS ai_reports (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    source TEXT NOT NULL,
                    content TEXT NOT NULL,
                    reason TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS inner_circle_profiles (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    name TEXT NOT NULL,
                    relationship TEXT NOT NULL,
                    gender TEXT NOT NULL DEFAULT 'O',
                    dob_iso TEXT NOT NULL,
                    time_known INTEGER NOT NULL DEFAULT 1,
                    birth_place TEXT NOT NULL,
                    birth_lat REAL NOT NULL,
                    birth_lon REAL NOT NULL,
                    birth_tz_name TEXT NOT NULL,
                    birth_tz_offset REAL NOT NULL,
                    lagna_sign TEXT NOT NULL DEFAULT '',
                    moon_sign TEXT NOT NULL DEFAULT '',
                    moon_nakshatra TEXT NOT NULL DEFAULT '',
                    spark_score REAL,
                    natal_summary_json TEXT NOT NULL DEFAULT '{}',
                    notes TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_circle_user ON inner_circle_profiles(user_id);
                """
            )
            # Safe forward migrations for existing databases
            msg_cols = {r["name"] for r in conn.execute("PRAGMA table_info(chat_messages)").fetchall()}
            if "turn_id" not in msg_cols:
                conn.execute("ALTER TABLE chat_messages ADD COLUMN turn_id TEXT NOT NULL DEFAULT ''")
            if "essence_key" not in msg_cols:
                conn.execute("ALTER TABLE chat_messages ADD COLUMN essence_key TEXT NOT NULL DEFAULT ''")
            if "analyzed_at" not in msg_cols:
                conn.execute("ALTER TABLE chat_messages ADD COLUMN analyzed_at TEXT")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_chat_unanalyzed ON chat_messages(user_id, role, analyzed_at)")

            self._fts_enabled = False
            try:
                conn.execute(
                    """
                    CREATE VIRTUAL TABLE IF NOT EXISTS chat_essences_fts USING fts5(
                        essence_id UNINDEXED,
                        user_id UNINDEXED,
                        essence_key,
                        title,
                        crux,
                        takeaway,
                        identifiers_text,
                        user_intent,
                        primary_theme,
                        tokenize='porter unicode61'
                    )
                    """
                )
                self._fts_enabled = True
            except sqlite3.OperationalError:
                self._fts_enabled = False

    # ---- Auth & Users ----
    def upsert_otp(self, email: str, otp_hash: str, expires_at_iso: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO email_otps (email, otp_hash, expires_at, attempts)
                VALUES (?, ?, ?, 0)
                ON CONFLICT(email) DO UPDATE SET otp_hash=excluded.otp_hash, expires_at=excluded.expires_at, attempts=0
                """,
                (email.lower().strip(), otp_hash, expires_at_iso),
            )

    def get_otp_row(self, email: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM email_otps WHERE email = ?", (email.lower().strip(),)).fetchone()
            return dict(row) if row else None

    def increment_otp_attempts(self, email: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("UPDATE email_otps SET attempts = attempts + 1 WHERE email = ?", (email.lower().strip(),))

    def delete_otp(self, email: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM email_otps WHERE email = ?", (email.lower().strip(),))

    def get_or_create_user_by_email(self, email: str) -> dict[str, Any]:
        clean = email.lower().strip()
        now_s = utc_now().isoformat()
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE email = ?", (clean,)).fetchone()
            if row:
                conn.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (now_s, row["id"]))
                return dict(row)
            uid = str(uuid.uuid4())
            conn.execute(
                "INSERT INTO users (id, email, created_at, last_login_at) VALUES (?, ?, ?, ?)",
                (uid, clean, now_s, now_s),
            )
            return {"id": uid, "email": clean, "created_at": now_s, "last_login_at": now_s}

    def get_user(self, user_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            return dict(row) if row else None

    def ping(self) -> bool:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT 1 AS ok").fetchone()
            return bool(row and row["ok"] == 1)

    def create_online_backup(self, dest_path: Path | None = None, keep_latest: int = 5) -> Path | None:
        """Create a consistent online SQLite backup (safe with WAL active) and prune older snapshots."""
        if not self.db_path.exists():
            return None
        target_dir = dest_path.parent if dest_path else BACKUPS_DIR
        target_dir.mkdir(parents=True, exist_ok=True)
        out_path = dest_path or (target_dir / f"ecliptiq_{utc_now().strftime('%Y%m%d_%H%M%S')}.db")
        with self._lock, closing(sqlite3.connect(str(self.db_path), timeout=15.0)) as src, closing(
            sqlite3.connect(str(out_path), timeout=15.0)
        ) as dst:
            src.backup(dst)
        if dest_path is None and keep_latest > 0:
            snaps = sorted(target_dir.glob("ecliptiq_*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
            for old in snaps[keep_latest:]:
                try:
                    old.unlink()
                except OSError:
                    pass
        return out_path

    def export_user_data(self, user_id: str) -> dict[str, Any]:
        """Return a portable, GDPR / Play-Store-ready JSON export of all data stored for `user_id`."""
        user = self.get_user(user_id)
        if not user:
            raise LookupError("Account not found.")
        prof_row = self.get_birth_profile(user_id)
        profile_export: dict[str, Any] | None = None
        if prof_row:
            profile_export = {
                k: v for k, v in prof_row.items()
                if k not in ("rectification_json", "natal_summary_json")
            }
            profile_export["rectification"] = json.loads(prof_row.get("rectification_json") or "{}")
            profile_export["natal_summary"] = json.loads(prof_row.get("natal_summary_json") or "{}")
        return {
            "app": "ECLIPTIQ",
            "exported_at": utc_now().isoformat(),
            "user": user,
            "birth_profile": profile_export,
            "life_events": self.get_life_events(user_id),
            "orbit_people": self.list_inner_circle(user_id),
            "chat_essences": self.list_chat_essences(user_id, limit=500),
            "thematic_memories": self.get_thematic_memories(user_id),
            "recent_chat_messages": self.get_recent_chat_messages(user_id, limit=500),
            "readings": [{**r, "text_json": json.loads(r["text_json"])} for r in self._rows(
                "SELECT kind, period, text_json, model, created_at FROM readings WHERE user_id=?", user_id)],
            "ai_reports": self._rows("SELECT source, content, reason, created_at FROM ai_reports WHERE user_id=?", user_id),
        }

    # ---- Written readings: one per person, kind and period, valid while the calculated facts are unchanged ----
    def get_reading(self, user_id: str, kind: str, period: str, facts_key: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT text_json, model, created_at FROM readings WHERE user_id=? AND kind=? AND period=? AND facts_key=?",
                (user_id, kind, period, facts_key),
            ).fetchone()
            return {"text": json.loads(row["text_json"]), "model": row["model"], "created_at": row["created_at"]} if row else None

    def save_reading(self, user_id: str, kind: str, period: str, facts_key: str, text: dict[str, str], model: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO readings (user_id, kind, period, facts_key, text_json, model, created_at) VALUES (?,?,?,?,?,?,?)",
                (user_id, kind, period, facts_key, json.dumps(text, ensure_ascii=False), model, utc_now().isoformat()),
            )

    def report_ai_text(self, user_id: str, source: str, content: str, reason: str, period: str = "") -> None:
        """Keep the report for review. A reported reading is removed, so it is not shown again."""
        with self._lock, self._connect() as conn:
            conn.execute("INSERT INTO ai_reports (user_id, source, content, reason, created_at) VALUES (?,?,?,?,?)",
                         (user_id, source, content[:4000], reason[:300], utc_now().isoformat()))
            conn.execute("DELETE FROM readings WHERE user_id=? AND kind=? AND period=?", (user_id, source, period))

    def _rows(self, sql: str, user_id: str) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            return [dict(r) for r in conn.execute(sql, (user_id,)).fetchall()]

    def delete_user_account(self, user_id: str) -> bool:
        """Permanently erase `user_id` and cascade-delete profile, Orbit, messages, essences & identifiers."""
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            u_row = conn.execute("SELECT email FROM users WHERE id = ?", (user_id,)).fetchone()
            if not u_row:
                return False
            if getattr(self, "_fts_enabled", False):
                try:
                    conn.execute("DELETE FROM chat_essences_fts WHERE user_id = ?", (user_id,))
                except sqlite3.OperationalError:
                    pass
            conn.execute("DELETE FROM email_otps WHERE email = ?", (u_row["email"],))
            cur = conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
            return int(cur.rowcount or 0) > 0

    # ---- Birth Profiles & Life Events ----
    def save_birth_profile_and_events(
        self,
        user_id: str,
        profile_data: dict[str, Any],
        events: list[dict[str, str]],
    ) -> None:
        now_s = utc_now().isoformat()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO birth_profiles (
                    user_id, full_name, gender, raw_dob_iso, rectified_dob_iso, shadow_dob_iso,
                    uncertainty_minutes, birth_place, birth_lat, birth_lon, birth_tz_name, birth_tz_offset,
                    current_city, current_lat, current_lon, current_tz_name, current_tz_offset,
                    rectification_confidence, rectification_json, natal_charter_text, natal_summary_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    full_name=excluded.full_name,
                    gender=excluded.gender,
                    raw_dob_iso=excluded.raw_dob_iso,
                    rectified_dob_iso=excluded.rectified_dob_iso,
                    shadow_dob_iso=excluded.shadow_dob_iso,
                    uncertainty_minutes=excluded.uncertainty_minutes,
                    birth_place=excluded.birth_place,
                    birth_lat=excluded.birth_lat,
                    birth_lon=excluded.birth_lon,
                    birth_tz_name=excluded.birth_tz_name,
                    birth_tz_offset=excluded.birth_tz_offset,
                    current_city=excluded.current_city,
                    current_lat=excluded.current_lat,
                    current_lon=excluded.current_lon,
                    current_tz_name=excluded.current_tz_name,
                    current_tz_offset=excluded.current_tz_offset,
                    rectification_confidence=excluded.rectification_confidence,
                    rectification_json=excluded.rectification_json,
                    natal_charter_text=excluded.natal_charter_text,
                    natal_summary_json=excluded.natal_summary_json,
                    updated_at=excluded.updated_at
                """,
                (
                    user_id,
                    profile_data["full_name"],
                    profile_data["gender"],
                    profile_data["raw_dob_iso"],
                    profile_data["rectified_dob_iso"],
                    profile_data.get("shadow_dob_iso"),
                    int(profile_data.get("uncertainty_minutes", 10)),
                    profile_data["birth_place"],
                    float(profile_data["birth_lat"]),
                    float(profile_data["birth_lon"]),
                    profile_data["birth_tz_name"],
                    float(profile_data["birth_tz_offset"]),
                    profile_data["current_city"],
                    float(profile_data["current_lat"]),
                    float(profile_data["current_lon"]),
                    profile_data["current_tz_name"],
                    float(profile_data["current_tz_offset"]),
                    float(profile_data.get("rectification_confidence", 0.0)),
                    json.dumps(profile_data.get("rectification_report") or {}, ensure_ascii=False),
                    profile_data.get("natal_charter_text") or "",
                    json.dumps(profile_data.get("natal_summary") or {}, ensure_ascii=False),
                    now_s,
                ),
            )
            conn.execute("DELETE FROM life_events WHERE user_id = ?", (user_id,))
            for ev in events:
                if ev.get("event_date") and ev.get("category"):
                    conn.execute(
                        "INSERT INTO life_events (user_id, category, event_date, title, notes) VALUES (?, ?, ?, ?, ?)",
                        (
                            user_id,
                            ev["category"],
                            ev["event_date"],
                            ev.get("title") or ev["category"],
                            ev.get("notes") or "",
                        ),
                    )

    def get_birth_profile(self, user_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM birth_profiles WHERE user_id = ?", (user_id,)).fetchone()
            return dict(row) if row else None

    def get_life_events(self, user_id: str) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT category, event_date, title, notes FROM life_events WHERE user_id = ? ORDER BY event_date ASC",
                (user_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    # ---- Bounded Chat History (30-Day Rolling Window) ----
    def append_chat_message(
        self,
        user_id: str,
        role: str,
        content: str,
        intent_tier: str = "",
        themes: list[str] | None = None,
        meta: dict[str, Any] | None = None,
        turn_id: str = "",
    ) -> int:
        now_s = utc_now().isoformat()
        cutoff_s = (utc_now() - timedelta(days=get_retention_days())).isoformat()
        analyzed_at = now_s if intent_tier in ("casual_chat", "followup_explain") else None
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO chat_messages (
                    user_id, role, content, intent_tier, themes_json, meta_json,
                    turn_id, essence_key, analyzed_at, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, '', ?, ?)
                """,
                (
                    user_id,
                    role,
                    content,
                    intent_tier,
                    json.dumps(themes or [], ensure_ascii=False),
                    json.dumps(meta or {}, ensure_ascii=False),
                    turn_id or "",
                    analyzed_at,
                    now_s,
                ),
            )
            msg_id = int(cur.lastrowid or 0)
            # Automatically prune raw chat history older than retention period!
            conn.execute(
                "DELETE FROM chat_messages WHERE user_id = ? AND created_at < ?",
                (user_id, cutoff_s),
            )
            return msg_id

    def get_recent_chat_messages(self, user_id: str, limit: int = 50) -> list[dict[str, Any]]:
        cutoff_s = (utc_now() - timedelta(days=get_retention_days())).isoformat()
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, role, content, intent_tier, themes_json, meta_json,
                       turn_id, essence_key, analyzed_at, created_at
                FROM chat_messages
                WHERE user_id = ? AND created_at >= ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (user_id, cutoff_s, limit),
            ).fetchall()
            out = []
            for r in reversed(rows):
                d = dict(r)
                d["themes"] = json.loads(d.pop("themes_json") or "[]")
                d["meta"] = json.loads(d.pop("meta_json") or "{}")
                out.append(d)
            return out

    def search_chat_messages(self, user_id: str, query: str, limit: int = 20) -> list[dict[str, Any]]:
        q = (query or "").strip().lstrip("#").lower()
        if not q:
            return []
        cutoff_s = (utc_now() - timedelta(days=get_retention_days())).isoformat()
        tokens = [t for t in re.split(r"[\s,#]+", q) if len(t) >= 2][:5]
        if not tokens:
            return []
        clauses = " AND ".join("lower(content) LIKE ?" for _ in tokens)
        params: list[Any] = [user_id, cutoff_s, *[f"%{t}%" for t in tokens], limit]
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT id, role, content, intent_tier, themes_json, meta_json,
                       turn_id, essence_key, created_at
                FROM chat_messages
                WHERE user_id = ? AND created_at >= ? AND ({clauses})
                ORDER BY id DESC
                LIMIT ?
                """,
                params,
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["themes"] = json.loads(d.pop("themes_json") or "[]")
                d["meta"] = json.loads(d.pop("meta_json") or "{}")
                out.append(d)
            return out

    def mark_chat_pair_analyzed(
        self,
        user_id: str,
        msg_ids: list[int],
        essence_key: str = "",
    ) -> None:
        valid_ids = [int(x) for x in msg_ids if x]
        if not valid_ids:
            return
        now_s = utc_now().isoformat()
        placeholders = ",".join("?" for _ in valid_ids)
        with self._lock, self._connect() as conn:
            conn.execute(
                f"""
                UPDATE chat_messages
                SET analyzed_at = ?, essence_key = CASE WHEN ? != '' THEN ? ELSE essence_key END
                WHERE user_id = ? AND id IN ({placeholders})
                """,
                [now_s, essence_key, essence_key, user_id, *valid_ids],
            )

    def count_unanalyzed_turns(self, user_id: str) -> int:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*) AS cnt FROM chat_messages
                WHERE user_id = ? AND role = 'pandit'
                  AND analyzed_at IS NULL
                  AND intent_tier NOT IN ('casual_chat', 'followup_explain')
                """,
                (user_id,),
            ).fetchone()
            return int(row["cnt"] if row else 0)

    def get_unanalyzed_chat_pairs(
        self,
        user_id: str | None = None,
        limit: int = 30,
    ) -> list[dict[str, Any]]:
        """Return chronological `(user, pandit)` exchanges not yet distilled into `chat_essences`."""
        with self._lock, self._connect() as conn:
            where_u = "AND p.user_id = ?" if user_id else ""
            args: list[Any] = [user_id, limit] if user_id else [limit]
            rows = conn.execute(
                f"""
                SELECT
                    p.id AS pandit_msg_id,
                    p.user_id AS user_id,
                    p.content AS reply_text,
                    p.intent_tier AS intent_tier,
                    p.themes_json AS themes_json,
                    p.turn_id AS turn_id,
                    p.created_at AS created_at,
                    (
                        SELECT u.id FROM chat_messages u
                        WHERE u.user_id = p.user_id AND u.role = 'user' AND u.id < p.id
                        ORDER BY u.id DESC LIMIT 1
                    ) AS user_msg_id,
                    (
                        SELECT u.content FROM chat_messages u
                        WHERE u.user_id = p.user_id AND u.role = 'user' AND u.id < p.id
                        ORDER BY u.id DESC LIMIT 1
                    ) AS user_text
                FROM chat_messages p
                WHERE p.role = 'pandit'
                  AND p.analyzed_at IS NULL
                  {where_u}
                ORDER BY p.id ASC
                LIMIT ?
                """,
                args,
            ).fetchall()
            pairs: list[dict[str, Any]] = []
            for r in rows:
                tier = (r["intent_tier"] or "").strip()
                u_txt = (r["user_text"] or "").strip()
                if tier in ("casual_chat", "followup_explain") or not u_txt:
                    ids_to_skip = [x for x in (r["user_msg_id"], r["pandit_msg_id"]) if x]
                    if ids_to_skip:
                        ph = ",".join("?" for _ in ids_to_skip)
                        conn.execute(
                            f"UPDATE chat_messages SET analyzed_at = ? WHERE id IN ({ph})",
                            [utc_now().isoformat(), *ids_to_skip],
                        )
                    continue
                pairs.append(
                    {
                        "user_id": r["user_id"],
                        "user_msg_id": r["user_msg_id"],
                        "pandit_msg_id": r["pandit_msg_id"],
                        "user_text": u_txt,
                        "reply_text": r["reply_text"] or "",
                        "intent_tier": tier,
                        "themes": json.loads(r["themes_json"] or "[]"),
                        "created_at": r["created_at"],
                    }
                )
            return pairs

    # ---- Thematized Long-Term Memory ----
    def get_thematic_memories(self, user_id: str, themes: list[str] | None = None) -> dict[str, dict[str, Any]]:
        with self._lock, self._connect() as conn:
            if themes:
                placeholders = ",".join("?" for _ in themes)
                rows = conn.execute(
                    f"SELECT * FROM thematic_memories WHERE user_id = ? AND theme IN ({placeholders})",
                    [user_id, *themes],
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM thematic_memories WHERE user_id = ?",
                    (user_id,),
                ).fetchall()
            result: dict[str, dict[str, Any]] = {}
            for r in rows:
                result[r["theme"]] = {
                    "theme": r["theme"],
                    "description": MEMORY_THEMES.get(r["theme"], ""),
                    "summary_text": r["summary_text"],
                    "key_points": json.loads(r["key_points_json"] or "[]"),
                    "updated_at": r["updated_at"],
                }
            return result

    def upsert_thematic_memory(
        self,
        user_id: str,
        theme: str,
        summary_text: str,
        key_points: list[str],
    ) -> None:
        if theme not in MEMORY_THEMES:
            return
        now_s = utc_now().isoformat()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO thematic_memories (user_id, theme, summary_text, key_points_json, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(user_id, theme) DO UPDATE SET
                    summary_text=excluded.summary_text,
                    key_points_json=excluded.key_points_json,
                    updated_at=excluded.updated_at
                """,
                (
                    user_id,
                    theme,
                    summary_text.strip()[:900],
                    json.dumps(key_points[-10:], ensure_ascii=False),
                    now_s,
                ),
            )

    def clear_user_memory_theme(self, user_id: str, theme: str | None = None) -> None:
        with self._lock, self._connect() as conn:
            if theme:
                conn.execute("DELETE FROM thematic_memories WHERE user_id = ? AND theme = ?", (user_id, theme))
            else:
                conn.execute("DELETE FROM thematic_memories WHERE user_id = ?", (user_id,))

    # ---- Continuous Chat Essence Ledger & Fast Identifier Index ----
    @staticmethod
    def _row_to_essence(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
        d = dict(row)
        d["secondary_themes"] = json.loads(d.pop("secondary_themes_json", "[]") or "[]")
        d["identifiers"] = json.loads(d.pop("identifiers_json", "[]") or "[]")
        d["entities"] = json.loads(d.pop("entities_json", "{}") or "{}")
        d["source_msg_ids"] = json.loads(d.pop("source_msg_ids_json", "[]") or "[]")
        d["pinned"] = bool(d.get("pinned", 0))
        return d

    def _sync_essence_index_conn(
        self,
        conn: sqlite3.Connection,
        user_id: str,
        essence: dict[str, Any],
    ) -> None:
        eid = essence["id"]
        now_s = essence["updated_at"]
        conn.execute("DELETE FROM essence_identifiers WHERE essence_id = ?", (eid,))

        best: dict[str, tuple[str, float]] = {}

        def _put(raw_val: str, kind: str, weight: float) -> None:
            ident = normalize_identifier(raw_val)
            if not ident or len(ident) < 2 or ident in _SEARCH_STOPWORDS:
                return
            prev = best.get(ident)
            if prev is None or weight > prev[1]:
                best[ident] = (kind, weight)

        ekey = normalize_identifier(essence.get("essence_key") or "")
        if ekey:
            _put(ekey, "slug", 3.2)
            for part in ekey.split("-"):
                if len(part) >= 3 and part not in _SEARCH_STOPWORDS:
                    _put(part, "slug_part", 1.9)

        for tag in essence.get("identifiers") or []:
            _put(str(tag), "tag", 2.4)
            for part in normalize_identifier(str(tag)).split("-"):
                if len(part) >= 3 and part not in _SEARCH_STOPWORDS:
                    _put(part, "tag_part", 1.6)

        entities = essence.get("entities") or {}
        for p in entities.get("people") or []:
            _put(str(p), "person", 2.7)
            first = str(p).strip().split()[0] if str(p).strip() else ""
            if len(first) >= 3:
                _put(first, "person", 2.5)
        for pl in entities.get("places") or []:
            _put(str(pl), "place", 2.9)
            city_head = str(pl).split(",")[0].strip()
            if city_head:
                _put(city_head, "place", 2.9)
        for dt_s in entities.get("dates") or []:
            ds = str(dt_s).strip()
            _put(ds, "date", 2.4)
            if re.match(r"^20\d{2}-\d{2}-\d{2}$", ds):
                _put(ds[:7], "date", 2.2)
        for tp in entities.get("topics") or []:
            _put(str(tp), "topic", 2.1)

        if essence.get("user_intent"):
            _put(str(essence["user_intent"]), "intent", 1.5)
        if essence.get("primary_theme"):
            _put(str(essence["primary_theme"]), "theme", 1.1)

        text_blob = f"{essence.get('title') or ''} {essence.get('crux') or ''}".lower()
        kw_count = 0
        for w in re.findall(r"[a-z0-9]{3,28}", text_blob):
            if w in _SEARCH_STOPWORDS:
                continue
            _put(w, "keyword", 1.3)
            kw_count += 1
            if kw_count >= 14:
                break

        for ident, (kind, weight) in best.items():
            conn.execute(
                """
                INSERT INTO essence_identifiers (user_id, identifier, kind, essence_id, weight, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (user_id, ident, kind, eid, round(weight, 2), now_s),
            )

        if getattr(self, "_fts_enabled", False):
            try:
                conn.execute("DELETE FROM chat_essences_fts WHERE essence_id = ?", (eid,))
                ident_txt = " ".join(sorted(best.keys()))
                conn.execute(
                    """
                    INSERT INTO chat_essences_fts (
                        essence_id, user_id, essence_key, title, crux, takeaway,
                        identifiers_text, user_intent, primary_theme
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        eid,
                        user_id,
                        essence.get("essence_key") or "",
                        essence.get("title") or "",
                        essence.get("crux") or "",
                        essence.get("takeaway") or "",
                        ident_txt,
                        essence.get("user_intent") or "",
                        essence.get("primary_theme") or "",
                    ),
                )
            except sqlite3.OperationalError:
                pass

    def upsert_chat_essence(
        self,
        user_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        now_s = utc_now().isoformat()
        raw_key = normalize_identifier(str(payload.get("essence_key") or payload.get("title") or "chat-thread"))
        essence_key = raw_key or f"thread-{uuid.uuid4().hex[:8]}"
        primary_theme = str(payload.get("primary_theme") or "core_identity")
        if primary_theme not in MEMORY_THEMES:
            primary_theme = "core_identity"
        sec_themes = [
            t for t in (payload.get("secondary_themes") or [])
            if t in MEMORY_THEMES and t != primary_theme
        ][:3]
        status = str(payload.get("status") or "active").lower()
        if status not in ("active", "resolved", "recurring"):
            status = "active"

        # Clean display #identifiers
        clean_tags: list[str] = []
        seen_tags: set[str] = set()
        for raw_tag in payload.get("identifiers") or []:
            ft = format_display_tag(str(raw_tag))
            if ft and len(ft) >= 3 and ft[1:] not in _SEARCH_STOPWORDS and ft not in seen_tags:
                seen_tags.add(ft)
                clean_tags.append(ft)

        in_entities = payload.get("entities") if isinstance(payload.get("entities"), dict) else {}
        new_msg_ids = [int(x) for x in (payload.get("source_msg_ids") or []) if x]

        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            existing_row = conn.execute(
                "SELECT * FROM chat_essences WHERE user_id = ? AND essence_key = ?",
                (user_id, essence_key),
            ).fetchone()

            if existing_row:
                existing = self._row_to_essence(existing_row)
                eid = existing["id"]
                created_at = existing["created_at"]
                pinned = 1 if existing["pinned"] else 0

                for old_tag in existing["identifiers"]:
                    if old_tag not in seen_tags and len(clean_tags) < 10:
                        seen_tags.add(old_tag)
                        clean_tags.append(old_tag)

                merged_entities: dict[str, list[str]] = {}
                for ek in ("people", "places", "dates", "topics"):
                    vals: list[str] = []
                    seen_v: set[str] = set()
                    for item in [*(in_entities.get(ek) or []), *(existing["entities"].get(ek) or [])]:
                        s_it = str(item).strip()
                        if s_it and s_it.casefold() not in seen_v:
                            seen_v.add(s_it.casefold())
                            vals.append(s_it)
                    if vals:
                        merged_entities[ek] = vals[:8]

                old_ids = [int(x) for x in existing["source_msg_ids"] if x]
                has_unseen_msg = any(m not in old_ids for m in new_msg_ids) if new_msg_ids else True
                merged_ids = list(dict.fromkeys([*old_ids, *new_msg_ids]))[-14:]
                turn_count = int(existing["turn_count"]) + (1 if has_unseen_msg else 0)
                last_msg_id = max(merged_ids) if merged_ids else existing.get("last_msg_id")
                title = str(payload.get("title") or existing["title"]).strip()[:90]
                crux = str(payload.get("crux") or existing["crux"]).strip()[:420]
                takeaway = str(payload.get("takeaway") or existing["takeaway"]).strip()[:280]
                user_intent = normalize_identifier(str(payload.get("user_intent") or existing["user_intent"])).replace("-", "_") or "general_guidance"
                analysis_source = str(payload.get("analysis_source") or existing["analysis_source"])
            else:
                eid = str(uuid.uuid4())
                created_at = str(payload.get("created_at") or now_s)
                pinned = 1 if payload.get("pinned") else 0
                merged_entities = {
                    ek: [str(x).strip() for x in (in_entities.get(ek) or []) if str(x).strip()][:8]
                    for ek in ("people", "places", "dates", "topics")
                    if in_entities.get(ek)
                }
                merged_ids = list(dict.fromkeys(new_msg_ids))[-14:]
                turn_count = 1
                last_msg_id = max(merged_ids) if merged_ids else None
                title = str(payload.get("title") or essence_key.replace("-", " ").title()).strip()[:90]
                crux = str(payload.get("crux") or title).strip()[:420]
                takeaway = str(payload.get("takeaway") or "").strip()[:280]
                user_intent = normalize_identifier(str(payload.get("user_intent") or "general_guidance")).replace("-", "_") or "general_guidance"
                analysis_source = str(payload.get("analysis_source") or "deterministic")

            clean_tags = clean_tags[:10]
            conn.execute(
                """
                INSERT INTO chat_essences (
                    id, user_id, essence_key, title, crux, user_intent, primary_theme,
                    secondary_themes_json, takeaway, status, identifiers_json, entities_json,
                    turn_count, source_msg_ids_json, last_msg_id, pinned, analysis_source,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id, essence_key) DO UPDATE SET
                    title=excluded.title,
                    crux=excluded.crux,
                    user_intent=excluded.user_intent,
                    primary_theme=excluded.primary_theme,
                    secondary_themes_json=excluded.secondary_themes_json,
                    takeaway=excluded.takeaway,
                    status=excluded.status,
                    identifiers_json=excluded.identifiers_json,
                    entities_json=excluded.entities_json,
                    turn_count=excluded.turn_count,
                    source_msg_ids_json=excluded.source_msg_ids_json,
                    last_msg_id=excluded.last_msg_id,
                    analysis_source=excluded.analysis_source,
                    updated_at=excluded.updated_at
                """,
                (
                    eid,
                    user_id,
                    essence_key,
                    title,
                    crux,
                    user_intent,
                    primary_theme,
                    json.dumps(sec_themes, ensure_ascii=False),
                    takeaway,
                    status,
                    json.dumps(clean_tags, ensure_ascii=False),
                    json.dumps(merged_entities, ensure_ascii=False),
                    turn_count,
                    json.dumps(merged_ids, ensure_ascii=False),
                    last_msg_id,
                    pinned,
                    analysis_source,
                    created_at,
                    now_s,
                ),
            )
            saved_row = conn.execute(
                "SELECT * FROM chat_essences WHERE user_id = ? AND essence_key = ?",
                (user_id, essence_key),
            ).fetchone()
            saved = self._row_to_essence(saved_row)
            self._sync_essence_index_conn(conn, user_id, saved)
            return saved

    def list_chat_essences(
        self,
        user_id: str,
        theme: str | None = None,
        status: str | None = None,
        limit: int = 40,
    ) -> list[dict[str, Any]]:
        clauses = ["user_id = ?"]
        params: list[Any] = [user_id]
        if theme and theme in MEMORY_THEMES:
            clauses.append("(primary_theme = ? OR secondary_themes_json LIKE ?)")
            params.extend([theme, f'%"{theme}"%'])
        if status in ("active", "resolved", "recurring"):
            clauses.append("status = ?")
            params.append(status)
        params.append(limit)
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT * FROM chat_essences
                WHERE {' AND '.join(clauses)}
                ORDER BY pinned DESC, updated_at DESC
                LIMIT ?
                """,
                params,
            ).fetchall()
            return [self._row_to_essence(r) for r in rows]

    def get_chat_essence(self, user_id: str, essence_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM chat_essences WHERE user_id = ? AND (id = ? OR essence_key = ?)",
                (user_id, essence_id, essence_id),
            ).fetchone()
            return self._row_to_essence(row) if row else None

    def update_chat_essence_flags(
        self,
        user_id: str,
        essence_id: str,
        *,
        pinned: bool | None = None,
        status: str | None = None,
    ) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM chat_essences WHERE user_id = ? AND id = ?",
                (user_id, essence_id),
            ).fetchone()
            if not row:
                return None
            new_pin = int(bool(pinned)) if pinned is not None else int(row["pinned"])
            new_status = status if status in ("active", "resolved", "recurring") else row["status"]
            conn.execute(
                "UPDATE chat_essences SET pinned = ?, status = ?, updated_at = ? WHERE user_id = ? AND id = ?",
                (new_pin, new_status, utc_now().isoformat(), user_id, essence_id),
            )
            updated = conn.execute(
                "SELECT * FROM chat_essences WHERE user_id = ? AND id = ?",
                (user_id, essence_id),
            ).fetchone()
            return self._row_to_essence(updated) if updated else None

    def delete_chat_essence(self, user_id: str, essence_id: str | None = None) -> int:
        with self._lock, self._connect() as conn:
            if essence_id and essence_id != "all":
                if getattr(self, "_fts_enabled", False):
                    try:
                        conn.execute(
                            "DELETE FROM chat_essences_fts WHERE user_id = ? AND essence_id = ?",
                            (user_id, essence_id),
                        )
                    except sqlite3.OperationalError:
                        pass
                cur = conn.execute(
                    "DELETE FROM chat_essences WHERE user_id = ? AND id = ?",
                    (user_id, essence_id),
                )
                return int(cur.rowcount or 0)
            if getattr(self, "_fts_enabled", False):
                try:
                    conn.execute("DELETE FROM chat_essences_fts WHERE user_id = ?", (user_id,))
                except sqlite3.OperationalError:
                    pass
            cur = conn.execute("DELETE FROM chat_essences WHERE user_id = ?", (user_id,))
            return int(cur.rowcount or 0)

    def get_top_identifiers(self, user_id: str, limit: int = 14) -> list[dict[str, Any]]:
        """Return curated `#identifier` handles ranked by frequency & recency across `chat_essences`."""
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT identifiers_json, pinned, updated_at FROM chat_essences WHERE user_id = ? ORDER BY updated_at DESC",
                (user_id,),
            ).fetchall()
        counts: dict[str, dict[str, Any]] = {}
        for idx, r in enumerate(rows):
            tags = json.loads(r["identifiers_json"] or "[]")
            pin_bonus = 0.5 if r["pinned"] else 0.0
            rec_bonus = max(0.0, 0.4 - idx * 0.03)
            for tg in tags:
                ft = format_display_tag(str(tg))
                if not ft:
                    continue
                entry = counts.setdefault(ft, {"tag": ft, "identifier": ft[1:], "count": 0, "score": 0.0})
                entry["count"] += 1
                entry["score"] += 1.0 + pin_bonus + rec_bonus
        ranked = sorted(counts.values(), key=lambda x: (-x["score"], -x["count"], x["tag"]))
        for item in ranked:
            item.pop("score", None)
        return ranked[:limit]

    def search_chat_essences(
        self,
        user_id: str,
        query: str,
        themes: list[str] | None = None,
        limit: int = 6,
        include_fallback_active: bool = False,
    ) -> list[dict[str, Any]]:
        """
        Sub-millisecond hybrid lookup across:
          1. `essence_identifiers` (exact & prefix `#tag` / entity / place / person / date / slug index)
          2. `chat_essences_fts` (Porter-stemmed FTS5 BM25 ranking across title, crux, takeaway & identifiers)
          3. Theme affinity + pinned priority + active recency boost
        """
        handles, fts_tokens = extract_query_identifiers(query)
        scores: dict[str, float] = {}
        matched_map: dict[str, list[str]] = {}

        with self._lock, self._connect() as conn:
            # 1. Direct & Prefix Identifier Layer Lookup
            if handles:
                placeholders = ",".join("?" for _ in handles)
                id_rows = conn.execute(
                    f"""
                    SELECT essence_id, identifier, kind, weight
                    FROM essence_identifiers
                    WHERE user_id = ? AND identifier IN ({placeholders})
                    """,
                    [user_id, *handles],
                ).fetchall()
                for r in id_rows:
                    eid = r["essence_id"]
                    scores[eid] = scores.get(eid, 0.0) + float(r["weight"]) * 1.4
                    lst = matched_map.setdefault(eid, [])
                    tag = f"#{r['identifier']}"
                    if tag not in lst:
                        lst.append(tag)

                # Prefix match on longer handles (e.g. "promot" -> "promotion", "nainit" -> "nainital")
                long_handles = [h for h in handles if len(h) >= 4][:6]
                if long_handles:
                    like_clauses = " OR ".join("identifier LIKE ?" for _ in long_handles)
                    pref_rows = conn.execute(
                        f"""
                        SELECT essence_id, identifier, weight
                        FROM essence_identifiers
                        WHERE user_id = ? AND ({like_clauses})
                        """,
                        [user_id, *[f"{h}%" for h in long_handles]],
                    ).fetchall()
                    for r in pref_rows:
                        eid = r["essence_id"]
                        tag = f"#{r['identifier']}"
                        if tag not in matched_map.get(eid, []):
                            scores[eid] = scores.get(eid, 0.0) + float(r["weight"]) * 0.85
                            matched_map.setdefault(eid, []).append(tag)

            # 2. FTS5 BM25 Full-Text Recall Layer
            if fts_tokens:
                if getattr(self, "_fts_enabled", False):
                    fts_expr = " OR ".join(f'"{tok}"*' for tok in fts_tokens)
                    try:
                        fts_rows = conn.execute(
                            """
                            SELECT essence_id, bm25(chat_essences_fts, 0.0, 0.0, 2.2, 2.6, 2.0, 1.4, 2.2, 1.0, 0.8) AS rk
                            FROM chat_essences_fts
                            WHERE chat_essences_fts MATCH ? AND user_id = ?
                            LIMIT 20
                            """,
                            (fts_expr, user_id),
                        ).fetchall()
                        for r in fts_rows:
                            eid = r["essence_id"]
                            bm_score = min(4.5, max(0.6, -float(r["rk"] or 0.0)))
                            scores[eid] = scores.get(eid, 0.0) + bm_score
                    except sqlite3.OperationalError:
                        pass
                else:
                    like_c = " OR ".join("(lower(title) LIKE ? OR lower(crux) LIKE ?)" for _ in fts_tokens[:5])
                    l_args: list[Any] = [user_id]
                    for tok in fts_tokens[:5]:
                        l_args.extend([f"%{tok}%", f"%{tok}%"])
                    for r in conn.execute(
                        f"SELECT id FROM chat_essences WHERE user_id = ? AND ({like_c}) LIMIT 15",
                        l_args,
                    ).fetchall():
                        scores[r["id"]] = scores.get(r["id"], 0.0) + 2.0

            # Fetch candidate rows (plus optional active/pinned fallback for conversational continuity)
            cand_ids = list(scores.keys())
            candidates: dict[str, dict[str, Any]] = {}
            if cand_ids:
                ph = ",".join("?" for _ in cand_ids)
                for r in conn.execute(
                    f"SELECT * FROM chat_essences WHERE user_id = ? AND id IN ({ph})",
                    [user_id, *cand_ids],
                ).fetchall():
                    candidates[r["id"]] = self._row_to_essence(r)

            if include_fallback_active and len(candidates) < 2:
                fb_rows = conn.execute(
                    """
                    SELECT * FROM chat_essences
                    WHERE user_id = ? AND (pinned = 1 OR status IN ('active', 'recurring'))
                    ORDER BY pinned DESC, updated_at DESC
                    LIMIT 3
                    """,
                    (user_id,),
                ).fetchall()
                for idx, r in enumerate(fb_rows):
                    if r["id"] not in candidates:
                        candidates[r["id"]] = self._row_to_essence(r)
                        scores[r["id"]] = max(scores.get(r["id"], 0.0), 0.9 - idx * 0.2)

        if not candidates:
            return []

        theme_set = set(themes or []) - {"core_identity"}
        now_ts = utc_now().timestamp()
        scored_items: list[tuple[float, dict[str, Any]]] = []

        for eid, item in candidates.items():
            base = scores.get(eid, 0.0)
            if theme_set:
                if item["primary_theme"] in theme_set:
                    base += 1.1
                elif theme_set.intersection(item.get("secondary_themes") or []):
                    base += 0.55
            if item.get("pinned"):
                base += 0.9
            if item.get("status") == "active":
                base += 0.35
            try:
                age_days = max(0.0, (now_ts - datetime.fromisoformat(item["updated_at"]).timestamp()) / 86400.0)
                base += max(0.0, 0.55 - age_days * 0.02)
            except Exception:
                pass
            enriched = dict(item)
            enriched["relevance_score"] = round(base, 2)
            enriched["matched_identifiers"] = matched_map.get(eid, [])[:5]
            scored_items.append((base, enriched))

        if theme_set and not handles and not fts_tokens:
            scored_items = [x for x in scored_items if x[1]["primary_theme"] in theme_set or theme_set.intersection(x[1].get("secondary_themes") or [])]

        scored_items.sort(key=lambda x: (-x[0], x[1]["updated_at"]), reverse=False)
        return [item for _, item in scored_items[:limit]]

    # ---- Inner Circle / Orbit Profiles (Partner, Lover, Spouse, Parents, Children, Friends) ----
    def upsert_inner_circle_person(self, user_id: str, data: dict[str, Any]) -> dict[str, Any]:
        now_s = utc_now().isoformat()
        clean_name = data["name"].strip()
        rel = data["relationship"].strip()
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT id FROM inner_circle_profiles WHERE user_id = ? AND lower(name) = lower(?)",
                (user_id, clean_name),
            ).fetchone()
            cid = data.get("id")
            if cid and not conn.execute(
                "SELECT 1 FROM inner_circle_profiles WHERE user_id=? AND id=?", (user_id, cid)
            ).fetchone():
                raise LookupError("Orbit profile not found.")
            if existing and cid != existing["id"]:
                raise ValueError("Name already saved. Edit that person or use a distinct name.")
            cid = cid or str(uuid.uuid4())
            conn.execute(
                """
                INSERT INTO inner_circle_profiles (
                    id, user_id, name, relationship, gender, dob_iso, time_known,
                    birth_place, birth_lat, birth_lon, birth_tz_name, birth_tz_offset,
                    lagna_sign, moon_sign, moon_nakshatra, spark_score, natal_summary_json, notes, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name=excluded.name,
                    relationship=excluded.relationship,
                    gender=excluded.gender,
                    dob_iso=excluded.dob_iso,
                    time_known=excluded.time_known,
                    birth_place=excluded.birth_place,
                    birth_lat=excluded.birth_lat,
                    birth_lon=excluded.birth_lon,
                    birth_tz_name=excluded.birth_tz_name,
                    birth_tz_offset=excluded.birth_tz_offset,
                    lagna_sign=excluded.lagna_sign,
                    moon_sign=excluded.moon_sign,
                    moon_nakshatra=excluded.moon_nakshatra,
                    spark_score=excluded.spark_score,
                    natal_summary_json=excluded.natal_summary_json,
                    notes=excluded.notes,
                    updated_at=excluded.updated_at
                """,
                (
                    cid,
                    user_id,
                    clean_name,
                    rel,
                    data.get("gender") or "O",
                    data["dob_iso"],
                    1 if data.get("time_known", True) else 0,
                    data["birth_place"],
                    float(data["birth_lat"]),
                    float(data["birth_lon"]),
                    data.get("birth_tz_name") or "Asia/Kolkata",
                    float(data["birth_tz_offset"]),
                    data.get("lagna_sign") or "",
                    data.get("moon_sign") or "",
                    data.get("moon_nakshatra") or "",
                    data.get("spark_score"),
                    json.dumps(data.get("natal_summary") or {}, ensure_ascii=False),
                    data.get("notes") or "",
                    now_s,
                ),
            )
            row = conn.execute("SELECT * FROM inner_circle_profiles WHERE user_id=? AND id=?", (user_id, cid)).fetchone()
            result = dict(row)
            result["natal_summary"] = json.loads(result.pop("natal_summary_json"))
            result["time_known"] = bool(result["time_known"])
            return result

    def list_inner_circle(self, user_id: str) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM inner_circle_profiles WHERE user_id = ? ORDER BY updated_at DESC",
                (user_id,),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["time_known"] = bool(d["time_known"])
                d["natal_summary"] = json.loads(d.pop("natal_summary_json") or "{}")
                out.append(d)
            return out

    def delete_inner_circle_person(self, user_id: str, person_id: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM inner_circle_profiles WHERE user_id = ? AND id = ?", (user_id, person_id))

    def resolve_contacts_mentioned(self, user_id: str, text: str) -> list[dict[str, Any]]:
        """Match saved Inner Circle people by exact/first name AND/OR relationship synonyms ('wife and daughter', 'mom and dad', etc.)."""
        people = self.list_inner_circle(user_id)
        if not people:
            return []
        low = text.casefold()

        def mentioned(term: str) -> bool:
            return bool(term and re.search(r"(?<!\w)" + re.escape(term.casefold()) + r"(?!\w)", low))

        full = [p for p in people if mentioned(p["name"])]
        named = list(full) if full else [p for p in people if mentioned(p["name"].split()[0])]
        named_ids = {p["id"] for p in named}
        named_rels = {p["relationship"].casefold() for p in named}

        rel_synonyms: dict[str, tuple[str, ...]] = {
            "partner": ("partner", "lover", "girlfriend", "boyfriend", "gf", "bf", "bae", "significant other"),
            "crush": ("crush", "situationship", "dating", "lover"),
            "spouse": ("spouse", "wife", "husband", "hubby", "wifey", "married", "partner", "lover"),
            "father": ("father", "dad", "papa", "pitaji", "pops", "parents"),
            "mother": ("mother", "mom", "mummy", "maa", "mata", "parents"),
            "child": ("child", "kid", "daughter", "son", "baby"),
            "sibling": ("brother", "sister", "bro", "sis", "sibling"),
            "friend": ("friend", "bestie"),
            "grandfather": ("grandfather", "grandpa", "dadaji", "nanaji", "grandparents"),
            "grandmother": ("grandmother", "grandma", "dadiji", "naniji", "grandparents"),
            "co-founder": ("co-founder", "cofounder"),
        }
        terms = {p["relationship"].casefold() for p in people}
        aliases = {alias for rel in terms for alias in rel_synonyms.get(rel, ())}
        pattern = "|".join(re.escape(term) for term in sorted(terms | aliases, key=len, reverse=True))
        hits = set(re.findall(r"(?<!\w)(?:" + pattern + r")(?!\w)", low)) if pattern else set()
        rel_matched = [
            p for p in people
            if p["id"] not in named_ids
            and p["relationship"].casefold() not in named_rels
            and (
                p["relationship"].casefold() in hits
                or (hits - terms).intersection(rel_synonyms.get(p["relationship"].casefold(), ()))
            )
        ]
        return named + rel_matched

    @staticmethod
    def is_ambiguous_contact_match(matched: list[dict[str, Any]], text: str) -> bool:
        """
        Return True ONLY when two or more matched contacts collide on the same role/first-name
        without being explicitly disambiguated by their full names (e.g., 2 friends when asking
        'my friend'). Distinct roles like ('spouse', 'child') or ('father', 'mother') are NOT ambiguous!
        """
        if len(matched) <= 1:
            return False
        low = text.casefold()

        def has_full_name(p: dict[str, Any]) -> bool:
            nm = p["name"].casefold()
            return bool(nm and re.search(r"(?<!\w)" + re.escape(nm) + r"(?!\w)", low))

        if all(has_full_name(p) for p in matched):
            return False
        rels = [p["relationship"].casefold() for p in matched]
        if len(set(rels)) < len(rels):
            return True
        first_names = [p["name"].split()[0].casefold() for p in matched if p["name"].strip()]
        if len(set(first_names)) < len(first_names):
            return True
        return False
