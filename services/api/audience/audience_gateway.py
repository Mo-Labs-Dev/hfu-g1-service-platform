#!/usr/bin/env python3
"""
Audience gateway (Thor, 127.0.0.1:8030) - the ONLY thing the secure online link (Cloudflare quick tunnel) reaches.

It serves the audience page and passes exactly three requests on to Robo Studio's backend:
  GET  /visit                       the page
  GET  /api/study/visit/state       what the phone may see (no participant ID, scenario, level or scripts)
  POST /api/study/visit/ask         a visitor question (only in the question window, only for the current tour)
  POST /api/study/visit/survey_done
Everything else (robot control, settings, logs, other APIs) answers 404 - it never reaches the backend.
Standard library only. Information / convenience - not a safety function.
"""
import json
import os
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn

HOST = os.environ.get("AUDIENCE_HOST", "127.0.0.1")       # only the tunnel on this machine talks to us
PORT = int(os.environ.get("AUDIENCE_PORT", "8030"))
BACKEND = os.environ.get("AUDIENCE_BACKEND", "http://127.0.0.1:8000")
PAGE = os.environ.get("AUDIENCE_PAGE", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                                    "app", "static", "visit.html"))
MAX_BODY = 4096
RATE_WINDOW_S, RATE_MAX = 10.0, 40           # per visitor IP: a phone polls ~7 times / 10 s

ALLOWED = {("GET", "/visit"), ("GET", "/api/study/visit/state"),
           ("POST", "/api/study/visit/ask"), ("POST", "/api/study/visit/survey_done"),
           ("POST", "/api/study/visit/voice"),
           # permanent visitor page ("Talk to G1")
           ("GET", "/lab"), ("GET", "/api/lab/visit/state"), ("POST", "/api/lab/visit/ask"),
           ("POST", "/api/lab/visit/voice"), ("POST", "/api/lab/visit/gesture"), ("POST", "/api/lab/visit/feedback"),
           # "Where are we?" - plain floor plan + positions (no 3D scan)
           ("GET", "/api/lab/visit/where"), ("GET", "/api/lab/visit/map.png"),
           ("GET", "/api/study/visit/where"), ("GET", "/api/study/visit/map.png")}
GET_PREFIXES = ("/api/lab/visit/photo/",)      # place photos (jpg)
VOICE_PATHS = ("/api/study/visit/voice", "/api/lab/visit/voice")
LAB_PAGE = os.environ.get("LAB_PAGE", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                                    "app", "static", "lab.html"))
MAX_VOICE = 2_000_000                         # ~1 min of phone audio; G1 stops recording after 12 s
VOICE_TYPES = ("audio/webm", "audio/mp4", "audio/ogg", "audio/aac", "audio/mpeg", "audio/wav", "audio/x-m4a")
SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Permissions-Policy": "microphone=(self), camera=(), geolocation=()",
    "Content-Security-Policy": ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                                "connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'"),
}


def allowed(method: str, path: str) -> bool:
    """Only the audience pages and their data paths - never anything else of the robot's API."""
    p = path.split("?", 1)[0]
    if method == "GET" and any(p.startswith(x) and p.endswith(".jpg") and ".." not in p and p.count("/") == 5
                               for x in GET_PREFIXES):
        return True
    return (method, p) in ALLOWED


class RateLimiter:
    def __init__(self, window=RATE_WINDOW_S, limit=RATE_MAX, clock=time.monotonic):
        self.window, self.limit, self.clock = window, limit, clock
        self.hits = {}
        self.lock = threading.Lock()

    def ok(self, key: str) -> bool:
        now = self.clock()
        with self.lock:
            h = [t for t in self.hits.get(key, []) if now - t < self.window]
            if len(h) >= self.limit:
                self.hits[key] = h
                return False
            h.append(now)
            self.hits[key] = h
            if len(self.hits) > 5000:                 # forget old visitors
                self.hits = {k: v for k, v in self.hits.items() if v and now - v[-1] < self.window}
            return True


LIMIT = RateLimiter()
SHARED_LIMIT = RateLimiter(limit=400)            # many phones behind one proxy address


class Handler(BaseHTTPRequestHandler):
    server_version = "G1Audience"
    sys_version = ""

    def log_message(self, fmt, *args):
        pass

    def visitor_ip(self) -> str:
        """Cloudflare: CF-Connecting-IP. Tailscale Funnel: X-Forwarded-For (if sent). Else the proxy itself."""
        ip = self.headers.get("CF-Connecting-IP") or ""
        if not ip and self.headers.get("X-Forwarded-For"):
            ip = self.headers["X-Forwarded-For"].split(",")[0]
        return (ip or self.client_address[0] or "?").strip()[:64]

    def send(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in SECURITY_HEADERS.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def deny(self, code=404, text="not found"):
        self.send(code, json.dumps({"detail": text}).encode(), "application/json")

    def handle_any(self, method: str):
        if not allowed(method, self.path):
            return self.deny()
        ip = self.visitor_ip()
        shared = ip in ("127.0.0.1", "::1")          # proxy without the phone's address: all phones share it
        if not (SHARED_LIMIT if shared else LIMIT).ok(ip):
            return self.deny(429, "Too many requests - please wait a moment.")
        path = self.path.split("?", 1)[0]
        if path in ("/visit", "/lab"):
            try:
                with open(PAGE if path == "/visit" else LAB_PAGE, "rb") as f:
                    return self.send(200, f.read(), "text/html; charset=utf-8")
            except OSError:
                return self.deny(503, "page not available")
        body, ctype = None, "application/json"
        if method == "POST" and path in VOICE_PATHS:    # a spoken question: raw audio, not JSON
            ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if ctype not in VOICE_TYPES:
                return self.deny(415, "unsupported recording format")
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0 or n > MAX_VOICE:
                return self.deny(413, "recording too long")
            body = self.rfile.read(n)
        elif method == "POST":
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                return self.deny(413, "too long")
            body = self.rfile.read(n) if n else b"{}"
            try:
                json.loads(body.decode("utf-8"))
            except ValueError:
                return self.deny(400, "bad request")
        req = urllib.request.Request(BACKEND + self.path, data=body, method=method,
                                     headers={"Content-Type": ctype, "X-Visitor-IP": self.visitor_ip()})
        try:
            with urllib.request.urlopen(req, timeout=70) as r:
                ct = ("image/jpeg" if path.endswith(".jpg") else "image/png" if path.endswith(".png")
                      else "application/json")
                return self.send(r.status, r.read(), ct)
        except urllib.error.HTTPError as e:
            return self.send(e.code, e.read() or b"{}", "application/json")
        except Exception:
            return self.deny(503, "G1 Studio is not reachable right now.")

    def do_GET(self):
        self.handle_any("GET")

    def do_POST(self):
        self.handle_any("POST")

    def do_HEAD(self):
        self.handle_any("GET")

    def do_PUT(self):
        self.deny()

    do_DELETE = do_PATCH = do_OPTIONS = do_PUT


class Server(ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


if __name__ == "__main__":
    print("audience gateway on %s:%d -> %s (page %s)" % (HOST, PORT, BACKEND, PAGE), flush=True)
    Server((HOST, PORT), Handler).serve_forever()
