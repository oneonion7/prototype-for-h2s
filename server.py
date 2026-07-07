"""JanVoice AI — FastAPI backend.

Run:  uvicorn server:app --reload --port 8000   (from the janmat/ directory)

Pages:  /            landing (public)
        /login       login/signup      demo: citizen/demo123 · mp/mp123 · officer/officer123 · admin/admin123
        /portal      citizen portal
        /dashboard   MP & officer GIS dashboard
        /projects    development projects tracker
        /analytics   analytics dashboard (staff)
        /assistant   RAG knowledge assistant
        /admin       admin panel
"""

import json
import os
import re
import shutil
import threading
import time
import uuid
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

from fastapi import Depends, FastAPI, Form, Header, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import ai
import auth

BASE = Path(__file__).parent
DATA = BASE / "data"

# On Vercel the bundle is read-only; writes go to /tmp (ephemeral per instance —
# fine for the demo). Locally everything stays in data/ as before.
IS_SERVERLESS = bool(os.environ.get("VERCEL"))
RW_DIR = Path("/tmp/janvoice_data") if IS_SERVERLESS else DATA
if IS_SERVERLESS:
    RW_DIR.mkdir(parents=True, exist_ok=True)


def _rw(name: str) -> Path:
    """Writable path for a data file; seeds it from the bundled copy on cold start."""
    dest = RW_DIR / name
    if IS_SERVERLESS and not dest.exists() and (DATA / name).exists():
        shutil.copy(DATA / name, dest)
    return dest


STORE = _rw("submissions_live.json")
STATUS_STORE = _rw("status.json")
NOTIF_STORE = _rw("notifications.json")
PROJECT_STATUS_STORE = _rw("project_status.json")
auth.USERS_FILE = _rw("users.json")

# problem lifecycle: received -> in_progress -> resolved -> confirmed
#                                     ^                |
#                                     +-- reopened <---+  (citizen says not solved)
VALID_MP_STATUS = {"in_progress", "resolved"}
PROJECT_STATUSES = ["proposed", "approved", "in_progress", "completed", "cancelled"]

app = FastAPI(title="JanVoice AI")
auth.ensure_demo_accounts()

_lock = threading.Lock()
_ranking_cache: Optional[dict] = None
_ranking_dirty = True


# ---------------------------------------------------------------- helpers

