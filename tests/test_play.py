"""Levels, logbook and grown-up screens over the real local server, in demo mode (log in memory)."""
import json
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer

import pytest

from skywave_center import clock, feeds, play, progress, server
from skywave_center.missions import m01_levels
from tests.test_server_and_screens import request
from tests.test_setup import post

DEMO_NOW = datetime.fromisoformat(open(feeds.DEMO_DIR / "now.txt").read().strip())


@pytest.fixture
def srv():
    server.demo_reset()
    s = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s.server_address
    s.shutdown()
    s.server_close()
    server.demo_reset()


def get(addr, path):
    code, _, body = request(addr, "GET", path)
    return code, json.loads(body)


def task(prog, tid):
    return next(t for lv in prog["missions"][0]["levels"] for t in lv["tasks"] if t["id"] == tid)


def test_progress_shape(srv):
    code, p = get(srv, "/api/progress")
    assert code == 200
    m = p["missions"][0]
    assert m["mission"] == 1 and [lv["level"] for lv in m["levels"]] == [1, 2, 3] and m["stars"] == 0
    assert task(p, "m01-l1-setup")["done"] and not task(p, "m01-l1-alarm")["done"]
    assert p["rank"] == {"name": "Cadet", "star": False}
    assert [c["id"] for c in p["logbook"]["yours"]] == ["moonspotting", "station-sightings", "planets-seen"]
    assert p["logbook"]["station"][0] == {"id": "days-online", "name": "Days online", "counts": "days Command Center was running", "count": 1}
    assert p["angles"] == ["along the ground", "low", "halfway up", "high", "straight up"]
    assert p["reminder"] is None and p["news"] == []


def test_progress_needs_setup(srv):
    post(srv, "/api/demo/reset", {"configured": False})
    assert get(srv, "/api/progress")[0] == 409
    assert post(srv, "/api/log", {"form": "moonspot"})[0] == 409


def test_level_1_through_the_server(srv, monkeypatch):
    """The tour is reported by the screen; the alarm being saved and silenced the server sees for itself."""
    assert post(srv, "/api/saw", {"what": "apod"}) == (200, {"ok": True, "earned": []})
    assert post(srv, "/api/saw", {"what": "calendar"})[0] == 200
    assert post(srv, "/api/alarm/settings", {"enabled": True, "time": "18:25", "days": ["sat"], "glow_minutes": 10})[0] == 200
    code, a = post(srv, "/api/alarm/silence", {})
    assert code == 200
    p = get(srv, "/api/progress")[1]
    assert p["missions"][0]["levels"][0]["star"] and p["missions"][0]["stars"] == 1
    assert [n["id"] for n in p["news"]] == ["e0:star:1:1"]               # waits for the morning report
    assert post(srv, "/api/news/seen", {}) == (400, {"error": "Say which news was shown."})
    assert post(srv, "/api/news/seen", {"ids": ["e0:star:1:1"]}) == (200, {"ok": True})
    assert get(srv, "/api/progress")[1]["news"] == []


def test_silencing_at_night_is_not_the_alarm_task(srv):
    post(srv, "/api/alarm/silence", {})                                 # nothing ringing at 6:30 PM with a 7:00 alarm
    assert not task(get(srv, "/api/progress")[1], "m01-l1-alarm")["progress"][0]


def test_saw_only_knows_the_tour(srv):
    assert post(srv, "/api/saw", {"what": "alarm-silenced"}) == (400, {"error": "Unknown."})   # the screen can't claim that
    assert post(srv, "/api/saw", ["apod"])[0] == 400


