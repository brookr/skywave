"""Gaps found by mutation testing in the server, settings, ZIP lookup and the Mission 1 screens.

Each test states a documented rule; the mutants it was written for are named in its docstring's last line.
"""
import dataclasses
import http.client
import json
import os
import socket
import stat
import threading
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer
from zoneinfo import ZoneInfo

import pytest

from skywave_center import config, feeds, server, sky, zipgeo
from skywave_center.config import Settings
from skywave_center.missions import m01_sky

CHI = ZoneInfo("America/Chicago")


@pytest.fixture
def srv():
    m01_sky.SILENCED["by"] = None
    server._cache.clear()
    s = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s.server_address
    s.shutdown()
    s.server_close()
    server._cache.clear()
    m01_sky.SILENCED["by"] = None


@pytest.fixture
def s():
    return server.settings()


@pytest.fixture
def clean_state():
    server._cache.clear()
    m01_sky.SILENCED["by"] = None
    yield
    server._cache.clear()
    m01_sky.SILENCED["by"] = None


def request(addr, method, path, body=None, headers=None):
    c = http.client.HTTPConnection(*addr, timeout=60)
    c.request(method, path, body=body, headers=headers or {})
    r = c.getresponse()
    data = r.read()
    c.close()
    return r, data


def raw(addr, text):
    with socket.create_connection(addr, timeout=10) as sock:
        sock.sendall(text.encode())
        data = b""
        while chunk := sock.recv(65536):
            data += chunk
    return data


# ---------- server: answers ----------

def test_api_answers_are_exact_json_with_the_right_length(srv):
    """Mutants: _json 14 (content type), 26 and 32 (Content-Length)."""
    for path in ("/api/status", "/api/sky", "/api/alarm"):
        r, body = request(srv, "GET", path)
        assert r.status == 200
        assert r.getheader("Content-Type") == "application/json"
        assert int(r.getheader("Content-Length")) == len(body)
        json.loads(body)


def test_status_says_ok(srv):
    """Mutants: do_GET 13, 14, 15."""
    r, body = request(srv, "GET", "/api/status")
    assert json.loads(body)["ok"] is True


def test_screen_with_dates_still_answers_json(srv, monkeypatch):
    """A screen may hold datetimes; they go out as text, not a 500. Mutants: _json 3, 5."""
    when = datetime(2026, 11, 28, 18, 30, tzinfo=CHI)
    monkeypatch.setitem(server.ROUTES, "/api/gear", lambda st, now: {"at": when})
    r, body = request(srv, "GET", "/api/gear")
    assert r.status == 200 and datetime.fromisoformat(json.loads(body)["at"]) == when


def test_screen_error_says_what_went_wrong(srv, monkeypatch, capsys):
    """Mutant: do_GET 64."""
    def boom(st, now):
        raise RuntimeError("broken feed")
    monkeypatch.setitem(server.ROUTES, "/api/gear", boom)
    r, body = request(srv, "GET", "/api/gear")
    assert r.status == 500 and "broken feed" in json.loads(body)["error"]


def test_unknown_post_is_a_json_404(srv):
    """Mutants: do_POST 16, 20, 21."""
    r, body = request(srv, "POST", "/api/nope", body=b"")
    assert r.status == 404 and r.getheader("Content-Type") == "application/json" and json.loads(body)["error"]


# ---------- server: local-only guard ----------

@pytest.mark.parametrize("host", ["evil.test", "Xlocalhost:8080", "localhostX", "[localhost]x"])
def test_refused_hosts_get_a_json_error(srv, host):
    """Mutants: _local_only 18 (strips more than IPv6 brackets), 21, 25, 26."""
    r, body = request(srv, "GET", "/api/status", headers={"Host": host})
    assert r.status == 403 and json.loads(body)["error"]


def test_refused_host_gets_nothing_else(srv):
    """After the 403 the server stops: no screen is sent after it. Mutant: _local_only 29."""
    data = raw(srv, "GET /api/sky HTTP/1.1\r\nHost: evil.test\r\nConnection: close\r\n\r\n")
    assert data.startswith(b"HTTP/1.0 403") and data.count(b"HTTP/1.") == 1
    assert b"Demo town" not in data and b"moon" not in data


@pytest.mark.parametrize("host,origin", [
    ("localhost:{port}", "http://localhost:{port}"),
    ("localhost:{port}", "http://LOCALHOST:{port}"),
    ("LOCALHOST:{port}", "http://localhost:{port}"),
])
def test_same_origin_post_by_name_passes_the_guard(srv, host, origin):
    """Origin and Host compare without regard to case. Mutants: _local_only 40, 43."""
    port = srv[1]
    r, _ = request(srv, "POST", "/api/nope", body=b"",
                   headers={"Host": host.format(port=port), "Origin": origin.format(port=port)})
    assert r.status == 404                                  # got past the guard to routing