def _read(path: Path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def _write(path: Path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


# ---------------------------------------------------------------- rate limiting (in-memory)

_hits: dict = defaultdict(list)

def rate_limit(key: str, limit: int, window_s: int = 60) -> None:
    now = time.time()
    _hits[key] = [t for t in _hits[key] if now - t < window_s]
    if len(_hits[key]) >= limit:
        raise HTTPException(status_code=429, detail="Too many requests — slow down a little")
    _hits[key].append(now)


# ---------------------------------------------------------------- auth

class SignupIn(BaseModel):
    user_id: str
    password: str
    role: str                       # public signup: "citizen" | "mp"
    name: str = ""
    village_id: Optional[str] = None
    domain: str = ""
    area: str = ""


class LoginIn(BaseModel):
    user_id: str
    password: str


def current_user(authorization: Optional[str] = Header(None)) -> Optional[dict]:
    if authorization and authorization.startswith("Bearer "):
        return auth.user_for_token(authorization.removeprefix("Bearer ").strip())
    return None


def require_login(user: Optional[dict] = Depends(current_user)) -> dict:
    if not user:
        raise HTTPException(status_code=401, detail="Please log in")
    return user


def require_staff(user: dict = Depends(require_login)) -> dict:
    if user["role"] not in ("mp", "officer", "admin"):
        raise HTTPException(status_code=403, detail="Staff access only")
    return user


def require_admin(user: dict = Depends(require_login)) -> dict:
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Admin access only")
    return user


@app.post("/api/auth/signup")
def api_signup(body: SignupIn):
    if body.role not in ("citizen", "mp"):
        raise HTTPException(status_code=400, detail="Public signup allows citizen or mp roles")
    try:
        return auth.signup(body.user_id, body.password, body.role,
                           body.name, body.village_id, body.domain, body.area)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/auth/login")
def api_login(body: LoginIn):
    try:
        return auth.login(body.user_id, body.password)
    except ValueError as e:
        raise HTTPException(status_code=401, detail=str(e))


@app.get("/api/me")
def api_me(user: dict = Depends(require_login)):
    return auth.public_profile(user)


# ---------------------------------------------------------------- notifications

def _notify(user_id: str, text: str, link: str = "") -> None:
    with _lock:
        notifs = _read(NOTIF_STORE, [])
        notifs.insert(0, {
            "id": uuid.uuid4().hex[:8], "user_id": user_id,
            "text": text, "link": link, "at": _now(), "read": False,
        })
        _write(NOTIF_STORE, notifs[:500])


def _notify_staff(text: str, link: str = "") -> None:
    for uid, u in auth._load_users().items():
        if u["role"] in ("mp", "officer"):
            _notify(uid, text, link)


@app.get("/api/notifications")
def my_notifications(user: dict = Depends(require_login)):
    return [n for n in _read(NOTIF_STORE, []) if n["user_id"] == user["user_id"]][:30]


@app.post("/api/notifications/read_all")
def read_all(user: dict = Depends(require_login)):
    with _lock:
        notifs = _read(NOTIF_STORE, [])
        for n in notifs:
            if n["user_id"] == user["user_id"]:
                n["read"] = True
        _write(NOTIF_STORE, notifs)
    return {"ok": True}


# ---------------------------------------------------------------- submissions storage

def _status_map() -> dict:
    return _read(STATUS_STORE, {})


def _set_status(sid: str, status: str, by: str) -> dict:
    with _lock:
        m = _status_map()
        entry = m.get(sid, {"history": []})
        entry["status"] = status
        entry["history"].append({"status": status, "by": by, "at": _now()})
        m[sid] = entry
        _write(STATUS_STORE, m)
    return entry


def _all_submissions() -> list:
    subs = _read(DATA / "submissions_seed.json", []) + _read(STORE, [])
    statuses = _status_map()
    for s in subs:
        entry = statuses.get(s["id"])
        s["status"] = entry["status"] if entry else "received"
        s["status_history"] = entry.get("history", []) if entry else []
    return subs


def _append_live(record: dict) -> None:
    global _ranking_dirty
    with _lock:
        live = _read(STORE, [])
        live.append(record)
        _write(STORE, live)
        _ranking_dirty = True


def _villages() -> list:
    return _read(DATA / "constituency.json", {})["villages"]


@app.get("/api/villages")
def list_villages():
    return [{"id": v["id"], "name": v["name"], "mandal": v["mandal"]} for v in _villages()]


@app.get("/api/village_details")
def village_details(user: dict = Depends(require_staff)):
    return _villages()


@app.get("/api/stats")
def public_stats():
    subs = _all_submissions()
    return {
        "total_voices": len(subs),
        "villages_heard": len({s.get("village_id") for s in subs if s.get("village_id")}),
        "languages": len({s.get("language") for s in subs}),
        "confirmed_solved": sum(1 for s in subs if s["status"] == "confirmed"),
    }


# ---------------------------------------------------------------- intake

class SubmissionIn(BaseModel):
    text: str
    channel: str = "portal"
    image_b64: Optional[str] = None
    image_media_type: str = "image/jpeg"
    village_id: Optional[str] = None
    category: Optional[str] = None
    gps: Optional[dict] = None       # {lat, lng} from browser geolocation


def _process(text: str, channel: str, image_b64: Optional[str], media_type: str,
             village_id: Optional[str] = None, category: Optional[str] = None,
             submitted_by: Optional[str] = None, gps: Optional[dict] = None) -> dict:
    try:
        analysis = ai.analyze_submission(text, image_b64, media_type)
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"AI analysis failed: {e}")

    final_village_id = village_id or analysis.village_id
    village_name = analysis.village_name
    if village_id:
        match = next((v for v in _villages() if v["id"] == village_id), None)
        village_name = match["name"] if match else village_name

    record = {
        "id": f"L{uuid.uuid4().hex[:8]}",
        "timestamp": _now(),
        "channel": channel,
        "village_id": final_village_id,
        "village": village_name,
        "language": analysis.language,
        "raw_text": text,
        "translated_text": analysis.translated_text,
        "category": category or analysis.category,
        "summary": analysis.summary,
        "urgency": analysis.urgency,
        "urgency_reason": analysis.urgency_reason,
        "sentiment": analysis.sentiment,
        "photo_observations": analysis.photo_observations,
        "had_photo": bool(image_b64),
        "submitted_by": submitted_by,
        "gps": gps,
    }
    _append_live(record)
    _notify_staff(f"New {record['category']} report from {village_name or 'unknown village'}: "
                  f"{record['summary'][:80]}", "/dashboard")
    if submitted_by:
        _notify(submitted_by, f"Your request was received and analysed: {record['summary'][:80]}", "/portal")
    return record


@app.post("/api/submissions")
def create_submission(body: SubmissionIn, request: Request, user: dict = Depends(require_login)):
    rate_limit("submit:" + user["user_id"], limit=10)
    if not body.text.strip() and not body.image_b64:
        raise HTTPException(status_code=400, detail="Empty submission")
    return _process(body.text.strip() or "(photo only)", body.channel,
                    body.image_b64, body.image_media_type,
                    body.village_id, body.category, user["user_id"], body.gps)


@app.post("/api/webhook/whatsapp")
def whatsapp_webhook(Body: str = Form(...), From: str = Form("unknown")):
    """Twilio-compatible webhook — WhatsApp messages flow through the same AI pipeline."""
    return _process(Body, "whatsapp", None, "image/jpeg", submitted_by=From)


# ---------------------------------------------------------------- problem lifecycle

class StatusIn(BaseModel):
    status: str


class ConfirmIn(BaseModel):
    solved: bool


def _find_submission(sid: str) -> dict:
    sub = next((s for s in _all_submissions() if s["id"] == sid), None)
    if not sub:
        raise HTTPException(status_code=404, detail="Submission not found")
    return sub


@app.post("/api/submissions/{sid}/status")
def staff_set_status(sid: str, body: StatusIn, user: dict = Depends(require_staff)):
    if body.status not in VALID_MP_STATUS:
        raise HTTPException(status_code=400, detail="Staff can set: in_progress, resolved")
    sub = _find_submission(sid)
    entry = _set_status(sid, body.status, user["user_id"])
    if sub.get("submitted_by"):
        msg = ("Your request was accepted and is being worked on"
               if body.status == "in_progress"
               else "The MP's office marked your request SOLVED — please verify it")
        _notify(sub["submitted_by"], f"{msg}: {sub['summary'][:70]}", "/portal")
    return {"id": sid, "status": body.status, "history": entry["history"]}


@app.post("/api/submissions/{sid}/confirm")
def citizen_confirm(sid: str, body: ConfirmIn, user: dict = Depends(require_login)):
    if user["role"] != "citizen":
        raise HTTPException(status_code=403, detail="Only citizens confirm resolutions")
    sub = _find_submission(sid)
    if sub.get("submitted_by") != user["user_id"]:
        raise HTTPException(status_code=403, detail="You can only confirm your own requests")
    if sub["status"] != "resolved":
        raise HTTPException(status_code=400, detail="MP has not marked this resolved yet")
    new_status = "confirmed" if body.solved else "reopened"
    entry = _set_status(sid, new_status, user["user_id"])
    verdict = "CONFIRMED solved" if body.solved else "REOPENED (not actually solved)"
    _notify_staff(f"Citizen {verdict}: {sub['summary'][:70]}", "/dashboard")
    return {"id": sid, "status": new_status, "history": entry["history"]}


@app.get("/api/my-submissions")
def my_submissions(user: dict = Depends(require_login)):
    subs = [s for s in _all_submissions() if s.get("submitted_by") == user["user_id"]]
    subs.sort(key=lambda s: s["timestamp"], reverse=True)
    return subs


# ---------------------------------------------------------------- dashboard data (staff)

@app.get("/api/submissions")
def list_submissions(user: dict = Depends(require_staff)):
    subs = _all_submissions()
    subs.sort(key=lambda s: s["timestamp"], reverse=True)
    return subs


@app.get("/api/dashboard")
def dashboard_data(user: dict = Depends(require_staff)):
    subs = _all_submissions()
    constituency = _read(DATA / "constituency.json", {})

    by_category: dict = {}
    by_village: dict = {}
    for s in subs:
        c = s.get("category", "other")
        by_category[c] = by_category.get(c, 0) + 1
        vid = s.get("village_id")
        if vid:
            v = by_village.setdefault(vid, {"count": 0, "urgency_sum": 0, "categories": {}})
            v["count"] += 1
            v["urgency_sum"] += s.get("urgency", 1)
            v["categories"][c] = v["categories"].get(c, 0) + 1

    hotspots = []
    for v in constituency["villages"]:
        d = by_village.get(v["id"])
        hotspots.append({
            "id": v["id"], "name": v["name"], "lat": v["lat"], "lng": v["lng"],
            "population": v["population"],
            "count": d["count"] if d else 0,
            "avg_urgency": round(d["urgency_sum"] / d["count"], 1) if d else 0,
            "top_category": max(d["categories"], key=d["categories"].get) if d else None,
        })

    return {
        "total": len(subs),
        "by_category": dict(sorted(by_category.items(), key=lambda kv: -kv[1])),
        "channels": _count(subs, "channel"),
        "languages": _count(subs, "language"),
        "hotspots": hotspots,
        "constituency": constituency["constituency"],
    }


def _count(items, field):
    out: dict = {}
    for s in items:
        k = s.get(field, "unknown")
        out[k] = out.get(k, 0) + 1
    return out


@app.get("/api/rankings")
def rankings(refresh: bool = False, user: dict = Depends(require_staff)):
    global _ranking_cache, _ranking_dirty
    if _ranking_cache is not None and not _ranking_dirty and not refresh:
        return _ranking_cache
    try:
        result = ai.rank_projects(_all_submissions())
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"AI ranking failed: {e}")
    _ranking_cache = json.loads(result.model_dump_json())
    _ranking_dirty = False
    return _ranking_cache