def test_log_forms_and_earned(srv):
    code, out = post(srv, "/api/log", {"form": "moonspot", "minutes_ago": 660, "angle": 2, "facing": "W"})
    assert code == 200 and out["ok"] and out["counted"] and out["earned"] == []          # level 1 isn't done yet
    code, out = post(srv, "/api/log", {"form": "why", "task": "m01-l2-moon", "choice": 0})
    assert code == 200 and not out["ok"] and out["final"] and "Half the moon is always lit" in out["say"]
    code, out = post(srv, "/api/log", {"form": "why", "task": "m01-l2-moon", "choice": 1})
    assert not out["ok"] and out["say"].startswith("You've answered tonight")             # one answer a night
    code, out = post(srv, "/api/log", {"form": "planet", "planet": "Saturn", "minutes_ago": 0, "angle": 2, "facing": "SE"})
    assert out["counted"] and out["earned"] == ["Planets seen: your first!"]
    assert post(srv, "/api/log", {"form": "teleport"}) == (404, {"error": "No such form."})
    assert post(srv, "/api/log", {"nope": 1}) == (400, {"error": "Send a form."})
    assert post(srv, "/api/log", {"form": "why", "task": "m01-l2-planet", "choice": 0})[1]["say"] == "Pick an answer."
    assert post(srv, "/api/log", {"form": "why", "task": "m01-l2-moon", "choice": 9})[1]["say"] == "Pick an answer."


@pytest.mark.parametrize("body", [
    {"minutes_ago": -5, "angle": 2}, {"minutes_ago": 2000, "angle": 2}, {"minutes_ago": "60", "angle": 2},
    {"minutes_ago": 60, "angle": 5}, {"minutes_ago": True, "angle": 2}, {"minutes_ago": 60, "angle": False},
    {"minutes_ago": 60, "angle": 2, "facing": "UP"}, {"minutes_ago": 60, "angle": 2, "facing": None},
])
def test_moonspot_needs_a_time_a_direction_and_an_angle(srv, body):
    code, out = post(srv, "/api/log", {"form": "moonspot", "facing": "W"} | body)
    assert code == 200 and not out["ok"] and out["say"] == "Pick when you looked, which way you faced, and how you pointed."


@pytest.mark.parametrize("body,words", [
    ({"form": "station", "pass": "2026-11-27T17:51-06:00", "fades": "yes", "to": "NE"}, "Pick where it disappeared"),
    ({"form": "station", "pass": "2026-11-27T17:51-06:00", "fades": True, "to": "UP"}, "Pick where it disappeared"),
    ({"form": "station", "pass": "2026-11-20T17:51-06:00", "fades": True, "to": "NE"}, "Pick the pass you saw"),
    ({"form": "plan", "pass": "2026-11-27T17:51-06:00"}, "hasn't happened yet"),
    ({"form": "predict", "date": "soon"}, "Pick a date"),
    ({"form": "meteors", "count": -1}, "How many"),
    ({"form": "meteors", "count": 12}, "peak night"),
    ({"form": "rocket"}, "3 hours after liftoff"),
])
def test_forms_say_what_to_fix(srv, body, words):
    code, out = post(srv, "/api/log", body)
    assert code == 200 and not out["ok"] and words in out["say"]


def test_meteor_count_on_a_peak_night(monkeypatch):
    s = server.settings()
    log = progress.Log(None)
    geminids = datetime.fromisoformat("2026-12-14T21:00:00-06:00")
    out = m01_levels.meteors([], log, s, geminids, {"count": 23})
    assert out["ok"] and out["say"] == "Logged 23 shooting stars for the Geminids!"
    assert m01_levels.TASKS["m01-l3-meteors"].done(log.events(), s)
    assert "Tonight is the Geminids peak" in m01_levels.meteor_chance(s, geminids)


def test_rocket_launch_logged_live(monkeypatch):
    s = server.settings()
    net = DEMO_NOW + timedelta(hours=1)
    monkeypatch.setattr(feeds, "launches", lambda: [{"name": "Falcon 9", "net": net.isoformat()}, {"name": "x", "net": "TBD"}])
    log = progress.Log(None)
    assert not m01_levels.rocket([], log, s, DEMO_NOW, {})["ok"]                       # not yet
    assert m01_levels.rocket([], log, s, net + timedelta(hours=2), {})["say"] == "Logged: you watched Falcon 9 live!"
    assert not m01_levels.rocket([], log, s, net + timedelta(hours=4), {})["ok"]      # too long after