def test_cross_origin_post_gets_a_json_error(srv):
    """Mutants: _local_only 51, 55, 56."""
    r, body = request(srv, "POST", "/api/nope", body=b"", headers={"Origin": "https://evil.test"})
    assert r.status == 403 and json.loads(body)["error"]


# ---------- server: logging, settings, cache, main ----------

def test_requests_are_logged_only_when_asked(srv, monkeypatch, capsys):
    """Mutants: log_message 2, 3, 4, 5, 6."""
    monkeypatch.delenv("SKYWAVE_LOG", raising=False)
    request(srv, "GET", "/api/status")
    assert "/api/status" not in capsys.readouterr().err
    monkeypatch.setenv("SKYWAVE_LOG", "1")
    r, _ = request(srv, "GET", "/api/status")
    assert r.status == 200
    assert '"GET /api/status HTTP/1.1" 200' in capsys.readouterr().err


def test_demo_uses_demo_settings_and_real_mode_uses_the_device(tmp_path, monkeypatch):
    """Mutants: settings 1, 2, 3; config load 3, 4, 5."""
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    (tmp_path / "settings.json").write_text(json.dumps({"zip": "99701", "lat": 64.84, "lon": -147.72, "place": "Home"}))
    monkeypatch.setenv("SKYWAVE_DEMO", "1")
    assert server.settings() == Settings.load(server.DEMO_SETTINGS) and server.settings().place != "Home"
    monkeypatch.delenv("SKYWAVE_DEMO")
    assert server.settings().place == "Home" and server.settings().lat == 64.84


def test_cache_holds_for_the_whole_minute_including_microseconds(monkeypatch, s, clean_state):
    """Mutant: screen 10."""
    calls = []
    monkeypatch.setitem(server.ROUTES, "/api/gear", lambda st, now: calls.append(now) or {"n": len(calls)})
    t = datetime(2026, 11, 28, 18, 30, 5, 250000, tzinfo=CHI)
    assert server.screen("/api/gear", s, t) == server.screen("/api/gear", s, t.replace(second=45, microsecond=900000))
    assert len(calls) == 1


def test_equal_settings_share_the_cache_whatever_their_key_order(monkeypatch, s, clean_state):
    """Settings loaded from files written in a different key order are the same settings. Mutants: screen 14, 16, 18."""
    calls = []
    monkeypatch.setitem(server.ROUTES, "/api/gear", lambda st, now: calls.append(now) or {"n": len(calls)})
    other = dataclasses.replace(s, share=dict(reversed(list(s.share.items()))))
    assert other == s
    t = datetime(2026, 11, 28, 18, 30, tzinfo=CHI)
    server.screen("/api/gear", s, t)
    server.screen("/api/gear", other, t)
    assert len(calls) == 1


class FakeServer:
    made = []

    def __init__(self, addr, handler):
        FakeServer.made.append((addr, handler))

    def serve_forever(self):
        pass


@pytest.mark.parametrize("env,port", [(None, 8080), ("8123", 8123)])
def test_main_serves_localhost_on_the_chosen_port(monkeypatch, capsys, env, port):
    """README: http://localhost:8080 by default, SKYWAVE_PORT to change it. Mutants: main 1-9, 11-15."""
    FakeServer.made = []
    monkeypatch.setattr(server, "ThreadingHTTPServer", FakeServer)
    if env is None:
        monkeypatch.delenv("SKYWAVE_PORT", raising=False)
    else:
        monkeypatch.setenv("SKYWAVE_PORT", env)
    server.main()
    assert FakeServer.made == [(("127.0.0.1", port), server.Handler)]


# ---------- settings and ZIP lookup ----------

def test_settings_default_to_the_data_folder(tmp_path, monkeypatch):
    """Mutants: config save 3, 4, 5 and load 3, 4, 5."""
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    s = Settings(zip="64105", lat=39.1, lon=-94.6, place="Somewhere")
    s.save()
    assert [f.name for f in tmp_path.iterdir()] == ["settings.json"]
    assert Settings.load() == s


def test_save_makes_missing_folders(tmp_path):
    """A fresh device has no data folder yet. Mutants: config save 6, 8, 10."""
    p = tmp_path / "a" / "b" / "settings.json"
    Settings(zip="64105").save(p)
    assert Settings.load(p).zip == "64105"


def test_settings_file_is_private_from_the_moment_it_exists(tmp_path, monkeypatch):
    """The location is never readable by other users, not even while it's being written. Mutants: config save 20, 23."""
    seen = []
    real_chmod = os.chmod

    def spy(path, mode, *a, **k):
        seen.append(stat.S_IMODE(os.stat(path).st_mode))
        return real_chmod(path, mode, *a, **k)
    monkeypatch.setattr(os, "chmod", spy)
    old = os.umask(0o022)
    try:
        Settings(zip="64105", lat=39.1, lon=-94.6).save(tmp_path / "settings.json")
    finally:
        os.umask(old)
    assert seen and all(m == 0o600 for m in seen)


