"""
Robo Studio accounts: login with email + password, three roles.

  admin     everything, incl. users and System (updates, logs, restart)
  operator  runs robots, shows, missions, maps (robot actions still ask for the robot PIN)
  viewer    looks only - except STOP, which is always allowed

No mail server: the first admin is created on the setup page with the robot PIN
(~/.g1_teleop_pin, so only lab people can do it); after that the admin creates accounts.

Stored in data/users.json (never committed): scrypt password hashes, sha256 of session tokens.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time

_DATA = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "data"))
USERS_FILE = os.path.expanduser(os.getenv("ROBO_USERS_FILE", os.path.join(_DATA, "users.json")))

ROLES = ("admin", "operator", "viewer")
SESSION_HOURS = 12
MIN_PASSWORD = 8
MAX_FAILS, LOCK_S = 5, 60
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,}$")


class AuthError(Exception):
    """Wrong login / not allowed. str() is safe to show."""


def _hash(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${dk.hex()}"


def _verify(password: str, stored: str) -> bool:
    try:
        kind, salt, dk = stored.split("$")
        if kind != "scrypt":
            return False
        return hmac.compare_digest(_hash(password, bytes.fromhex(salt)), stored)
    except (ValueError, TypeError):
        return False


def _tok(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def public(u: dict) -> dict:
    return {k: u.get(k) for k in ("id", "email", "name", "role", "active", "created", "last_login")}


class Users:
    def __init__(self, path: str | None = None, clock=time.time):
        self.path = path or USERS_FILE
        self.clock = clock
        self._lock = threading.RLock()
        self._fails: dict[str, tuple[int, float]] = {}
        self.data = self._load()

    # ------------------------------------------------------------ storage
    def _load(self) -> dict:
        try:
            with open(self.path) as f:
                d = json.load(f)
            if isinstance(d, dict) and isinstance(d.get("users"), list):
                d.setdefault("sessions", {})
                return d
        except (OSError, ValueError):
            pass
        return {"users": [], "sessions": {}}

    def _save(self) -> None:
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.data, f, indent=1)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, self.path)

    # ------------------------------------------------------------ helpers
    @staticmethod
    def _email(email: str) -> str:
        e = str(email or "").strip().lower()
        if not EMAIL_RE.match(e):
            raise ValueError("Please enter a valid email address")
        return e

    @staticmethod
    def _password(pw: str) -> str:
        pw = str(pw or "")
        if len(pw) < MIN_PASSWORD:
            raise ValueError(f"Password needs at least {MIN_PASSWORD} characters")
        if len(pw) > 200:
            raise ValueError("Password too long")
        return pw

    @staticmethod
    def _name(name: str, email: str) -> str:
        return " ".join(str(name or "").split())[:60] or email.split("@")[0]

    def _find(self, email: str) -> dict | None:
        return next((u for u in self.data["users"] if u["email"] == email), None)

    def _by_id(self, uid: str) -> dict:
        u = next((u for u in self.data["users"] if u["id"] == uid), None)
        if not u:
            raise KeyError(uid)
        return u

    def _admins(self) -> int:
        return sum(1 for u in self.data["users"] if u["role"] == "admin" and u.get("active", True))

    # ------------------------------------------------------------ setup / users
    @property
    def setup_needed(self) -> bool:
        return not self.data["users"]

    def setup(self, email: str, name: str, password: str) -> dict:
        with self._lock:
            if not self.setup_needed:
                raise AuthError("Setup is already done - ask an admin for an account")
            return self._create(email, name, password, "admin")

    def _create(self, email, name, password, role) -> dict:
        email = self._email(email)
        if role not in ROLES:
            raise ValueError("role must be admin, operator or viewer")
        if self._find(email):
            raise ValueError("A user with this email already exists")
        u = {"id": secrets.token_hex(6), "email": email, "name": self._name(name, email), "role": role,
             "active": True, "pw": _hash(self._password(password)),
             "created": time.strftime("%Y-%m-%d %H:%M"), "last_login": None}
        self.data["users"].append(u)
        self._save()
        return public(u)

    def create(self, email: str, name: str, password: str, role: str) -> dict:
        with self._lock:
            return self._create(email, name, password, role)

    def list(self) -> list[dict]:
        with self._lock:
            return [public(u) for u in self.data["users"]]

    def update(self, uid: str, change: dict, by: dict) -> dict:
        with self._lock:
            u = self._by_id(uid)
            role = change.get("role")
            active = change.get("active")
            demote = (role is not None and role != "admin") or active is False
            if u["role"] == "admin" and demote and self._admins() <= 1:
                raise ValueError("This is the last admin - make someone else admin first")
            if uid == by.get("id") and demote:
                raise ValueError("You cannot remove your own admin rights")
            if role is not None:
                if role not in ROLES:
                    raise ValueError("role must be admin, operator or viewer")
                u["role"] = role
            if active is not None:
                u["active"] = bool(active)
            if change.get("name") is not None:
                u["name"] = self._name(change["name"], u["email"])
            if change.get("password"):
                u["pw"] = _hash(self._password(change["password"]))
            if demote or change.get("password"):
                self._drop_sessions(uid)            # takes effect at once
            self._save()
            return public(u)

    def delete(self, uid: str, by: dict) -> None:
        with self._lock:
            u = self._by_id(uid)
            if uid == by.get("id"):
                raise ValueError("You cannot delete your own account")
            if u["role"] == "admin" and self._admins() <= 1:
                raise ValueError("This is the last admin")
            self.data["users"].remove(u)
            self._drop_sessions(uid)
            self._save()

    def change_password(self, uid: str, old: str, new: str) -> None:
        with self._lock:
            u = self._by_id(uid)
            if not _verify(str(old or ""), u["pw"]):
                raise AuthError("Current password is wrong")
            u["pw"] = _hash(self._password(new))
            self._save()

    # ------------------------------------------------------------ sessions
    def _drop_sessions(self, uid: str) -> None:
        self.data["sessions"] = {k: s for k, s in self.data["sessions"].items() if s["uid"] != uid}

    def login(self, email: str, password: str) -> tuple[str, dict]:
        key = str(email or "").strip().lower()
        now = self.clock()
        with self._lock:
            n, until = self._fails.get(key, (0, 0.0))
            if now < until:
                raise AuthError(f"Too many wrong attempts - wait {int(until - now)} s")
            u = self._find(key)
            ok = _verify(str(password or ""), u["pw"]) if u else _verify("x", _hash("y"))   # same time either way
            if not ok or not u.get("active", True):
                n += 1
                self._fails[key] = (0, now + LOCK_S) if n >= MAX_FAILS else (n, 0.0)
                raise AuthError("Email or password is wrong" if ok is False or not u else "This account is disabled")
            self._fails.pop(key, None)
            token = secrets.token_urlsafe(32)
            self.data["sessions"] = {k: s for k, s in self.data["sessions"].items() if s["exp"] > now}
            self.data["sessions"][_tok(token)] = {"uid": u["id"], "exp": now + SESSION_HOURS * 3600}
            u["last_login"] = time.strftime("%Y-%m-%d %H:%M")
            self._save()
            return token, public(u)

    def user_for(self, token: str | None) -> dict | None:
        if not token:
            return None
        with self._lock:
            s = self.data["sessions"].get(_tok(token))
            if not s or s["exp"] <= self.clock():
                return None
            try:
                u = self._by_id(s["uid"])
            except KeyError:
                return None
            return public(u) if u.get("active", True) else None

    def logout(self, token: str) -> None:
        with self._lock:
            if self.data["sessions"].pop(_tok(token), None) is not None:
                self._save()


# ---------------------------------------------------------------- access rules (used by the middleware)
ADMIN_ONLY = ("/api/system/", "/api/auth/users")
OPEN_FOR_ALL = ("/api/auth/",)


def allowed(role: str | None, method: str, path: str) -> tuple[bool, str]:
    """role None = request without a login (G1 Remote app, scripts): unchanged behaviour, robot PIN applies,
    except the admin-only areas. Viewer: read only + STOP. Operator: all but admin areas."""
    admin_area = path.startswith(ADMIN_ONLY) or path == "/api/system"
    if admin_area and role != "admin":
        return False, "Admins only (Robo Studio -> log in as admin)"
    if role is None or role in ("admin", "operator"):
        return True, ""
    if role == "viewer":
        if method in ("GET", "HEAD", "OPTIONS") or path.startswith(OPEN_FOR_ALL):
            return True, ""
        last = path.rstrip("/").rsplit("/", 1)[-1]
        if "stop" in last:                                  # stop / stop-all / estop: always allowed
            return True, ""
        return False, "Viewers can only look - ask an admin for operator rights"
    return False, "unknown role"


_users: Users | None = None


def get() -> Users:
    global _users
    if _users is None:
        _users = Users()
    return _users
