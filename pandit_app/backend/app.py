"""
FastAPI Multi-Tenant Backend for the Vedic Pandit Android Application.

Endpoints:
  - POST /api/auth/request-otp     -> Zero-cost Email 6-digit OTP
  - POST /api/auth/verify-otp      -> Verify OTP & issue 90-day JWT
  - GET  /api/geo/search?q=...     -> Worldwide City Autocomplete
  - POST /api/onboarding/calibrate -> Second-by-Second Birth-Time Rectification + Natal Lock
  - GET  /api/me                   -> Profile, Rectified Natal Chart, & Voluntary Dakshina info
  - GET  /api/history              -> Bounded 30-day chat history sync
  - GET  /api/memory               -> View all 7 Thematized Long-Term Memory Buckets
  - DELETE /api/memory/{theme}     -> Prune/clear a specific memory theme (or 'all')
  - POST /api/chat/stream          -> Zero-Hallucination SSE Streaming Pandit Chat
"""

from __future__ import annotations

import asyncio
import json
import os
from contextlib import asynccontextmanager
from datetime import date, datetime, time
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, model_validator

from astro_generalizer import (
    EVENT_CATEGORY_MAP,
    compute_daily_signal_and_sky_dispatch,
    jme,
    rectify_birth_time_second_by_second,
    user_now_local,
)
from auth_service import (
    RATE_LIMITER,
    decode_auth_token,
    is_production_env,
    request_email_otp,
    verify_email_otp_and_issue_jwt,
)
from db import BACKEND_DIR, DB_PATH, MEMORY_THEMES, MultiUserDB, get_retention_days
from geo_service import resolve_tz_for_coords_and_dt, search_places
from multi_user_agent import stream_pandit_for_user
from orbit import calculate_orbit
import insights
import readings
from thematic_memory import (
    enqueue_unanalyzed_backlog,
    get_analyzer_status,
    seed_initial_memory_from_onboarding,
)


@asynccontextmanager
async def _lifespan(_: FastAPI):
    if db.db_path == DB_PATH and (os.getenv("ECLIPTIQ_AUTO_BACKUP") or "1").strip() == "1":
        try:
            db.create_online_backup()
        except Exception:
            pass
    enqueue_unanalyzed_backlog(db)
    yield


app = FastAPI(
    title="ECLIPTIQ — Sidereal Mechanics & Personal Timing API",
    version="1.4.0",
    lifespan=_lifespan,
)

_raw_origins = [o.strip() for o in (os.getenv("CORS_ORIGINS") or "*").split(",") if o.strip()]
if _raw_origins == ["*"] and is_production_env():
    _cors_origins = ["https://localhost", "http://localhost", "capacitor://localhost"]