def test_next_chances(monkeypatch):
    s = server.settings()
    assert m01_levels.moon_chance(s, DEMO_NOW) == "Next chance: Sun morning."           # never a time to copy
    morning = datetime.fromisoformat("2026-11-29T07:00:00-06:00")
    assert m01_levels.moon_chance(s, morning) == "The moon is up now. Go find it!"
    evening = datetime.fromisoformat("2026-11-25T14:00:00-06:00")
    assert m01_levels.moon_chance(s, evening) in ("Next chance: Wed afternoon.", "Next chance: Wed evening.")
    assert m01_levels.planet_chance(s, DEMO_NOW) == "Tonight: Saturn, look south, from 6:30 PM."
    assert m01_levels.station_chance(s, DEMO_NOW) == "Next pass: Sat 6:40 PM, from the north-west, very bright."
    assert m01_levels.meteor_chance(s, DEMO_NOW) == "Next peak: the Geminids, Mon Dec 14 (moon: good)."
    monkeypatch.setattr(m01_levels.sky, "next_up", lambda *a, **k: None)
    monkeypatch.setattr(m01_levels.sky, "planets_tonight", lambda *a, **k: [])
    monkeypatch.setattr(m01_levels.sky, "meteor_showers", lambda *a, **k: [])
    monkeypatch.setattr(m01_levels, "upcoming_passes", lambda *a: [])
    assert "isn't up while you're awake" in m01_levels.moon_chance(s, DEMO_NOW)
    assert m01_levels.planet_chance(s, DEMO_NOW).startswith("No bright planets")
    assert m01_levels.station_chance(s, DEMO_NOW).startswith("No passes you can see in the next 5 days")
    assert "Watch a rocket launch live" in m01_levels.meteor_chance(s, DEMO_NOW)


def test_no_orbit_data_means_no_passes(monkeypatch):
    monkeypatch.setattr(feeds, "iss_tle", lambda: None)
    s = server.settings()
    assert m01_levels.recent_passes(s, DEMO_NOW) == [] and m01_levels.upcoming_passes(s, DEMO_NOW) == []


def test_reminder_two_minutes_before_a_planned_pass(srv, monkeypatch):
    assert post(srv, "/api/log", {"form": "plan", "pass": "2026-11-28T18:40-06:00"})[1]["ok"]
    assert get(srv, "/api/progress")[1]["reminder"] is None                        # 10 minutes to go
    monkeypatch.setattr(clock, "now", lambda: DEMO_NOW + timedelta(minutes=8))
    r = get(srv, "/api/progress")[1]["reminder"]
    assert r == {"at": "2026-11-28T18:40-06:00", "say": "Space station in 2 minutes! Get to your window."}
    monkeypatch.setattr(clock, "now", lambda: DEMO_NOW + timedelta(minutes=11))
    assert get(srv, "/api/progress")[1]["reminder"] is None                        # it's started


def test_task_hints_for_the_screen(srv):
    for w in ("apod", "calendar"):
        post(srv, "/api/saw", {"what": w})
    post(srv, "/api/alarm/settings", {"enabled": True, "time": "18:25", "days": ["sat"], "glow_minutes": 10})
    post(srv, "/api/alarm/silence", {})
    p = get(srv, "/api/progress")[1]
    st = task(p, "m01-l2-station")
    assert [x["start"] for x in st["recent"]] == ["2026-11-27T17:51-06:00", "2026-11-27T19:28-06:00"]
    assert "fades" not in json.dumps(p) and '"to"' not in json.dumps(st)            # never the answers
    assert task(p, "m01-l2-moon")["form"] == "moonspot" and task(p, "m01-l2-moon")["panel"] == "moonRow"
    assert task(p, "m01-l3-full-moon").get("next_full") is None                     # level 3 isn't open yet


def test_sky_screen_keeps_the_station_answers_to_itself(srv):
    code, sky = get(srv, "/api/sky")
    assert sky["iss"] and all("fades" not in x and "to" not in x for x in sky["iss"])


def test_requests_from_other_sites_are_refused(srv):
    for path in ("/api/log", "/api/saw", "/api/grownup", "/api/news/seen"):
        code, _ = post(srv, path, {"form": "moonspot"}, {"Origin": "http://evil.example"})
        assert code == 403


def test_play_routes_need_json(srv):
    code, out = post(srv, "/api/log", b"form=moonspot", {"Content-Type": "application/x-www-form-urlencoded"})
    assert (code, out) == (400, {"error": "Send JSON."})


def test_play_route_error_is_json_500(srv, monkeypatch, capsys):
    monkeypatch.setitem(server.PLAY, "/api/log", lambda s, now, body: 1 / 0)
    code, out = post(srv, "/api/log", {"form": "x"})
    assert code == 500 and "division" in out["error"]