ZCTA = ("GEOID\tALAND\tAWATER\tALAND_SQMI\tAWATER_SQMI\tINTPTLAT\tINTPTLONG   \n"
        "64105\t2939436\t300929\t1.135\t0.116\t39.105935\t-94.590843   \n")


def test_zip_lookup_defaults_to_the_data_folder(tmp_path, monkeypatch):
    """tools/fetch_zcta.py puts the Census table at DATA_DIR/zcta.txt. Mutants: zipgeo 3, 4, 5."""
    (tmp_path / "zcta.txt").write_text(ZCTA)
    monkeypatch.setattr(zipgeo, "DATA_DIR", tmp_path)
    assert zipgeo.lookup("64105") == (39.105935, -94.590843)


# ---------- Mission 1: silencing ----------

def test_silence_is_kept_in_the_data_folder_outside_demo(tmp_path, monkeypatch, s, clean_state):
    """Outside demo mode the silenced alarm is written to DATA_DIR/silenced.txt, making the folder if needed.
    Mutants: _silence_file 2, 3, 4, 5; silence_alarm 14, 16, 18."""
    data = tmp_path / "a" / "b"
    monkeypatch.setattr(config, "DATA_DIR", data)
    monkeypatch.delenv("SKYWAVE_DEMO")
    assert m01_sky._silence_file() == data / "silenced.txt"
    ringing = datetime(2026, 11, 30, 7, 5, tzinfo=CHI)          # Monday, 5 minutes into the 07:00 alarm
    assert m01_sky.silence_alarm(s, ringing)["mode"] == "night"
    assert json.loads((data / "silenced.txt").read_text()) == {"1": "2026-11-30"}


# ---------- Mission 1: tiles ----------

@pytest.mark.parametrize("words,short", [
    ("Scattered Showers", "Rain"), ("Showers Likely", "Rain"), ("Chance Showers", "Rain?"), ("CLOUDY", "Cloudy"),
])
def test_short_sky_more_nws_words(words, short):
    """Mutants: short_sky 28, 29, 30, 31, 32, 50, 51."""
    assert m01_sky.short_sky(words) == short


def test_launch_list_skips_undated_launches_and_keeps_one_lifting_off_now(s, monkeypatch):
    """A launch with no date is skipped (not the ones after it); one lifting off this minute is still upcoming.
    Mutants: _launch_events 15, 23; sky_screen 6, 11, 12, 13, 14."""
    now = datetime(2026, 11, 28, 18, 30, tzinfo=CHI)
    monkeypatch.setattr(feeds, "launches", lambda: [
        {"name": "tbd", "net": "TBD", "where": "x", "country": "US", "status": "TBD"},
        {"name": "liftoff", "net": "2026-11-29T00:30:00Z", "where": "x", "country": "US", "status": "Go"},
        {"name": "later", "net": "2026-12-02T03:00:00Z", "where": "x", "country": "US", "status": "Go"},
        {"name": "past", "net": "2026-11-20T15:00:00Z", "where": "x", "country": "US", "status": "Go"},
    ])
    assert [l["name"] for l in m01_sky.sky_screen(s, now)["launches"]] == ["liftoff", "later"]


def hours_for(day, temps, sky_words="Mostly Clear"):
    """A fake NWS hourly forecast for one local day: temps maps hour -> °F, calm and dry."""
    out = []
    for h in range(24):
        start = datetime(day.year, day.month, day.day, h, tzinfo=CHI)
        out.append({"start": start.isoformat(), "end": (start + timedelta(hours=1)).isoformat(),
                    "temp_f": temps.get(h, 70), "wind": "0 mph", "rain_chance": 0, "sky": sky_words})
    return out


@pytest.fixture
def forecast(monkeypatch, s):
    """Installs a fake forecast that answers only for the home's own latitude and longitude."""
    def install(hours):
        monkeypatch.setattr(feeds, "hourly_forecast",
                            lambda lat, lon: hours if (lat, lon) == (s.lat, s.lon) else None)
    return install