else:
    _cors_origins = _raw_origins or ["*"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=_cors_origins != ["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

db = MultiUserDB()
MOBILE_WWW = BACKEND_DIR.parent / "mobile" / "www"


class RequestOtpIn(BaseModel):
    email: str


class VerifyOtpIn(BaseModel):
    email: str
    otp: str


class LifeEventItem(BaseModel):
    category: str
    event_date: str
    title: str = Field("", max_length=500)
    notes: str = Field("", max_length=1000)

    @model_validator(mode="after")
    def check_event(self):
        if self.category != "other" and self.category.removeprefix("other:") not in EVENT_CATEGORY_MAP:
            raise ValueError("Select an event category or Other.")
        if self.category.startswith("other") and not self.title.strip():
            raise ValueError("Describe the custom event.")
        fmt = "%Y-%m" if len(self.event_date) == 7 else "%Y-%m-%d"
        if datetime.strptime(self.event_date, fmt).strftime(fmt) != self.event_date:
            raise ValueError("Enter a valid event date.")
        return self


class OnboardingCalibrateIn(BaseModel):
    full_name: str = Field(..., min_length=1, max_length=120)
    gender: str = Field(..., pattern="^(M|F|O)$")
    dob_date: str = Field(..., description="YYYY-MM-DD")
    dob_time: str = Field(..., description="HH:MM or HH:MM:SS")
    uncertainty_minutes: int = Field(default=10, ge=1, le=60)
    birth_place: str
    birth_lat: float
    birth_lon: float
    current_city: str
    current_lat: float
    current_lon: float
    life_events: list[LifeEventItem] = Field(default_factory=list)


class ChatIn(BaseModel):
    message: str


class CirclePersonIn(BaseModel):
    id: str | None = None
    name: str = Field(..., min_length=1, max_length=100)
    relationship: str = Field(default="partner", max_length=60)
    gender: str = Field(default="O", pattern="^(M|F|O)$")
    dob_date: date
    dob_time: time | None = None
    time_known: bool = True
    birth_place: str = Field(min_length=1, max_length=200)
    birth_lat: float = Field(ge=-90, le=90)
    birth_lon: float = Field(ge=-180, le=180)
    notes: str = Field("", max_length=1000)
    uncertainty_minutes: int = Field(10, ge=1, le=60)
    life_events: list[LifeEventItem] = Field(default_factory=list, max_length=30)
    use_estimate: bool = False

    @model_validator(mode="after")
    def check_birth(self):
        if not self.name.strip() or not self.birth_place.strip() or self.relationship.strip().casefold() in ("", "other"):
            raise ValueError("Enter a name, relationship and birthplace.")
        if self.time_known and (not self.dob_time or self.dob_time.tzinfo is not None):
            raise ValueError("Enter a local birth time or switch off Known time.")
        if self.dob_date > date.today():
            raise ValueError("Birth date cannot be in the future.")
        for e in self.life_events:
            if e.event_date < self.dob_date.isoformat()[:len(e.event_date)] or e.event_date > date.today().isoformat():
                raise ValueError("Milestones must fall between birth and today.")
        if self.use_estimate and (not self.time_known or not any(e.category != "other" for e in self.life_events)):
            raise ValueError("An estimated chart needs a recorded time and a scored milestone.")
        return self


def get_current_user_id(authorization: str | None = Header(default=None)) -> str:
    if not authorization:
        raise HTTPException(status_code=401, detail="Missing Authorization Bearer token.")
    try:
        claims = decode_auth_token(authorization)
        uid = str(claims["sub"])
        if not db.get_user(uid):
            raise HTTPException(status_code=401, detail="Account not found. Please sign in again.")
        return uid
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=401, detail=f"Invalid or expired token: {exc}") from exc


@app.get("/healthz")
def api_healthz() -> dict[str, Any]:
    return {
        "status": "ok",
        "version": app.version,
        "environment": "production" if is_production_env() else "development",
    }


@app.get("/readyz")
def api_readyz() -> dict[str, Any]:
    db_ok = db.ping()
    swe_pos = jme.calc_positions(jme.dt_to_jd(datetime(2026, 1, 1, 12, 0), 0.0))
    swe_ok = "Moon" in swe_pos and "Sun" in swe_pos
    if not (db_ok and swe_ok):
        raise HTTPException(status_code=503, detail="Service dependencies not ready.")
    return {
        "status": "ready",
        "db": "ok",
        "ephemeris": "ok",
        "fts5": bool(getattr(db, "_fts_enabled", False)),
    }


@app.post("/api/auth/request-otp")
def api_request_otp(body: RequestOtpIn, request: Request) -> dict[str, Any]:
    forwarded = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    client_ip = forwarded or (request.client.host if request.client else "")
    try:
        return request_email_otp(db, body.email, client_ip=client_ip)
    except PermissionError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/api/auth/verify-otp")
def api_verify_otp(body: VerifyOtpIn) -> dict[str, Any]:
    try:
        return verify_email_otp_and_issue_jwt(db, body.email, body.otp)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/geo/search")
def api_geo_search(q: str = Query(..., min_length=2)) -> dict[str, Any]:
    return {"results": search_places(q)}


@app.post("/api/onboarding/calibrate")
def api_onboarding_calibrate(
    body: OnboardingCalibrateIn,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    t_parts = body.dob_time.strip().split(":")
    hh = int(t_parts[0])
    mm = int(t_parts[1]) if len(t_parts) > 1 else 0
    ss = int(t_parts[2]) if len(t_parts) > 2 else 0
    raw_dob = datetime.strptime(body.dob_date.strip(), "%Y-%m-%d").replace(hour=hh, minute=mm, second=ss)

    b_tz_name, b_tz_off = resolve_tz_for_coords_and_dt(body.birth_lat, body.birth_lon, raw_dob)
    c_tz_name, c_tz_off = resolve_tz_for_coords_and_dt(body.current_lat, body.current_lon, datetime.now())

    ev_dicts = [ev.model_dump() for ev in body.life_events]
    rect = rectify_birth_time_second_by_second(
        full_name=body.full_name.strip(),
        gender=body.gender,
        raw_dob=raw_dob,
        birth_place=body.birth_place.strip(),
        birth_lat=body.birth_lat,
        birth_lon=body.birth_lon,
        birth_tz_offset=b_tz_off,
        uncertainty_minutes=body.uncertainty_minutes,
        life_events=ev_dicts,
    )

    profile_payload = {
        "full_name": body.full_name.strip(),
        "gender": body.gender,
        "raw_dob_iso": raw_dob.isoformat(),
        "rectified_dob_iso": rect["rectified_dob_iso"],
        "shadow_dob_iso": rect["shadow_dob_iso"],
        "uncertainty_minutes": body.uncertainty_minutes,
        "birth_place": body.birth_place.strip(),
        "birth_lat": body.birth_lat,
        "birth_lon": body.birth_lon,
        "birth_tz_name": b_tz_name,
        "birth_tz_offset": b_tz_off,
        "current_city": body.current_city.strip(),
        "current_lat": body.current_lat,
        "current_lon": body.current_lon,
        "current_tz_name": c_tz_name,
        "current_tz_offset": c_tz_off,
        "rectification_confidence": rect["confidence"],
        "rectification_report": rect["report"],
        "natal_charter_text": rect["natal_charter_text"],
        "natal_summary": rect["natal_summary"],
    }
    db.save_birth_profile_and_events(user_id, profile_payload, ev_dicts)

    saved_row = db.get_birth_profile(user_id)
    if saved_row:
        seed_initial_memory_from_onboarding(db, user_id, saved_row, ev_dicts)

    return {
        "status": "calibrated",
        "rectification": rect["report"],
        "natal_summary": rect["natal_summary"],
    }


@app.get("/api/me")
def api_me(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    user = db.get_user(user_id)
    prof = db.get_birth_profile(user_id)
    dakshina_url = (os.getenv("DAKSHINA_UPI_OR_URL") or "").strip()
    if not prof:
        return {"user": user, "has_onboarded": False, "dakshina_url": dakshina_url}
    return {
        "user": user,
        "has_onboarded": True,
        "profile": {
            "full_name": prof["full_name"],
            "gender": prof["gender"],
            "raw_dob_iso": prof["raw_dob_iso"],
            "rectified_dob_iso": prof["rectified_dob_iso"],
            "uncertainty_minutes": prof["uncertainty_minutes"],
            "birth_place": prof["birth_place"],
            "birth_lat": prof["birth_lat"],
            "birth_lon": prof["birth_lon"],
            "birth_tz_name": prof["birth_tz_name"],
            "current_city": prof["current_city"],
            "current_lat": prof["current_lat"],
            "current_lon": prof["current_lon"],
            "current_tz_name": prof["current_tz_name"],
            "rectification": json.loads(prof["rectification_json"] or "{}"),
            "natal_summary": json.loads(prof["natal_summary_json"] or "{}"),
        },
        "life_events": db.get_life_events(user_id),
        "retention_days": get_retention_days(),
        "dakshina_url": dakshina_url,
    }


@app.get("/api/me/export")
def api_me_export(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    try:
        return db.export_user_data(user_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.delete("/api/me")
def api_delete_me(user_id: str = Depends(get_current_user_id)) -> dict[str, str]:
    deleted = db.delete_user_account(user_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Account not found.")
    return {"status": "deleted"}


@app.get("/api/history")
def api_history(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    return {
        "retention_days": get_retention_days(),
        "messages": db.get_recent_chat_messages(user_id, limit=60),
    }


@app.get("/api/brief")
def api_brief(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    prof = db.get_birth_profile(user_id)
    if not prof:
        raise HTTPException(status_code=400, detail="Complete birth calibration first.")
    payload = compute_daily_signal_and_sky_dispatch(prof)
    now_iso = user_now_local(prof).strftime("%Y-%m-%d")
    month_prefix = now_iso[:7]
    active_raw = db.list_chat_essences(user_id, limit=12)
    relevant_threads = []
    for e in active_raw:
        if e.get("status") == "resolved":
            continue
        dates = (e.get("entities") or {}).get("dates") or []
        upcoming_match = any(d >= now_iso or d == month_prefix for d in dates)
        if e.get("pinned") or upcoming_match or len(relevant_threads) < 2:
            relevant_threads.append(
                {
                    "id": e["id"],
                    "essence_key": e["essence_key"],
                    "title": e["title"],
                    "crux": e["crux"],
                    "takeaway": e["takeaway"],
                    "primary_theme": e["primary_theme"],
                    "user_intent": e["user_intent"],
                    "identifiers": (e.get("identifiers") or [])[:4],
                    "dates": dates[:2],
                    "pinned": e["pinned"],
                }
            )
        if len(relevant_threads) >= 3:
            break
    payload["active_threads"] = relevant_threads
    payload["almanac"] = insights.almanac(prof, user_now_local(prof))
    return payload


class WriteIn(BaseModel):
    kind: str = Field(pattern="^(week|month|year|portrait)$")
    offset: int = Field(0, ge=-4, le=12)


class ReportIn(BaseModel):
    source: str = Field(pattern="^(chat|week|month|year|portrait)$")
    content: str = Field(min_length=1, max_length=20000)
    reason: str = Field("", max_length=300)
    period: str = Field("", max_length=20)


@app.get("/api/insights/{kind}")
def api_insight(kind: str, offset: int = Query(0, ge=-4, le=12), user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    try:
        return readings.show(db, user_id, kind, offset)
    except LookupError as exc:
        raise HTTPException(400, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.post("/api/insights/write")
def api_write_insight(body: WriteIn, user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    allowed, wait = RATE_LIMITER.check_and_record(f"write:{user_id}", 20, 3600.0)
    if not allowed:
        raise HTTPException(429, f"Too many readings at once. Try again in {wait // 60 + 1} minutes.")
    try:
        return readings.write(db, user_id, body.kind, body.offset)
    except LookupError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/report")
def api_report(body: ReportIn, user_id: str = Depends(get_current_user_id)) -> dict[str, str]:
    allowed, _ = RATE_LIMITER.check_and_record(f"report:{user_id}", 30, 3600.0)
    if not allowed:
        raise HTTPException(429, "Too many reports. Try again later.")
    db.report_ai_text(user_id, body.source, body.content, body.reason, body.period)
    return {"status": "received"}


class EssencePatchIn(BaseModel):
    pinned: bool | None = None
    status: str | None = Field(default=None, pattern="^(active|resolved|recurring)$")


class ReindexIn(BaseModel):
    sync: bool = False


@app.get("/api/memory")
def api_memory(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    stored = db.get_thematic_memories(user_id)
    essences = db.list_chat_essences(user_id, limit=50)
    return {
        "available_themes": MEMORY_THEMES,
        "memories": stored,
        "essences": essences,
        "top_identifiers": db.get_top_identifiers(user_id, limit=14),
        "analyzer_status": get_analyzer_status(db, user_id),
    }


@app.get("/api/memory/search")
def api_memory_search(
    q: str = Query(default="", max_length=200),
    theme: str = Query(default="", max_length=60),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    clean_q = q.strip()
    theme_filter = [theme] if theme in MEMORY_THEMES else None
    if clean_q:
        essences = db.search_chat_essences(
            user_id,
            clean_q,
            themes=theme_filter,
            limit=20,
            include_fallback_active=False,
        )
        messages = db.search_chat_messages(user_id, clean_q, limit=12)
    else:
        essences = db.list_chat_essences(user_id, theme=theme if theme in MEMORY_THEMES else None, limit=30)
        messages = []
    return {
        "query": clean_q,
        "theme": theme if theme in MEMORY_THEMES else "",
        "essences": essences,
        "messages": messages,
    }


@app.post("/api/memory/reindex")
def api_memory_reindex(
    body: ReindexIn | None = None,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    run_sync = bool(body.sync) if body else False
    queued = enqueue_unanalyzed_backlog(db, user_id=user_id, sync=run_sync)
    return {
        "status": "processed" if run_sync else "queued",
        "turns_scheduled": queued,
        "analyzer_status": get_analyzer_status(db, user_id),
    }


@app.patch("/api/memory/essences/{essence_id}")
def api_patch_essence(
    essence_id: str,
    body: EssencePatchIn,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    updated = db.update_chat_essence_flags(
        user_id,
        essence_id,
        pinned=body.pinned,
        status=body.status,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Conversation essence not found.")
    return {"status": "updated", "essence": updated}


@app.delete("/api/memory/essences/{essence_id}")
def api_delete_essence(
    essence_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    removed = db.delete_chat_essence(user_id, essence_id)
    if essence_id != "all" and removed == 0:
        raise HTTPException(status_code=404, detail="Conversation essence not found.")
    return {"status": "deleted", "removed": removed}


@app.delete("/api/memory/{theme}")
def api_delete_memory(theme: str, user_id: str = Depends(get_current_user_id)) -> dict[str, str]:
    if theme == "all":
        db.clear_user_memory_theme(user_id, None)
    elif theme in MEMORY_THEMES:
        db.clear_user_memory_theme(user_id, theme)
    else:
        raise HTTPException(status_code=400, detail="Unknown memory theme.")
    return {"status": "cleared", "theme": theme}


@app.get("/api/circle")
def api_list_circle(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    return {"people": db.list_inner_circle(user_id)}


@app.post("/api/circle")
def api_add_circle_person(
    body: CirclePersonIn,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    prof = db.get_birth_profile(user_id)
    if not prof:
        raise HTTPException(status_code=400, detail="Complete your own birth calibration first.")
    try:
        calculated = calculate_orbit(prof, body.model_dump())
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    try:
        saved = db.upsert_inner_circle_person(user_id, calculated)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"status": "saved", "person": saved}


@app.delete("/api/circle/{person_id}")
def api_delete_circle_person(person_id: str, user_id: str = Depends(get_current_user_id)) -> dict[str, str]:
    db.delete_inner_circle_person(user_id, person_id)
    return {"status": "deleted"}


@app.post("/api/chat/stream")
async def api_chat_stream(
    body: ChatIn,
    user_id: str = Depends(get_current_user_id),
) -> StreamingResponse:
    msg = (body.message or "").strip()
    if not msg:
        raise HTTPException(status_code=400, detail="Empty message.")
    max_per_min = max(2, int(os.getenv("CHAT_RATE_LIMIT_PER_MIN") or "20"))
    ok_chat, wait_s = RATE_LIMITER.check_and_record(f"chat:{user_id}", max_per_min, 60.0)
    if not ok_chat:
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit reached ({max_per_min}/min). Please wait {wait_s}s before sending another message.",
        )

    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

    def _worker() -> None:
        try:
            for ev in stream_pandit_for_user(db, user_id, msg):
                loop.call_soon_threadsafe(queue.put_nowait, ev)
        except Exception as exc:
            loop.call_soon_threadsafe(
                queue.put_nowait,
                {"kind": "error", "error": f"{type(exc).__name__}: {exc}"},
            )
        finally:
            loop.call_soon_threadsafe(queue.put_nowait, None)

    loop.run_in_executor(None, _worker)

    async def _sse():
        while True:
            item = await queue.get()
            if item is None:
                break
            yield f"data: {json.dumps(item, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        _sse(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


@app.get("/", response_class=HTMLResponse)
def serve_mobile_preview() -> HTMLResponse:
    index_file = MOBILE_WWW / "index.html"
    if index_file.exists():
        return HTMLResponse(index_file.read_text(encoding="utf-8"))
    return HTMLResponse("<h3>Mobile bundle not built yet.</h3>")


class AppFiles(StaticFiles):
    """Make browsers revalidate, so an updated page never runs with an old script or stylesheet."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


if MOBILE_WWW.exists():
    app.mount("/static", AppFiles(directory=str(MOBILE_WWW)), name="static")
    # Relative asset paths must work both here and inside the Android WebView.
    app.mount("/", AppFiles(directory=str(MOBILE_WWW)), name="www")