def test_progress_error_is_json_500(srv, monkeypatch, capsys):
    monkeypatch.setattr(play, "progress_screen", lambda s, now: 1 / 0)
    assert get(srv, "/api/progress")[0] == 500


def test_progress_is_cached_until_something_is_logged(srv, monkeypatch):
    calls = []
    real = play.state
    monkeypatch.setattr(play, "state", lambda *a, **k: calls.append(1) or real(*a, **k))
    get(srv, "/api/progress")
    n = len(calls)
    get(srv, "/api/progress")
    assert len(calls) == n                                       # same minute, nothing new: no work
    post(srv, "/api/saw", {"what": "apod"})
    calls.clear()
    get(srv, "/api/progress")
    assert calls                                                 # something was logged: worked out again


# ---------- grown-ups ----------

def gu(addr, **body):
    return post(addr, "/api/grownup", {"pin": "1234"} | body)


def test_export_never_writes_through_a_link(srv, tmp_path, monkeypatch):
    monkeypatch.setenv("SKYWAVE_USB", str(tmp_path))
    (tmp_path / "S").mkdir()
    (tmp_path / "S" / "skywave-logbook-2026-11-28.json").symlink_to(tmp_path / "elsewhere.json")
    assert gu(srv, do="export")[1]["say"].startswith("Saved skywave-logbook-2026-11-28-2.json")
    assert not (tmp_path / "elsewhere.json").exists()


def test_no_pin_yet_sends_the_grown_up_to_setup(srv):
    post(srv, "/api/demo/reset", {"configured": False})
    s = server.settings()
    s.lat, s.lon = 39.1, -94.6                                     # set up before PINs existed
    server.save_settings(s)
    assert post(srv, "/api/grownup", {"pin": "1234", "do": "summary"}) == (
        409, {"error": "There's no grown-up PIN yet. Choose one in setup.", "setup": True})
    code, f = post(srv, "/api/setup", {"zip": "64105", "timezone": "America/Chicago", "outside_times": ["07:30"],
                                       "runs": "normal", "pin": "5678"})
    assert code == 200 and f["has_pin"]
    assert gu(srv, do="summary")[0] == 403 and post(srv, "/api/grownup", {"pin": "5678", "do": "summary"})[0] == 200


def test_five_wrong_pins_then_a_wait(srv, monkeypatch):
    for _ in range(4):
        assert post(srv, "/api/grownup", {"pin": "0000", "do": "summary"})[1]["error"] == "That grown-up PIN isn't right."
    assert post(srv, "/api/grownup", {"pin": "0000", "do": "summary"})[1]["error"] == "Too many tries. Wait 15 minutes, then try again."
    assert gu(srv, do="summary") == (403, {"error": "Too many tries. Wait 15 minutes, then try again."})   # even the right one
    code, out = post(srv, "/api/setup", {"zip": "64105", "timezone": "America/Chicago", "outside_times": ["07:30"],
                                         "runs": "normal", "current_pin": "1234"})
    assert code == 400 and out["error"].startswith("Too many tries")                         # setup shares the guard
    real = play.wall()                                              # real time: the demo's sky clock is frozen
    monkeypatch.setattr(play, "wall", lambda: real + timedelta(minutes=14))
    assert gu(srv, do="summary")[1]["error"] == "Too many tries. Wait 1 minute, then try again."
    monkeypatch.setattr(play, "wall", lambda: real + timedelta(minutes=16))
    assert gu(srv, do="summary")[0] == 200


def test_pin_guard_survives_a_restart(tmp_path):
    from skywave_center import setup
    path, stored = tmp_path / "pin-guard.json", setup.hash_pin("1234")
    for _ in range(5):
        setup.PinGuard(path).check(stored, "0000", DEMO_NOW)
    assert setup.PinGuard(path).wait(DEMO_NOW) == 15                # a new guard (after unplugging) still waits
    assert oct(path.stat().st_mode & 0o777) == "0o600"
    path.write_text("garbage")
    assert setup.PinGuard(path).wait(DEMO_NOW) == 0                 # a damaged file never locks a grown-up out
    assert setup.PinGuard(path).check(stored, "1234", DEMO_NOW)


