"""Command Center's local web server. The touchscreen runs Chromium full screen on http://localhost:8080.

Run:  uv run python -m skywave_center.server   (from apps/center)
Demo: SKYWAVE_DEMO=1 SKYWAVE_NOW=2026-11-28T18:00:00-06:00 uv run python -m skywave_center.server
"""
from __future__ import annotations

import copy
import json
import os
import threading
import traceback
from dataclasses import asdict
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from . import clock, feeds, play, setup, unlock
from .config import Settings
from .missions import MANIFESTS, m01_sky

UI = Path(__file__).resolve().parents[1] / "ui"
DEMO_SETTINGS = Path(__file__).resolve().parents[2] / "demo-data" / "settings.json"


DEMO_ZCTA = DEMO_SETTINGS.parent / "zcta.txt"
_demo: dict = {"settings": None}        # demo mode keeps changes in memory, so a demo run never leaves state behind
_settings_lock = threading.Lock()       # guards the demo copy itself, briefly
_write_lock = threading.Lock()          # one change at a time: read, change, save, with nothing in between


def settings() -> Settings:
    if not feeds.demo():
        return Settings.load()
    with _settings_lock:
        if _demo["settings"] is None:
            _demo["settings"] = Settings.load(DEMO_SETTINGS)
        return copy.deepcopy(_demo["settings"])


def save_settings(s: Settings) -> None:
    if feeds.demo():
        _demo["settings"] = copy.deepcopy(s)
    else:
        s.save()


def demo_reset(configured: bool = True) -> None:
    """Demo only: back to the recorded demo day, or to a Command Center nobody has set up yet."""
    with _settings_lock:
        _demo["settings"] = Settings.load(DEMO_SETTINGS) if configured else Settings()
    m01_sky.SILENCED["by"] = None
    play.reset()
    with _cache_lock:
        _cache.clear()


LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
CACHED = {"/api/sky", "/api/calendar", "/api/gear"}      # the alarm is cheap and changes the moment it's silenced
_cache: dict[tuple, object] = {}
_locks = {p: threading.Lock() for p in CACHED}       # one screen's slow feed never holds up another screen
_cache_lock = threading.Lock()                       # guards the shared dict itself, briefly


def screen(path: str, s: Settings, now) -> object:
    """A screen's answer, worked out at most once a minute. The sky doesn't change faster than the screen updates."""
    if path not in CACHED:
        return ROUTES[path](s, now)
    key = (path, now.replace(second=0, microsecond=0).isoformat(), json.dumps(asdict(s), sort_keys=True))
    with _locks[path]:                                   # one request does the work; the rest wait and reuse it
        with _cache_lock:
            if key in _cache:
                return _cache[key]
        value = ROUTES[path](s, now)
        with _cache_lock:
            for k in [k for k in _cache if k[0] == path]:
                del _cache[k]
            _cache[key] = value
        return value

PLAY = {     # what a kid (or grown-up) does on the level, logbook and grown-up screens
    "/api/log": play.log_form,
    "/api/saw": lambda s, now, body: play.saw(s, now, body.get("what") if isinstance(body, dict) else None),
    "/api/news/seen": lambda s, now, body: play.news_seen(now, body),
    "/api/grownup": play.grownup,
    "/api/unlock": lambda s, now, body: unlock.enter(play.kit(), play.log(), now, body.get("code") if isinstance(body, dict) else None),
    "/api/ready": lambda s, now, body: unlock.ready(play.kit(), play.log(), now, body.get("mission") if isinstance(body, dict) else None,
                                                    bool(body.get("anyway")) if isinstance(body, dict) else False),
}

