import json, os, sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services import users_service as us


@pytest.fixture
def u(tmp_path):
    t = {"now": 1000.0}
    x = us.Users(str(tmp_path / "users.json"), clock=lambda: t["now"])
    x.t = t
    return x


def test_setup_once_then_login(u, tmp_path):
    assert u.setup_needed
    admin = u.setup("Boss@HS-Furtwangen.de", "Mohamed", "longpassword")
    assert admin["role"] == "admin" and admin["email"] == "boss@hs-furtwangen.de"
    assert not u.setup_needed
    with pytest.raises(us.AuthError):
        u.setup("x@y.de", "", "longpassword")
    tok, me = u.login("boss@hs-furtwangen.de ", "longpassword")
    assert u.user_for(tok)["id"] == me["id"] and u.user_for("nope") is None
    raw = (tmp_path / "users.json").read_text()
    assert "longpassword" not in raw and tok not in raw            # only hashes on disk
    assert oct(os.stat(tmp_path / "users.json").st_mode)[-3:] == "600"


def test_validation(u):
    with pytest.raises(ValueError):
        u.setup("not-an-email", "", "longpassword")
    with pytest.raises(ValueError):
        u.setup("a@b.de", "", "short")
    u.setup("a@b.de", "", "longpassword")
    with pytest.raises(ValueError):
        u.create("A@b.de", "", "longpassword", "operator")           # duplicate
    with pytest.raises(ValueError):
        u.create("c@b.de", "", "longpassword", "god")


def test_lockout_and_expiry(u):
    u.setup("a@b.de", "", "longpassword")
    for _ in range(5):
        with pytest.raises(us.AuthError, match="wrong"):
            u.login("a@b.de", "bad")
    with pytest.raises(us.AuthError, match="wait"):
        u.login("a@b.de", "longpassword")
    u.t["now"] += 61
    tok, _ = u.login("a@b.de", "longpassword")
    u.t["now"] += us.SESSION_HOURS * 3600 + 1
    assert u.user_for(tok) is None


def test_admin_rules(u):
    a = u.setup("a@b.de", "", "longpassword")
    op = u.create("op@b.de", "Op", "longpassword", "operator")
    tok, _ = u.login("op@b.de", "longpassword")
    with pytest.raises(ValueError, match="last admin"):
        u.update(a["id"], {"role": "viewer"}, by={"id": "someone"})
    with pytest.raises(ValueError):
        u.delete(a["id"], by=a)
    u.update(op["id"], {"role": "viewer"}, by=a)
    assert u.user_for(tok) is None                                   # demoted -> logged out at once
    u.update(op["id"], {"active": False}, by=a)
    with pytest.raises(us.AuthError, match="disabled"):
        u.login("op@b.de", "longpassword")
    u.update(op["id"], {"active": True, "password": "newpassword1"}, by=a)
    u.login("op@b.de", "newpassword1")
    u.delete(op["id"], by=a)
    assert [x["email"] for x in u.list()] == ["a@b.de"]


def test_change_password(u):
    a = u.setup("a@b.de", "", "longpassword")
    with pytest.raises(us.AuthError):
        u.change_password(a["id"], "wrong", "anotherpass")
    u.change_password(a["id"], "longpassword", "anotherpass")
    u.login("a@b.de", "anotherpass")


@pytest.mark.parametrize("role,method,path,ok", [
    (None, "POST", "/api/robots/a1/move", True),          # app without login: unchanged (PIN applies)
    (None, "GET", "/api/system/logs", False),             # admin area needs an admin login
    (None, "POST", "/api/auth/login", True),
    ("viewer", "GET", "/api/map/info", True),
    ("viewer", "PUT", "/api/map/nogo", False),
    ("viewer", "POST", "/api/robots/stop-all", True),     # stopping is always allowed
    ("viewer", "POST", "/api/shows/stop", True),
    ("viewer", "POST", "/api/autonomy/stop", True),
    ("viewer", "POST", "/api/auth/logout", True),
    ("operator", "POST", "/api/shows/patrol/start", True),
    ("operator", "POST", "/api/system/update/install", False),
    ("operator", "GET", "/api/auth/users", False),
    ("admin", "POST", "/api/system/restart-backend", True),
])
def test_access_rules(role, method, path, ok):
    assert us.allowed(role, method, path)[0] is ok
