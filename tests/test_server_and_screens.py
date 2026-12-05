"""The local web server and the Mission 1 screens, including what happens when feeds are down."""
import http.client
import json
import socket
import threading
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer
from zoneinfo import ZoneInfo

import pytest

from skywave_center import feeds, server
from skywave_center.config import Settings
from skywave_center.missions import m01_sky

CHI = ZoneInfo("America/Chicago")


@pytest.fixture
def srv(monkeypatch):
    m01_sky.SILENCED["by"] = None
    server._cache.clear()
    s = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s.server_address
    s.shutdown()
    s.server_close()
    m01_sky.SILENCED["by"] = None


def request(addr, method, path, body=None, headers=None):
    c = http.client.HTTPConnection(*addr, timeout=60)
    c.request(method, path, body=body, headers=headers or {})
    r = c.getresponse()
    data = r.read()
    c.close()
    return r.status, r.getheader("Content-Type") or "", data


def raw(addr, line):
    with socket.create_connection(addr, timeout=10) as s:
        s.sendall(line.encode() + f"\r\nHost: 127.0.0.1:{addr[1]}\r\nConnection: close\r\n\r\n".encode())
        data = b""
        while chunk := s.recv(65536):
            data += chunk
    return data


def test_status(srv):
    code, ctype, body = request(srv, "GET", "/api/status")
    s = json.loads(body)
    assert code == 200 and "json" in ctype
    assert s["demo"] and s["configured"] and s["timezone"] == "America/Chicago" and s["missions"] == [1]
    assert datetime.fromisoformat(s["now"]) == datetime.fromisoformat(open(feeds.DEMO_DIR / "now.txt").read().strip())


@pytest.mark.parametrize("path", m01_sky.MANIFEST["api"])
def test_every_api_answers_json_and_is_not_cached(srv, path):
    c = http.client.HTTPConnection(*srv, timeout=60)
    c.request("GET", path + "?x=1")
    r = c.getresponse()
    assert r.status == 200 and r.getheader("Cache-Control") == "no-store"
    assert json.loads(r.read())


def test_static_ui_served(srv):
    for path in ("/", "/index.html", "/app.js", "/style.css"):
        code, _, body = request(srv, "GET", path)
        assert code == 200 and body


@pytest.mark.parametrize("line", [
    "GET /../pyproject.toml HTTP/1.1", "GET /../../apps/demo-data/settings.json HTTP/1.1",
    "GET /%2e%2e/%2e%2e/pyproject.toml HTTP/1.1", "GET /..%2f..%2fpyproject.toml HTTP/1.1",
    "GET //etc/passwd HTTP/1.1", "GET /../skywave_center/config.py HTTP/1.1",
])
def test_no_files_outside_the_ui_folder(srv, line):
    assert raw(srv, "GET /app.js HTTP/1.1").startswith(b"HTTP/1.0 200")       # the request really reaches file serving
    data = raw(srv, line)
    assert b"[project]" not in data and b"root:" not in data and b"DATA_DIR" not in data and b'"zip"' not in data


def test_unknown_paths(srv):
    assert request(srv, "GET", "/api/nope")[0] == 404
    assert request(srv, "POST", "/api/nope")[0] == 404
    assert request(srv, "GET", "/nope.html")[0] == 404


def test_server_listens_on_localhost_only():
    import inspect
    assert '("127.0.0.1", port)' in inspect.getsource(server.main)


def test_setup_needed_returns_409(srv, monkeypatch):
    monkeypatch.setattr(server, "settings", lambda: Settings())
    code, _, body = request(srv, "GET", "/api/sky")
    assert code == 409 and json.loads(body)["error"] == "setup needed"
    assert json.loads(request(srv, "GET", "/api/status")[2])["configured"] is False


def test_screen_error_returns_json_500(srv, monkeypatch, capsys):
    def boom(s, now):
        raise RuntimeError("broken feed")
    monkeypatch.setitem(server.ROUTES, "/api/gear", boom)
    code, ctype, body = request(srv, "GET", "/api/gear")
    assert code == 500 and "json" in ctype and json.loads(body)["error"]