# ---------------------------------------------------------------- projects module

class ProjectUpdate(BaseModel):
    status: Optional[str] = None
    progress_pct: Optional[int] = None
    budget_utilized_lakh: Optional[float] = None


def _projects() -> list:
    base = _read(DATA / "projects.json", [])
    overrides = _read(PROJECT_STATUS_STORE, {})
    for p in base:
        if p["id"] in overrides:
            p.update(overrides[p["id"]])
    return base


@app.get("/api/projects")
def list_projects(user: dict = Depends(require_login)):
    return _projects()


@app.post("/api/projects/{pid}")
def update_project(pid: str, body: ProjectUpdate, user: dict = Depends(require_staff)):
    project = next((p for p in _projects() if p["id"] == pid), None)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if body.status and body.status not in PROJECT_STATUSES:
        raise HTTPException(status_code=400, detail=f"Status must be one of {PROJECT_STATUSES}")
    with _lock:
        overrides = _read(PROJECT_STATUS_STORE, {})
        o = overrides.get(pid, {})
        if body.status:
            o["status"] = body.status
            if body.status == "completed":
                o["progress_pct"] = 100
        if body.progress_pct is not None:
            o["progress_pct"] = max(0, min(100, body.progress_pct))
        if body.budget_utilized_lakh is not None:
            o["budget_utilized_lakh"] = body.budget_utilized_lakh
        o["updated_at"] = _now()
        o["updated_by"] = user["user_id"]
        overrides[pid] = o
        _write(PROJECT_STATUS_STORE, overrides)
    if body.status:
        _notify_staff(f"Project {pid} moved to {body.status}: {project['title'][:60]}", "/projects")
    updated = next(p for p in _projects() if p["id"] == pid)
    return updated