ROUTES = {
    "/api/sky": m01_sky.sky_screen,
    "/api/calendar": m01_sky.calendar_screen,
    "/api/gear": m01_sky.gear_screen,
    "/api/alarm": m01_sky.alarm_screen,
}


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(UI), **kw)

    def handle(self):
        """A screen that closes or reloads mid-answer isn't an error worth a traceback in the Pi's log."""
        try:
            super().handle()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def send_header(self, keyword, value):
        if keyword.lower() == "cache-control":
            self._cache_said = True
        super().send_header(keyword, value)

    def end_headers(self):
        """The screen's own files (page, script, styles) say "check for a newer one each time": after a software
        update the kiosk must never keep running yesterday's screen. An unchanged file is a quick 304."""
        if not getattr(self, "_cache_said", False):
            self.send_header("Cache-Control", "no-cache")
        self._cache_said = False
        super().end_headers()

    def log_message(self, fmt, *args):
        if os.environ.get("SKYWAVE_LOG"):
            super().log_message(fmt, *args)

    def _json(self, code: int, body) -> None:
        data = json.dumps(body, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass                                       # the screen went away before the answer arrived

    def _local_only(self) -> bool:
        """Only the touchscreen on this Pi may talk to the app.

        The Host check stops a web page from using DNS tricks to read the family's location; the Origin
        check stops a page open in the Pi's browser from silencing the alarm.
        """
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
        if host not in LOCAL_HOSTS:
            self._json(403, {"error": "local only"})
            return False
        origin = self.headers.get("Origin")
        if self.command == "POST" and origin and urlparse(origin).netloc.lower() != (self.headers.get("Host") or "").lower():
            # same host and port as this page; another app on another localhost port doesn't count
            self._json(403, {"error": "local only"})
            return False
        return True

    def do_GET(self):
        if not self._local_only():
            return
        path = urlparse(self.path).path
        if path == "/api/status":
            s = settings()
            return self._json(200, {"ok": True, "demo": feeds.demo(), "now": clock.now().isoformat(),
                                    "configured": s.lat is not None, "timezone": s.timezone,
                                    "missions": [m["mission"] for m in MANIFESTS],
                                    "activation": {str(n): v for n, v in unlock.states(play.kit(), play.log().events()).items()},
                                    "names": [play.kit()["missions"][n]["name"] for n in sorted(play.kit()["missions"])]})
        if path == "/api/settings":
            return self._json(200, setup.public_form(settings()))
        if path == "/api/progress":
            s = settings()
            if s.lat is None:
                return self._json(409, {"error": "setup needed"})
            try:
                now = clock.now()
                play.note_online(now, s)
                return self._json(200, play.progress_screen(s, now))
            except Exception as e:
                traceback.print_exc()
                return self._json(500, {"error": str(e)})
        if path in ROUTES:
            s = settings()
            if s.lat is None:
                return self._json(409, {"error": "setup needed", "detail": "A grown-up enters the ZIP code first."})
            try:
                return self._json(200, screen(path, s, clock.now()))
            except Exception as e:
                traceback.print_exc()
                return self._json(500, {"error": str(e)})
        return super().do_GET()

    def do_HEAD(self):
        if self._local_only():
            super().do_HEAD()

    MAX_BODY = 64 * 1024

    def _body(self):
        """The JSON a screen sent, or None. Only JSON is accepted, so a plain web form can't post here."""
        if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
            return None
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return None
        if not 0 < n <= self.MAX_BODY:
            return None
        try:
            return json.loads(self.rfile.read(n))
        except ValueError:
            return None

    def do_POST(self):
        if not self._local_only():
            return
        path = urlparse(self.path).path
        if path == "/api/alarm/silence":
            with _write_lock:                        # never in between a settings change and its silence reset
                s, now = settings(), clock.now()
                ringing = m01_sky.alarm_screen(s, now)["mode"] == "ring"     # the level 1 task: silenced *when it rings*
                out = m01_sky.silence_alarm(s, now)
                if ringing:
                    play.device(now, "alarm-silenced")
            return self._json(200, out)
        if path in PLAY:
            body = self._body()
            if body is None:
                return self._json(400, {"error": "Send JSON."})
            try:
                with _write_lock:                    # settings read inside the lock: a PIN just changed is the PIN
                    s = settings()
                    if s.lat is None:
                        return self._json(409, {"error": "setup needed"})
                    code, out = PLAY[path](s, clock.now(), body)
            except Exception as e:
                traceback.print_exc()
                return self._json(500, {"error": str(e)})
            return self._json(code, out)
        if path == "/api/demo/reset" and feeds.demo():
            body = self._body() or {}
            demo_reset(configured=body.get("configured", True) is not False)
            return self._json(200, {"ok": True})
        if path in ("/api/setup", "/api/alarm/settings"):
            body = self._body()
            if body is None:
                return self._json(400, {"error": "Send JSON."})
            try:
                with _write_lock:
                    s = settings()
                    if path == "/api/setup":
                        new = setup.apply_setup(s, body, DEMO_ZCTA if feeds.demo() else None, play.guard(), play.wall())
                    else:
                        new = setup.apply_alarm(s, body)
                    save_settings(new)
                    if path == "/api/alarm/settings":
                        # An alarm moved to a new time (or removed, or a new one in its slot) starts unsilenced. One
                        # just silenced and then given a new sound, more days, or switched off and on stays quiet.
                        before, after = {a.id: a.time for a in s.alarms}, {a.id: a.time for a in new.alarms}
                        changed = {i for i in before.keys() | after.keys() if before.get(i) != after.get(i)}
                        sent = body.get("alarms") if isinstance(body.get("alarms"), list) else None
                        if sent is not None:          # a new alarm in a freed slot is new, even at the same time
                            changed |= set(after) - {x.get("id") for x in sent if isinstance(x, dict)}
                        if changed:
                            m01_sky.clear_silence(changed)
                        play.device(clock.now(), "alarm-saved")
            except setup.SetupError as e:
                return self._json(400, {"error": str(e)})
            if path == "/api/setup":
                return self._json(200, setup.form(new))
            return self._json(200, m01_sky.alarm_screen(new, clock.now()) | {"alarms": setup.form(new)["alarms"]})   # with new ids
        return self._json(404, {"error": "not found"})


def main():
    port = int(os.environ.get("SKYWAVE_PORT", "8080"))
    print(f"Command Center on http://localhost:{port}  demo={feeds.demo()}")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