def test_silence_then_alarm_stays_quiet_today(srv, monkeypatch):
    monkeypatch.setenv("SKYWAVE_NOW", "2026-11-30T07:05:00-06:00")      # Monday, 5 minutes into a 07:00 alarm
    assert json.loads(request(srv, "GET", "/api/alarm")[2])["mode"] == "ring"
    code, _, body = request(srv, "POST", "/api/alarm/silence", body=b"")
    assert code == 200 and json.loads(body)["mode"] == "night"
    assert json.loads(request(srv, "GET", "/api/alarm")[2])["mode"] == "night"
    monkeypatch.setenv("SKYWAVE_NOW", "2026-12-01T07:05:00-06:00")
    assert json.loads(request(srv, "GET", "/api/alarm")[2])["mode"] == "ring"


def test_silence_with_a_body_still_works(srv):
    code, _, _ = request(srv, "POST", "/api/alarm/silence", body=b'{"x":1}', headers={"Content-Type": "application/json"})
    assert code == 200


# ---------- screens with feeds down ----------

@pytest.fixture
def s():
    return server.settings()


@pytest.fixture
def offline(monkeypatch):
    monkeypatch.setattr(feeds, "fetch", lambda *a, **k: None)
    monkeypatch.setattr(feeds, "hourly_forecast", lambda lat, lon: None)


def test_sky_screen_with_every_feed_down(s, offline):
    now = datetime(2026, 11, 28, 18, 30, tzinfo=CHI)
    out = m01_sky.sky_screen(s, now)
    assert out["iss"] == [] and out["launches"] == [] and out["apod"] is None
    assert out["sun_activity"] == {"kp": None, "aurora": None}
    assert out["tonight"] == {"at": "8 PM", "sky": None, "temp_f": None, "gear": []}
    assert len(out["moon"]["row"]) == 5 and out["planets"]          # sky math keeps working offline
    json.dumps(out, default=str)


def test_calendar_and_gear_with_feeds_down(s, offline):
    now = datetime(2026, 11, 28, 18, 30, tzinfo=CHI)
    assert len(m01_sky.calendar_screen(s, now)["days"]) == 35
    assert m01_sky.gear_screen(s, now)["items"] == []


def test_gear_screen_switches_to_tomorrow_after_4pm(s):
    assert m01_sky.gear_screen(s, datetime(2026, 11, 28, 15, 59, tzinfo=CHI))["for"] == "2026-11-28"
    assert m01_sky.gear_screen(s, datetime(2026, 11, 28, 16, 0, tzinfo=CHI))["for"] == "2026-11-29"


def test_gear_screen_on_the_last_day_of_the_month(s, monkeypatch):
    monkeypatch.setattr(feeds, "hourly_forecast", lambda lat, lon: [])
    assert m01_sky.gear_screen(s, datetime(2026, 11, 30, 20, 0, tzinfo=CHI))["for"] == "2026-12-01"
    assert m01_sky.gear_screen(s, datetime(2026, 12, 31, 20, 0, tzinfo=CHI))["for"] == "2027-01-01"


def test_gear_screen_uses_local_time_from_utc_input(s, monkeypatch):
    monkeypatch.setattr(feeds, "hourly_forecast", lambda lat, lon: [])
    # 21:00 UTC is 3 PM in Kansas City: today's gear, not tomorrow's
    assert m01_sky.gear_screen(s, datetime(2026, 11, 28, 21, 0, tzinfo=ZoneInfo("UTC")))["for"] == "2026-11-28"


def test_tonight_uses_the_local_evening(s):
    out = m01_sky.sky_screen(s, datetime(2026, 11, 29, 0, 30, tzinfo=ZoneInfo("UTC")))     # 6:30 PM local
    assert out["tonight"]["temp_f"] is not None


@pytest.mark.parametrize("words,short", [
    ("Sunny", "Clear"), ("Mostly Clear", "Clear"), ("Partly Cloudy", "Some clouds"), ("Mostly Cloudy", "Cloudy"),
    ("Cloudy", "Cloudy"), ("Slight Chance Light Rain", "Rain?"), ("Rain Likely", "Rain"), ("Chance Snow Showers", "Snow?"),
    ("Chance Showers And Thunderstorms", "Storms?"), ("Patchy Fog", "Fog"), ("Areas Of Drizzle", "Drizzle"),
    ("Haze", "Haze"), ("", "--"), ("   ", "--"),
])
def test_short_sky_words(words, short):
    assert m01_sky.short_sky(words) == short