# ---------------------------------------------------------------- analytics

@app.get("/api/analytics")
def analytics(user: dict = Depends(require_staff)):
    subs = _all_submissions()
    projects = _projects()

    monthly: dict = {}
    for s in subs:
        m = (s.get("timestamp") or "")[:7]
        if m:
            monthly[m] = monthly.get(m, 0) + 1

    urgency_hist = {str(i): 0 for i in range(1, 6)}
    for s in subs:
        urgency_hist[str(s.get("urgency", 1))] += 1

    status_funnel = _count(subs, "status")
    confirmed = status_funnel.get("confirmed", 0)
    reopened = status_funnel.get("reopened", 0)
    satisfaction = round(confirmed / (confirmed + reopened) * 100) if (confirmed + reopened) else None

    top_villages = sorted(
        ((v, c) for v, c in _count(subs, "village").items() if v and v != "unknown"),
        key=lambda kv: -kv[1])[:8]

    proj_status = _count(projects, "status")
    total_budget = sum(p["est_cost_lakh"] for p in projects if p["status"] != "cancelled")
    utilized = sum(p.get("budget_utilized_lakh", 0) for p in projects)
    active = [p for p in projects if p["status"] != "cancelled"]
    completion_rate = round(
        sum(1 for p in active if p["status"] == "completed") / len(active) * 100) if active else 0

    return {
        "total": len(subs),
        "monthly": dict(sorted(monthly.items())),
        "by_category": dict(sorted(_count(subs, "category").items(), key=lambda kv: -kv[1])),
        "sentiment": _count(subs, "sentiment"),
        "urgency": urgency_hist,
        "status_funnel": status_funnel,
        "channels": _count(subs, "channel"),
        "languages": _count(subs, "language"),
        "top_villages": top_villages,
        "projects": {
            "by_status": proj_status,
            "total_budget_lakh": total_budget,
            "utilized_lakh": round(utilized, 1),
            "completion_rate_pct": completion_rate,
            "by_sector_budget": {p["sector"]: 0 for p in projects},
        },
        "citizen_satisfaction_pct": satisfaction,
    }