@pytest.mark.parametrize("local,at,hour", [
    (datetime(2026, 11, 28, 18, 30), "8 PM", 20),
    (datetime(2026, 11, 28, 20, 0), "8 PM", 20),
    (datetime(2026, 11, 28, 20, 0, 0, 1), "now", 20),
    (datetime(2026, 11, 28, 20, 0, 30), "now", 20),
    (datetime(2026, 11, 28, 20, 30), "now", 20),
    (datetime(2026, 11, 28, 21, 30), "now", 21),
    (datetime(2026, 11, 28, 6, 30), "8 PM", 20),
    (datetime(2026, 11, 28, 5, 30), "now", 5),
])
def test_tonight_tile_is_8pm_until_8pm_then_now(s, forecast, local, at, hour):
    """Before 8 PM (from 6 AM) the tile shows the 8 PM forecast; after 8 PM, or before 6 AM, the hour now.
    Mutants: sky_screen 35, 36, 45-51, 54, 55, 56, 58, 59, 153, 155."""
    forecast(hours_for(local, {h: 30 + h for h in range(24)}))
    out = m01_sky.sky_screen(s, local.replace(tzinfo=CHI))["tonight"]
    assert out["at"] == at and out["temp_f"] == 30 + hour and out["sky"] == "Clear"


@pytest.mark.parametrize("runs,gear", [("normal", ["warm jacket"]), ("cold", ["winter coat", "hat", "gloves"])])
def test_tonight_gear_follows_how_the_kid_runs(s, forecast, runs, gear):
    """37°F calm: a jacket, but a kid who runs cold (thresholds 5° warmer) needs the winter coat.
    Mutants: sky_screen 65, 66, 70, 71, 73, 166."""
    forecast(hours_for(datetime(2026, 11, 28), {20: 37}))
    out = m01_sky.sky_screen(dataclasses.replace(s, runs=runs), datetime(2026, 11, 28, 18, 30, tzinfo=CHI))
    assert out["tonight"]["gear"] == gear


def test_sky_screen_shows_the_moon_name(s):
    """USNO: full moon 2026 Nov 24, last quarter Dec 1, so Nov 28 is waning gibbous. Mutants: sky_screen 84, 85."""
    assert m01_sky.sky_screen(s, datetime(2026, 11, 28, 18, 30, tzinfo=CHI))["moon"]["name"] == "Waning gibbous"


def test_kp_and_aurora_are_for_tonight_at_this_home(s, monkeypatch):
    """Mutants: sky_screen 20, 21, 24-28, 135, 139."""
    now = datetime(2026, 11, 28, 18, 30, tzinfo=CHI)
    monkeypatch.setattr(feeds, "kp_tonight", lambda now_=None, tz=None: 6.0 if (now_, tz) == (now, s.timezone) else None)
    out = m01_sky.sky_screen(s, now)["sun_activity"]
    assert out == {"kp": 6.0, "aurora": feeds.aurora_chance(6.0, s.lat, s.lon)} and out["aurora"] is not None


def test_aurora_uses_the_homes_longitude(monkeypatch):
    """Magnetic latitude depends on longitude, so Anchorage's own longitude is used. Mutant: sky_screen 140."""
    home = Settings(zip="99501", lat=61.22, lon=-149.9, place="Anchorage", timezone="America/Anchorage")
    for kp in (0.0, 1.0, 2.0, 3.0):
        monkeypatch.setattr(feeds, "kp_tonight", lambda now=None, tz=None, kp=kp: kp)
        out = m01_sky.sky_screen(home, datetime(2026, 11, 28, 18, 30, tzinfo=ZoneInfo("America/Anchorage")))
        assert out["sun_activity"]["aurora"] == feeds.aurora_chance(kp, 61.22, -149.9)


def test_apod_tile_shows_the_picture(s, monkeypatch):
    """Mutant: sky_screen 126."""
    pic = {"title": "Pillars", "media_type": "image", "url": "https://apod.nasa.gov/x.jpg"}
    monkeypatch.setattr(feeds, "apod", lambda: pic)
    assert m01_sky.sky_screen(s, datetime(2026, 11, 28, 18, 30, tzinfo=CHI))["apod"] == pic


def test_iss_tile_hides_when_pass_math_fails(s, monkeypatch, capsys):
    """Mutant: sky_screen 111."""
    def boom(*a, **k):
        raise ValueError("bad orbit")
    monkeypatch.setattr(sky, "iss_passes", boom)
    assert m01_sky.sky_screen(s, datetime(2026, 11, 28, 18, 30, tzinfo=CHI))["iss"] == []


# ---------- Mission 1: gear screen ----------

@pytest.mark.parametrize("runs,coat", [("normal", "warm jacket"), ("cold", "winter coat")])
def test_gear_screen_is_for_the_kids_outside_time(s, forecast, runs, coat):
    """Outside at 07:30: the 7 AM hour's forecast, named as 7:30 AM, with the runs-cold shift.
    Mutants: gear_screen 9, 10, 28, 29, 35, 49, 53."""
    forecast(hours_for(datetime(2026, 11, 28), {6: 70, 7: 37}))
    home = dataclasses.replace(s, outside_times=["07:30"], runs=runs)
    g = m01_sky.gear_screen(home, datetime(2026, 11, 28, 6, 10, tzinfo=CHI))
    assert g["items"][0] == coat and "7:30 AM" in g["detail"] and g["for"] == "2026-11-28"