def test_launch_events_group_by_local_day(monkeypatch):
    monkeypatch.setattr(feeds, "launches", lambda: [
        {"name": "late", "net": "2026-12-02T03:00:00Z", "where": "x", "country": "US", "status": "Go"},   # Dec 1, 9 PM CST
        {"name": "past", "net": "2026-11-20T15:00:00Z", "where": "x", "country": "US", "status": "Go"},
        {"name": "none", "net": None, "where": "x", "country": "US", "status": "TBD"},
    ])
    p = m01_sky.place(server.settings())
    upcoming, by_day = m01_sky._launch_events(datetime(2026, 11, 28, 18, tzinfo=CHI), p)
    assert [l["name"] for l in upcoming] == ["late"] and upcoming[0]["local"] == "2026-12-01T21:00-06:00"
    assert by_day == {"2026-12-01": ["rocket"], "2026-11-20": ["rocket"]}


def test_launch_with_bad_date_does_not_break_the_screen(s, monkeypatch):
    monkeypatch.setattr(feeds, "launches", lambda: [{"name": "x", "net": "TBD", "where": "x", "country": "US", "status": "TBD"}])
    out = m01_sky.sky_screen(s, datetime(2026, 11, 28, 18, 30, tzinfo=CHI))
    assert out["launches"] == []


def test_sky_screen_shape(s):
    out = m01_sky.sky_screen(s, datetime(2026, 11, 28, 18, 30, tzinfo=CHI))
    assert set(out) == {"place", "moon", "sun", "planets", "meteors", "iss", "launches", "apod", "sun_activity", "tonight"}
    assert len(out["launches"]) <= 5
    assert all(datetime.fromisoformat(l["local"]) >= datetime(2026, 11, 28, 18, 30, tzinfo=CHI) for l in out["launches"])


# ---------- local-only guard ----------

@pytest.mark.parametrize("host", ["evil.test", "evil.test:8080", "192.168.1.20:8080", ""])
def test_other_hosts_are_refused(srv, host):
    code, _, body = request(srv, "GET", "/api/sky", headers={"Host": host})
    assert code == 403 and b"Demo town" not in body


@pytest.mark.parametrize("host", ["localhost:8080", "127.0.0.1", "[::1]:8080", "LOCALHOST"])
def test_local_hosts_are_allowed(srv, host):
    assert request(srv, "GET", "/api/status", headers={"Host": host})[0] == 200


def test_silence_from_another_site_is_refused(srv, monkeypatch):
    monkeypatch.setenv("SKYWAVE_NOW", "2026-11-30T07:05:00-06:00")
    code, _, _ = request(srv, "POST", "/api/alarm/silence", body=b"", headers={"Origin": "https://evil.test"})
    assert code == 403
    assert json.loads(request(srv, "GET", "/api/alarm")[2])["mode"] == "ring"
    code, _, _ = request(srv, "POST", "/api/alarm/silence", body=b"", headers={"Origin": "http://127.0.0.1:1"})
    assert code == 403                                        # another app on another localhost port
    code, _, _ = request(srv, "POST", "/api/alarm/silence", body=b"", headers={"Origin": f"http://127.0.0.1:{srv[1]}"})
    assert code == 200


def test_head_requests(srv):
    assert request(srv, "HEAD", "/index.html")[0] == 200


# ---------- silencing ----------

def test_silence_at_night_does_nothing(s, monkeypatch):
    m01_sky.SILENCED["by"] = None
    night = datetime(2026, 11, 30, 0, 1, tzinfo=CHI)              # Monday, long before the 07:00 alarm
    assert m01_sky.silence_alarm(s, night)["mode"] == "night"
    assert m01_sky.SILENCED["by"] == {}
    assert m01_sky.alarm_screen(s, datetime(2026, 11, 30, 7, 5, tzinfo=CHI))["mode"] == "ring"


