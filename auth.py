"""JanVoice AI — lightweight demo auth (roles: citizen | mp | officer | admin).

Demo-grade by design: salted SHA-256 password hashes in a JSON file, and
stateless HMAC-signed bearer tokens (survive restarts and work across
serverless instances). Swap for a real identity provider in production.
"""

import hashlib
import hmac
import json
import os
import secrets
import threading
from pathlib import Path
from typing import Optional

USERS_FILE = Path(__file__).parent / "data" / "users.json"
_lock = threading.Lock()
_SECRET = os.environ.get("AUTH_SECRET", "janvoice-demo-secret-2026")


def _hash(password: str, salt: str) -> str:
    return hashlib.sha256((salt + password).encode("utf-8")).hexdigest()


def _sign(user_id: str) -> str:
    return hmac.new(_SECRET.encode(), user_id.encode(), hashlib.sha256).hexdigest()[:32]


def _load_users() -> dict:
    if USERS_FILE.exists():
        return json.loads(USERS_FILE.read_text(encoding="utf-8"))
    return {}


def _save_users(users: dict) -> None:
    USERS_FILE.write_text(json.dumps(users, ensure_ascii=False, indent=1), encoding="utf-8")


def signup(user_id: str, password: str, role: str,
           name: str = "", village_id: Optional[str] = None,
           domain: str = "", area: str = "") -> dict:
    user_id = user_id.strip().lower()
    if not user_id or not password:
        raise ValueError("ID and password are required")
    if role not in ("citizen", "mp"):
        raise ValueError("Role must be citizen or mp")
    with _lock:
        users = _load_users()
        if user_id in users:
            raise ValueError("This ID is already registered — please log in")
        salt = secrets.token_hex(8)
        users[user_id] = {
            "user_id": user_id, "salt": salt, "hash": _hash(password, salt),
            "role": role, "name": name.strip() or user_id,
            "village_id": village_id,          # citizens
            "domain": domain.strip(),          # MPs: constituency / portfolio
            "area": area.strip(),              # MPs: area description
        }
        _save_users(users)
    return login(user_id, password)


def login(user_id: str, password: str) -> dict:
    user_id = user_id.strip().lower()
    users = _load_users()
    u = users.get(user_id)
    if not u or _hash(password, u["salt"]) != u["hash"]:
        raise ValueError("Invalid ID or password")
    token = f"{user_id}.{_sign(user_id)}"
    return {"token": token, **public_profile(u)}


def public_profile(u: dict) -> dict:
    return {k: u.get(k) for k in ("user_id", "role", "name", "village_id", "domain", "area")}


def user_for_token(token: Optional[str]) -> Optional[dict]:
    if not token or "." not in token:
        return None
    user_id, sig = token.rsplit(".", 1)
    if not hmac.compare_digest(sig, _sign(user_id)):
        return None
    return _load_users().get(user_id)


def ensure_demo_accounts() -> None:
    """Seed demo logins so the hackathon demo works out of the box."""
    with _lock:
        users = _load_users()
        changed = False
        if "citizen" not in users:
            salt = secrets.token_hex(8)
            users["citizen"] = {
                "user_id": "citizen", "salt": salt, "hash": _hash("demo123", salt),
                "role": "citizen", "name": "Demo Citizen", "village_id": "V03",
                "domain": "", "area": "",
            }
            changed = True
        if "mp" not in users:
            salt = secrets.token_hex(8)
            users["mp"] = {
                "user_id": "mp", "salt": salt, "hash": _hash("mp123", salt),
                "role": "mp", "name": "Hon. MP, Rampur",
                "village_id": None,
                "domain": "Rampur Lok Sabha Constituency",
                "area": "Rampur, Gudivada, Nandigama, Veerullapadu mandals",
            }
            changed = True
        if "officer" not in users:
            salt = secrets.token_hex(8)
            users["officer"] = {
                "user_id": "officer", "salt": salt, "hash": _hash("officer123", salt),
                "role": "officer", "name": "District Officer, Rampur",
                "village_id": None,
                "domain": "District Collectorate", "area": "Rampur district",
            }
            changed = True
        if "admin" not in users:
            salt = secrets.token_hex(8)
            users["admin"] = {
                "user_id": "admin", "salt": salt, "hash": _hash("admin123", salt),
                "role": "admin", "name": "Platform Administrator",
                "village_id": None, "domain": "", "area": "",
            }
            changed = True
        if changed:
            _save_users(users)