def test_grown_up_needs_the_pin(srv):
    assert post(srv, "/api/grownup", {"pin": "0000", "do": "summary"}) == (403, {"error": "That grown-up PIN isn't right."})
    assert post(srv, "/api/grownup", {"do": "summary"})[0] == 403
    assert gu(srv, do="nonsense") == (400, {"error": "Unknown."})
    assert post(srv, "/api/grownup", [1])[0] == 400


def test_grown_up_summary_and_mark_done(srv):
    code, s = gu(srv, do="summary")
    assert code == 200 and s["ideas"] == [] and s["explorers"] == 1 and s["rank"]["name"] == "Cadet"
    assert gu(srv, do="mark", task="m01-l9-nope") == (400, {"error": "No such task."})
    for t in ("m01-l1-alarm", "m01-l1-tour"):
        assert gu(srv, do="mark", task=t)[1]["say"] == "Marked done."
    s = gu(srv, do="summary")[1]
    assert s["missions"][0]["levels"][0]["star"] and s["ideas"] == ["Your sky, calculated"]
    assert task({"missions": s["missions"]}, "m01-l1-alarm")["marked"]


def test_new_explorer_starts_fresh_and_keeps_house_records(srv):
    post(srv, "/api/log", {"form": "planet", "planet": "Saturn", "minutes_ago": 0, "angle": 2, "facing": "SE"})
    get(srv, "/api/progress")                                    # a day online
    assert gu(srv, do="new-explorer")[1]["ok"]
    p = get(srv, "/api/progress")[1]
    assert next(c for c in p["logbook"]["yours"] if c["id"] == "planets-seen")["count"] == 0
    assert p["logbook"]["station"][0]["count"] == 1               # the station's own count carries on
    assert gu(srv, do="summary")[1]["explorers"] == 2
    again = post(srv, "/api/log", {"form": "planet", "planet": "Saturn", "minutes_ago": 0, "angle": 2, "facing": "SE"})[1]
    assert again["counted"]                                       # the new explorer can find Saturn too


def test_export_and_restore(srv, tmp_path, monkeypatch):
    monkeypatch.setenv("SKYWAVE_USB", str(tmp_path))
    assert gu(srv, do="export") == (400, {"error": "Plug in a USB stick, then try again."})
    assert gu(srv, do="restore") == (400, {"error": "No Skywave logbook on the USB stick."})
    stick = tmp_path / "STICK"
    stick.mkdir()
    post(srv, "/api/log", {"form": "planet", "planet": "Saturn", "minutes_ago": 0, "angle": 2, "facing": "SE"})
    code, out = gu(srv, do="export")
    assert code == 200 and out["say"] == "Saved skywave-logbook-2026-11-28.json to STICK. You can unplug it now."
    assert gu(srv, do="export")[1]["say"].startswith("Saved skywave-logbook-2026-11-28-2.json")    # never overwrites
    data = json.loads((stick / "skywave-logbook-2026-11-28.json").read_text())
    assert data["skywave_logbook"] == 1 and any(e.get("counter") == "planets-seen" for e in data["events"])
    assert gu(srv, do="summary")[1]["sticks"] == ["STICK"]
    server.demo_reset()                                             # a new memory card
    code, out = gu(srv, do="restore")                               # first tap: says which backup, changes nothing
    assert code == 200 and out["confirm"] == "skywave-logbook-2026-11-28-2.json" and "Tap again" in out["say"]
    assert next(c for c in get(srv, "/api/progress")[1]["logbook"]["yours"] if c["id"] == "planets-seen")["count"] == 0
    code, out = gu(srv, do="restore", file="skywave-logbook-2026-11-28.json")        # not the one it showed
    assert "confirm" in out
    code, out = gu(srv, do="restore", file=out["confirm"])
    assert code == 200 and out["say"].startswith("Restored from skywave-logbook-2026-11-28-2.json:")
    p = get(srv, "/api/progress")[1]
    assert next(c for c in p["logbook"]["yours"] if c["id"] == "planets-seen")["count"] == 1
    assert gu(srv, do="restore", file="skywave-logbook-2026-11-28-2.json")[1]["say"].endswith(": 0 new entries.")