def test_silence_survives_a_restart(s, monkeypatch, tmp_path):
    f = tmp_path / "silenced.txt"
    monkeypatch.setattr(m01_sky, "_silence_file", lambda: f)
    m01_sky.SILENCED["by"] = None
    ringing = datetime(2026, 11, 30, 7, 5, tzinfo=CHI)
    assert m01_sky.silence_alarm(s, ringing)["mode"] == "night"
    m01_sky.SILENCED["by"] = None                               # what a restart does to memory
    assert m01_sky.alarm_screen(s, ringing)["mode"] == "night"
    assert m01_sky.alarm_screen(s, ringing + timedelta(days=1))["mode"] == "ring"
    m01_sky.SILENCED["by"] = None


def test_demo_mode_leaves_no_silence_file():
    assert m01_sky._silence_file() is None


def test_gear_chip_says_tomorrow_after_4pm(s):
    g = m01_sky.gear_screen(s, datetime(2026, 11, 28, 18, 30, tzinfo=CHI))
    assert g["chip"].endswith(" TOMORROW") and g["for"] == "2026-11-29"
    g = m01_sky.gear_screen(s, datetime(2026, 11, 29, 6, 0, tzinfo=CHI))
    assert g["chip"].endswith(" TODAY")


def test_tonight_tile_after_8pm_is_about_now(s):
    out = m01_sky.sky_screen(s, datetime(2026, 11, 28, 21, 30, tzinfo=CHI))
    assert out["tonight"]["at"] == "now" and out["tonight"]["temp_f"] is not None