# ---------------------------------------------------------------- knowledge assistant (RAG-lite)

class AskIn(BaseModel):
    question: str


def _tokenize(t: str) -> set:
    return set(re.findall(r"[a-z0-9]{3,}", t.lower()))


def _retrieve(question: str, k: int = 3) -> list:
    docs = _read(DATA / "knowledge.json", [])
    q = _tokenize(question)
    scored = []
    for d in docs:
        toks = _tokenize(d["title"] + " " + d["text"])
        overlap = len(q & toks)
        title_bonus = 2 * len(q & _tokenize(d["title"]))
        scored.append((overlap + title_bonus, d))
    scored.sort(key=lambda x: -x[0])
    return [d for score, d in scored[:k] if score > 0] or [d for _, d in scored[:2]]


@app.post("/api/assistant")
def ask_assistant(body: AskIn, user: dict = Depends(require_login)):
    rate_limit("assist:" + user["user_id"], limit=15)
    q = body.question.strip()
    if not q:
        raise HTTPException(status_code=400, detail="Empty question")
    docs = _retrieve(q)
    try:
        result = ai.answer_question(q, docs)
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"AI assistant failed: {e}")
    by_id = {d["id"]: d for d in docs}
    citations = [{"id": i, "title": by_id[i]["title"], "source": by_id[i]["source"]}
                 for i in result.cited_doc_ids if i in by_id]
    if not citations:
        citations = [{"id": d["id"], "title": d["title"], "source": d["source"]} for d in docs]
    return {"answer": result.answer, "citations": citations}