def test_restore_picks_the_newest_export():
    names = ["skywave-logbook-2026-11-28.json", "skywave-logbook-2026-11-28-2.json", "skywave-logbook-2026-11-28-10.json",
             "skywave-logbook-2026-12-01.json", "skywave-logbook-2026-11-30-3.json"]
    got = sorted((play.Path(n) for n in names), key=play.export_order)
    assert [p.name for p in got][-2:] == ["skywave-logbook-2026-11-30-3.json", "skywave-logbook-2026-12-01.json"]
    assert [p.name for p in got][:3] == names[:3]


@pytest.mark.parametrize("content", ["not json", "[]", '{"skywave_logbook": 2, "events": []}', '{"skywave_logbook": 1, "events": {}}'])
def test_restore_refuses_files_that_arent_a_logbook(srv, tmp_path, monkeypatch, content):
    monkeypatch.setenv("SKYWAVE_USB", str(tmp_path))
    (tmp_path / "S").mkdir()
    (tmp_path / "S" / "skywave-logbook-2026-11-01.json").write_text(content)
    (tmp_path / "S" / "holiday-photos.json").write_text("{}")                                  # not ours: ignored
    assert gu(srv, do="restore") == (400, {"error": "skywave-logbook-2026-11-01.json isn't a Skywave logbook."})


def test_restore_falls_back_when_the_newest_backup_is_cut_short(srv, tmp_path, monkeypatch):
    monkeypatch.setenv("SKYWAVE_USB", str(tmp_path))
    (tmp_path / "S").mkdir()
    good = {"id": "a1", "t": "2026-11-20T01:00:00+00:00", "kind": "catch", "counter": "planets-seen", "key": "Mars"}
    bad = [{"id": "b1", "t": "2026-11-20T02:00:00+00:00", "kind": "plan", "key": "not a time"},   # dropped, not a crash
           {"id": "b2", "t": "never", "kind": "seen"}, {"id": "b3", "t": "2026-11-20T02:00:00+00:00", "kind": "catch"}]
    (tmp_path / "S" / "skywave-logbook-2026-11-20.json").write_text(json.dumps({"skywave_logbook": 1, "events": [good] + bad}))
    (tmp_path / "S" / "skywave-logbook-2026-11-21.json").write_text('{"skywave_logbook": 1, "events": [{"id"')   # pulled out
    first = gu(srv, do="restore")[1]
    assert first["confirm"] == "skywave-logbook-2026-11-20.json"
    assert gu(srv, do="restore", file=first["confirm"])[1]["say"].endswith(": 1 new entries.")
    assert get(srv, "/api/progress")[0] == 200                                # the bad plan didn't get in
    assert next(c for c in get(srv, "/api/progress")[1]["logbook"]["yours"] if c["id"] == "planets-seen")["count"] == 1


def test_export_to_a_locked_stick(srv, tmp_path, monkeypatch):
    monkeypatch.setenv("SKYWAVE_USB", str(tmp_path))
    (tmp_path / "S").mkdir()
    monkeypatch.setattr(play.os, "open", lambda *a, **k: (_ for _ in ()).throw(OSError("read-only")))
    assert gu(srv, do="export") == (400, {"error": "Couldn't write to S. Is it full or locked?"})


def test_usb_root_defaults_to_the_pis_media_folder(monkeypatch):
    monkeypatch.delenv("SKYWAVE_USB", raising=False)
    monkeypatch.setenv("USER", "pi")
    assert str(play.usb_root()) == "/media/pi"
    monkeypatch.setenv("SKYWAVE_USB", "/nonexistent-skywave")
    assert play.sticks() == []


def test_live_mode_keeps_the_log_on_disk(monkeypatch, tmp_path):
    monkeypatch.setattr(progress, "DATA_DIR", tmp_path)
    log = progress.default_log(demo=False)
    assert log.path == tmp_path / "skywave.db"
    assert progress.default_log(demo=True).path is None


def test_a_screen_that_hangs_up_mid_answer_is_not_an_error(monkeypatch, capsys):
    from http.server import SimpleHTTPRequestHandler
    def hang_up(self):
        raise BrokenPipeError
    monkeypatch.setattr(SimpleHTTPRequestHandler, "handle", hang_up)
    h = server.Handler.__new__(server.Handler)
    server.Handler.handle(h)                           # no exception
    assert capsys.readouterr().err == ""