def test_one_broken_feed_only_hides_its_tile(s, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("odd feed")
    monkeypatch.setattr(feeds, "apod", boom)
    monkeypatch.setattr(feeds, "kp_tonight", boom)
    monkeypatch.setattr(feeds, "launches", boom)
    out = m01_sky.sky_screen(s, datetime(2026, 11, 28, 18, 30, tzinfo=CHI))
    assert out["apod"] is None and out["sun_activity"]["kp"] is None and out["launches"] == []
    assert out["iss"] and out["planets"]


def test_screens_are_worked_out_once_a_minute(monkeypatch, s):
    server._cache.clear()
    calls = []
    monkeypatch.setitem(server.ROUTES, "/api/gear", lambda st, now: calls.append(now) or {"n": len(calls)})
    t = datetime(2026, 11, 28, 18, 30, 5, tzinfo=CHI)
    assert server.screen("/api/gear", s, t) == server.screen("/api/gear", s, t + timedelta(seconds=40)) == {"n": 1}
    assert server.screen("/api/gear", s, t + timedelta(minutes=1)) == {"n": 2}
    s.runs = "cold"                                              # new settings: worked out again
    assert server.screen("/api/gear", s, t + timedelta(minutes=1)) == {"n": 3}
    assert len([k for k in server._cache if k[0] == "/api/gear"]) == 1      # only the latest is kept
    server._cache.clear()


def test_alarm_is_never_cached(monkeypatch, s):
    calls = []
    monkeypatch.setitem(server.ROUTES, "/api/alarm", lambda st, now: calls.append(1) or {})
    t = datetime(2026, 11, 28, 18, 30, tzinfo=CHI)
    server.screen("/api/alarm", s, t)
    server.screen("/api/alarm", s, t)
    assert len(calls) == 2


def test_next_alarm_skips_the_silenced_one(s, monkeypatch):
    m01_sky.SILENCED["by"] = None
    out = m01_sky.silence_alarm(s, datetime(2026, 11, 30, 6, 55, tzinfo=CHI))          # Monday, during the glow
    assert out["mode"] == "night" and out["next"].startswith("2026-12-01T07:00")
    m01_sky.SILENCED["by"] = None


def test_tonight_tile_after_midnight_is_about_now(s):
    out = m01_sky.sky_screen(s, datetime(2026, 11, 29, 1, 0, tzinfo=CHI))
    assert out["tonight"]["at"] == "now"


def test_calendar_survives_a_broken_launch_feed(s, monkeypatch):
    monkeypatch.setattr(feeds, "launches", lambda: (_ for _ in ()).throw(PermissionError("sd card")))
    assert len(m01_sky.calendar_screen(s, datetime(2026, 11, 28, 18, 30, tzinfo=CHI))["days"]) == 35


def test_screen_cache_is_safe_with_many_screens_at_once(monkeypatch, s):
    import sys, threading
    server._cache.clear()
    for path in server.CACHED:
        monkeypatch.setitem(server.ROUTES, path, lambda st, now: {"ok": 1})
    old = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    errs = []

    def hammer(path):
        try:
            for i in range(300):
                server.screen(path, s, datetime(2026, 11, 28, 18, 0, tzinfo=CHI) + timedelta(minutes=i))
        except Exception as e:
            errs.append(e)
    try:
        ts = [threading.Thread(target=hammer, args=(p,)) for p in sorted(server.CACHED) * 2]
        [t.start() for t in ts]
        [t.join() for t in ts]
    finally:
        sys.setswitchinterval(old)
        server._cache.clear()
    assert errs == []


# ---------- the sky calendar's best nights ----------

def hour(start, sky_words, rain=0):
    return {"start": start, "end": None, "temp_f": 30, "wind": "", "rain_chance": rain, "sky": sky_words}


def evening(day, words, rain=0, hours=range(19, 26)):
    from datetime import date as d_
    base = datetime.combine(d_.fromisoformat(day), datetime.min.time(), CHI)
    return [hour((base + timedelta(hours=h)).isoformat(), words(h) if callable(words) else words, rain) for h in hours]


def test_night_sky_reads_the_evening_forecast():
    from datetime import date
    p, d = m01_sky.place(Settings(lat=39.1, lon=-94.6, timezone="America/Chicago")), date(2026, 11, 29)
    assert m01_sky.night_sky(evening("2026-11-29", "Mostly Clear"), d, p) == "clear"
    assert m01_sky.night_sky(evening("2026-11-29", "Partly Cloudy"), d, p) == "cloudy"
    assert m01_sky.night_sky(evening("2026-11-29", "Clear", rain=30), d, p) == "cloudy"      # a 30% chance of rain isn't clear
    assert m01_sky.night_sky(evening("2026-11-29", "Clear", rain=29), d, p) == "clear"
    # the evening is the six hours from 7 PM to 1 AM; two-thirds clear is clear enough: 4 of 6 yes, 3 of 6 no
    assert m01_sky.night_sky(evening("2026-11-29", lambda h: "Clear" if h < 23 else "Cloudy"), d, p) == "clear"
    assert m01_sky.night_sky(evening("2026-11-29", lambda h: "Clear" if h < 22 else "Cloudy"), d, p) == "cloudy"
    # the hour from 1 AM is after the evening: its clouds don't count, and it doesn't count toward reaching it
    assert m01_sky.night_sky(evening("2026-11-29", lambda h: "Clear" if h < 25 else "Cloudy"), d, p) == "clear"
    # the forecast has to reach most of the evening: 3 hours will do, 2 won't
    assert m01_sky.night_sky(evening("2026-11-29", "Clear", hours=range(22, 26)), d, p) == "clear"
    assert m01_sky.night_sky(evening("2026-11-29", "Clear", hours=range(23, 26)), d, p) is None
    assert m01_sky.night_sky([], d, p) is None
    # an hour that didn't say its chance of rain can't count as clear
    unknown = [h | {"rain_known": False} for h in evening("2026-11-29", "Mostly Clear")]
    assert m01_sky.night_sky(unknown, d, p) == "cloudy"


def test_night_sky_judges_only_the_dark_hours():
    """June in Kansas City: properly dark from about 10:30 PM. Clouds at 7 PM don't spoil the night."""
    from datetime import date
    p, d = m01_sky.place(Settings(lat=39.1, lon=-94.6, timezone="America/Chicago")), date(2026, 6, 20)
    words = lambda h: "Mostly Cloudy" if h < 22 else "Clear"
    assert m01_sky.night_sky(evening("2026-06-20", words), d, p) == "clear"
    north = m01_sky.place(Settings(lat=64.8, lon=-147.7, timezone="America/Anchorage"))   # never dark in June
    assert m01_sky.night_sky(evening("2026-06-20", "Clear"), d, north) is None


@pytest.mark.parametrize("d,mark", [({"past": True, "dark": True, "clouds": "clear"}, ""),
                                    ({"past": False, "dark": False, "clouds": "clear"}, ""),
                                    ({"past": False, "dark": True, "clouds": "clear"}, "best"),
                                    ({"past": False, "dark": True, "clouds": "cloudy"}, "cloudy"),
                                    ({"past": False, "dark": True, "clouds": None}, "maybe")])
def test_night_marks(d, mark):
    assert m01_sky.night_mark(d) == mark


def test_calendar_sparkles_on_clear_dark_nights(s):
    cal = m01_sky.calendar_screen(s, datetime(2026, 11, 28, 18, 30, tzinfo=CHI))
    by = {d["date"]: d for d in cal["days"]}
    assert by["2026-11-29"]["best"] and by["2026-11-29"]["mark"] == "best"
    assert by["2026-11-30"]["dark"] and by["2026-11-30"]["clouds"] == "cloudy" and not by["2026-11-30"]["best"]
    assert by["2026-11-28"]["clouds"] == "cloudy" and by["2026-11-28"]["mark"] == ""     # too much moon anyway
    assert by["2026-12-08"]["clouds"] is None and by["2026-12-08"]["mark"] == "maybe"   # past the forecast
    assert all(d["clouds"] is None for d in cal["days"] if d["past"])


def test_calendar_without_a_forecast_judges_by_the_moon(s, offline):
    cal = m01_sky.calendar_screen(s, datetime(2026, 11, 28, 18, 30, tzinfo=CHI))
    assert {d["mark"] for d in cal["days"] if d["dark"] and not d["past"]} == {"maybe"}
    assert not any(d["best"] for d in cal["days"])


def test_a_silence_file_from_before_several_alarms_is_alarm_1s(s, monkeypatch, tmp_path):
    f = tmp_path / "silenced.txt"
    f.write_text("2026-11-30\n")
    monkeypatch.setattr(m01_sky, "_silence_file", lambda: f)
    m01_sky.SILENCED["by"] = None
    assert m01_sky.alarm_screen(s, datetime(2026, 11, 30, 7, 5, tzinfo=CHI))["mode"] == "night"
    for junk in ("{not json", "[1, 2]", ""):
        f.write_text(junk)
        m01_sky.SILENCED["by"] = None
        assert m01_sky.alarm_screen(s, datetime(2026, 11, 30, 7, 5, tzinfo=CHI))["mode"] == "ring"
    m01_sky.SILENCED["by"] = None


def test_a_silence_file_that_cant_be_read_or_written_never_stops_the_alarm(s, monkeypatch, tmp_path):
    folder = tmp_path / "silenced.txt"
    folder.mkdir()                                                 # a folder where the file should be: reads and writes fail
    monkeypatch.setattr(m01_sky, "_silence_file", lambda: folder)
    m01_sky.SILENCED["by"] = None
    ringing = datetime(2026, 11, 30, 7, 5, tzinfo=CHI)
    assert m01_sky.alarm_screen(s, ringing)["mode"] == "ring"
    assert m01_sky.silence_alarm(s, ringing)["mode"] == "night"     # silenced in memory all the same
    m01_sky.SILENCED["by"] = None


def test_the_screens_files_are_checked_for_a_newer_copy_each_time(srv):
    """After an update the kiosk must load the new screen, not a copy its browser kept."""
    c = http.client.HTTPConnection(*srv, timeout=10)
    c.request("GET", "/app.js")
    r = c.getresponse(); r.read()
    assert r.status == 200 and r.getheader("Cache-Control") == "no-cache"
    c.request("GET", "/app.js", headers={"If-Modified-Since": r.getheader("Last-Modified")})
    r2 = c.getresponse(); r2.read()
    assert r2.status == 304                                       # unchanged: a quick "you have it"
    c.request("GET", "/api/status")
    r3 = c.getresponse(); r3.read()
    assert r3.getheader("Cache-Control") == "no-store"            # answers are never kept at all
    c.close()