# ---------------------------------------------------------------- global search

@app.get("/api/search")
def global_search(q: str = "", user: dict = Depends(require_staff)):
    q = q.strip()
    if len(q) < 2:
        return {"submissions": [], "projects": [], "villages": [], "documents": []}
    qt = _tokenize(q)
    ql = q.lower()

    def score(text: str) -> int:
        toks = _tokenize(text)
        s = len(qt & toks)
        if ql in text.lower():
            s += 3
        return s

    subs = sorted(
        ((score(f"{s['summary']} {s['translated_text']} {s.get('village','')} {s['category']}"), s)
         for s in _all_submissions()), key=lambda x: -x[0])
    projects = sorted(((score(f"{p['title']} {p['location']} {p['sector']} {p['status']}"), p)
                       for p in _projects()), key=lambda x: -x[0])
    villages = sorted(((score(f"{v['name']} {v['mandal']} {v.get('notes','')}"), v)
                       for v in _villages()), key=lambda x: -x[0])
    docs = sorted(((score(f"{d['title']} {d['text']}"), d)
                   for d in _read(DATA / "knowledge.json", [])), key=lambda x: -x[0])

    return {
        "submissions": [{"id": s["id"], "summary": s["summary"], "village_id": s.get("village_id"),
                         "village": s.get("village"), "category": s["category"], "status": s["status"]}
                        for sc, s in subs[:5] if sc > 0],
        "projects": [{"id": p["id"], "title": p["title"], "status": p["status"],
                      "location": p["location"]} for sc, p in projects[:4] if sc > 0],
        "villages": [{"id": v["id"], "name": v["name"], "mandal": v["mandal"]}
                     for sc, v in villages[:3] if sc > 0],
        "documents": [{"id": d["id"], "title": d["title"]} for sc, d in docs[:3] if sc > 0],
    }


# ---------------------------------------------------------------- admin

@app.get("/api/admin/users")
def admin_users(user: dict = Depends(require_admin)):
    return [auth.public_profile(u) for u in auth._load_users().values()]


@app.get("/api/admin/audit")
def admin_audit(user: dict = Depends(require_admin)):
    events = []
    for sid, entry in _status_map().items():
        for h in entry.get("history", []):
            events.append({"kind": "problem_status", "ref": sid, **h})
    for pid, o in _read(PROJECT_STATUS_STORE, {}).items():
        events.append({"kind": "project_update", "ref": pid,
                       "status": o.get("status"), "by": o.get("updated_by"),
                       "at": o.get("updated_at")})
    events.sort(key=lambda e: e.get("at") or "", reverse=True)
    return events[:50]


@app.get("/api/admin/export")
def admin_export(user: dict = Depends(require_admin)):
    return {
        "exported_at": _now(),
        "submissions": _all_submissions(),
        "projects": _projects(),
        "villages": _villages(),
        "notifications": _read(NOTIF_STORE, []),
    }


@app.post("/api/admin/reset_live")
def admin_reset_live(user: dict = Depends(require_admin)):
    global _ranking_dirty
    with _lock:
        live = _read(STORE, [])
        live_ids = {s["id"] for s in live}
        _write(STORE, [])
        statuses = {k: v for k, v in _status_map().items() if k not in live_ids}
        _write(STATUS_STORE, statuses)
        _write(NOTIF_STORE, [])
        _ranking_dirty = True
    return {"ok": True, "removed_submissions": len(live_ids)}


# ---------------------------------------------------------------- pages

PAGES = {
    "/": "landing.html",
    "/portal": "index.html",
    "/login": "login.html",
    "/dashboard": "dashboard.html",
    "/projects": "projects.html",
    "/analytics": "analytics.html",
    "/assistant": "assistant.html",
    "/admin": "admin.html",
}
for route, fname in PAGES.items():
    def _page(fname=fname):
        return FileResponse(BASE / "static" / fname)
    app.get(route)(_page)

app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")