def test_answer_to_a_screen_that_went_away_is_dropped_quietly():
    class Gone:
        def write(self, data):
            raise ConnectionResetError
    h = server.Handler.__new__(server.Handler)
    h.wfile, h.request_version, h._headers_buffer = Gone(), "HTTP/1.1", []
    h.send_response = h.send_header = h.end_headers = lambda *a: None
    h._json(200, {"ok": True})                         # no exception


def test_saving_an_alarm_clears_an_earlier_silence(srv):
    """Silence Saturday's 6:25 alarm, then set a new one for 6:35 the same evening: it must still ring."""
    post(srv, "/api/alarm/settings", {"enabled": True, "time": "18:25", "days": ["sat"], "glow_minutes": 10})
    assert post(srv, "/api/alarm/silence", {})[1]["mode"] == "night"
    code, a = post(srv, "/api/alarm/settings", {"enabled": True, "time": "18:35", "days": ["sat"], "glow_minutes": 10})
    assert a["mode"] == "glow" and a["next"].startswith("2026-11-28T18:35")


def test_kid_screens_cant_read_the_zip_or_outside_times(srv):
    f = get(srv, "/api/settings")[1]
    assert f["locked"] and f["zip"] == "" and f["outside_times"] == [] and f["alarm"]["time"] == "07:00"
    full = gu(srv, do="settings")[1]
    assert full["zip"] == "64105" and full["outside_times"] == ["07:30", "12:00", "15:15"]
    post(srv, "/api/demo/reset", {"configured": False})
    assert "locked" not in get(srv, "/api/settings")[1]                 # first start: no PIN to ask for


def test_a_pass_whose_start_moved_still_counts_once(srv, monkeypatch):
    """Fresh orbit data (or the lookback sliding into a pass) can move its listed start by minutes."""
    real = m01_levels.recent_passes
    body = {"form": "station", "pass": "2026-11-27T17:51-06:00", "fades": True, "to": "NE"}
    assert post(srv, "/api/log", body)[1]["counted"]
    moved = lambda s, now: [x | {"start": "2026-11-27T17:53-06:00"} if x["start"] == "2026-11-27T17:51-06:00" else x for x in real(s, now)]
    monkeypatch.setattr(m01_levels, "recent_passes", moved)
    again = post(srv, "/api/log", body | {"pass": "2026-11-27T17:53-06:00"})[1]
    assert again["ok"] and not again["counted"]


def test_night_achievements_are_shown_and_told_again_in_the_morning(srv, monkeypatch):
    for t in ("m01-l1-alarm",):
        gu(srv, do="mark", task=t)
    monkeypatch.setattr(clock, "now", lambda: DEMO_NOW + timedelta(hours=4))     # 10:30 PM
    out = post(srv, "/api/saw", {"what": "apod"})[1]
    post(srv, "/api/saw", {"what": "calendar"})
    p = get(srv, "/api/progress")[1]
    assert "e0:star:1:1" in [n["id"] for n in p["news"]]                    # still news for the morning report


def test_status_gives_the_screen_every_missions_name_from_the_kit(srv):
    names = get(srv, "/api/status")[1]["names"]
    assert len(names) == 12 and names[0] == "Sky Command" and names[11] == "Fox Hunt"


def test_re_saving_the_same_alarm_keeps_it_silenced(srv):
    alarm = {"enabled": True, "time": "18:25", "days": ["sat"], "glow_minutes": 10}
    post(srv, "/api/alarm/settings", alarm)
    assert post(srv, "/api/alarm/silence", {})[1]["mode"] == "night"
    assert post(srv, "/api/alarm/settings", alarm)[1]["mode"] == "night"          # unchanged: still silenced


def test_restored_events_that_would_break_progress_are_dropped(srv, tmp_path, monkeypatch):
    monkeypatch.setenv("SKYWAVE_USB", str(tmp_path))
    (tmp_path / "S").mkdir()
    t = "2026-11-20T01:00:00+00:00"
    events = [{"id": "p1", "t": t, "kind": "plan", "key": "2026-11-28T18:40"},                 # no time zone: dropped
              {"id": "p2", "t": "2026-11-20T01:00:00", "kind": "seen", "ids": []},              # no time zone: dropped
              {"id": "c1", "t": t, "kind": "catch", "counter": "station-sightings", "key": "not a time"},
              {"id": "c2", "t": t, "kind": "catch", "counter": "station-sightings", "key": "2026-11-27T17:51-06:00"},
              {"id": "c3", "t": t, "kind": "catch", "counter": "station-sightings", "key": "2026-11-27T17:53-06:00"},
              {"id": "p3", "t": t, "kind": "plan", "key": "2026-11-27T17:50-06:00"}]
    (tmp_path / "S" / "skywave-logbook-2026-11-20.json").write_text(json.dumps({"skywave_logbook": 1, "events": events}))
    f = gu(srv, do="restore")[1]["confirm"]
    assert gu(srv, do="restore", file=f)[1]["say"].endswith(": 4 new entries.")
    code, p = get(srv, "/api/progress")
    assert code == 200
    # one pass, listed 2 minutes apart in two backups: one sighting; the odd key isn't a pass at all
    assert next(c for c in p["logbook"]["yours"] if c["id"] == "station-sightings")["count"] == 1


def test_silencing_during_the_glow_isnt_the_level_1_task(srv):
    """The task is "silence it when it rings": at 6:30 a 6:35 alarm is still glowing."""
    post(srv, "/api/alarm/settings", {"enabled": True, "time": "18:35", "days": ["sat"], "glow_minutes": 10})
    post(srv, "/api/alarm/silence", {})
    assert task(get(srv, "/api/progress")[1], "m01-l1-alarm")["progress"] == [1, 2]      # saved, not silenced-ringing


def test_a_new_explorer_doesnt_get_the_last_ones_reminder(srv, monkeypatch):
    post(srv, "/api/log", {"form": "plan", "pass": "2026-11-28T18:40-06:00"})
    gu(srv, do="new-explorer")
    monkeypatch.setattr(clock, "now", lambda: DEMO_NOW + timedelta(minutes=8))
    assert get(srv, "/api/progress")[1]["reminder"] is None


def test_a_write_protected_stick_can_still_be_restored_from(srv, tmp_path, monkeypatch):
    monkeypatch.setenv("SKYWAVE_USB", str(tmp_path))
    stick = tmp_path / "LOCKED"
    stick.mkdir()
    good = {"id": "a1", "t": "2026-11-20T01:00:00+00:00", "kind": "catch", "counter": "planets-seen", "key": "Mars"}
    (stick / "skywave-logbook-2026-11-20.json").write_text(json.dumps({"skywave_logbook": 1, "events": [good]}))
    stick.chmod(0o555)
    try:
        assert gu(srv, do="export") == (400, {"error": "Plug in a USB stick, then try again."})   # can't write there
        f = gu(srv, do="restore")[1]["confirm"]
        assert gu(srv, do="restore", file=f)[1]["say"].endswith(": 1 new entries.")
    finally:
        stick.chmod(0o755)


def test_the_backup_keeps_events_this_version_cant_read(srv, tmp_path, monkeypatch):
    """After a downgrade, a newer version's events are still on the card; the backup must carry them on."""
    monkeypatch.setenv("SKYWAVE_USB", str(tmp_path))
    (tmp_path / "S").mkdir()
    newer = {"id": "n1", "t": "2026-11-20T01:00:00+00:00", "kind": "radio", "freq": 7074}
    play.log().merge_in([newer])
    assert gu(srv, do="export")[0] == 200
    data = json.loads(next((tmp_path / "S").iterdir()).read_text())
    assert newer in data["events"]


def test_a_day_online_that_couldnt_be_written_is_tried_again(monkeypatch):
    play.reset()
    s = server.settings()
    real, calls = play.log().add, []

    def busy_once(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise sqlite3.OperationalError("database is locked")
        return real(*a, **k)
    monkeypatch.setattr(play.log(), "add", busy_once)
    now = datetime(2026, 11, 28, 18, 30, tzinfo=timezone.utc)
    with pytest.raises(sqlite3.OperationalError):
        play.note_online(now, s)
    play.note_online(now, s)
    assert progress.catches(play.log().events(), "days-online") == {now.astimezone(play.place(s).zone).date().isoformat()}
    play.reset()
