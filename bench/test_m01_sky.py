"""Bench tests for Mission 1, Sky Command.

They run the real app code against the recorded demo day in apps/demo-data, with the clock frozen.
Guide steps name these tests in their `bench:` field; tools/check.py makes sure every named test exists,
so a "check it works" line in the guide always has a test that proves the code does that.
"""
import json
import threading
import urllib.request
from datetime import datetime
from http.server import ThreadingHTTPServer
from zoneinfo import ZoneInfo

import pytest

from skywave_center import alarm, feeds, gear, sky
from skywave_center.config import Alarm
from skywave_center.missions import m01_sky
from skywave_center.server import Handler, settings

CHI = ZoneInfo("America/Chicago")


@pytest.fixture
def s():
    return settings()


def test_moon_row_teaches_phase_names(s, demo_now):
    row = sky.moon_row(demo_now, m01_sky.place(s))
    assert [r["name"] for r in row] == ["Waxing gibbous", "Full moon", "Waning gibbous", "Last quarter", "Waning crescent"]
    assert row[2]["today"] and 0.6 < row[2]["illumination"] < 0.9


def test_phase_names_cover_all_eight():
    p = sky.Place(39.1, -94.6, "America/Chicago")
    start = datetime(2026, 11, 1, 21, tzinfo=CHI)
    names = {sky.phase_name(start.replace(day=d)) for d in range(1, 31)}
    assert names == set(sky.PHASES8)


def test_calendar_is_always_five_weeks(s, demo_now):
    cal = m01_sky.calendar_screen(s, demo_now)
    days = cal["days"]
    assert len(days) == 35
    first = datetime.fromisoformat(days[0]["date"])
    assert first.weekday() == 6                                    # starts on a Sunday
    today = [d for d in days if d["today"]]
    assert len(today) == 1 and 7 <= days.index(today[0]) < 14     # this week is the second row
    assert "meteor" in next(d for d in days if d["date"] == "2026-12-14")["events"]   # Geminids
    assert any("rocket" in d["events"] for d in days)


def test_planets_and_space_station(s, demo_now):
    screen = m01_sky.sky_screen(s, demo_now)
    assert any(p["name"] == "Saturn" for p in screen["planets"])
    assert screen["iss"], "no visible space station pass in the next 3 days"
    assert screen["meteors"][0]["name"] == "Geminids"


def test_space_station_hides_with_old_orbit(s, demo_now):
    tle = feeds.iss_tle()
    later = demo_now.replace(year=demo_now.year + 1)
    assert sky.iss_passes(later, m01_sky.place(s), tle) == []


def test_nasa_picture_parses():
    a = feeds.apod()
    assert a and a["title"] and a["media_type"] == "image" and a["url"].startswith("https://")
    assert "<" not in a["explanation"]


def test_gear_up_rules():
    def hours(temp, rain=0, sky_words="Sunny", wind="5 mph"):
        return [{"start": "2026-11-30T07:00:00-06:00", "temp_f": temp, "wind": wind, "rain_chance": rain, "sky": sky_words}]
    t = [datetime(2026, 11, 30, 7, 30, tzinfo=CHI)]
    assert "winter coat" in gear.gear_up(hours(28), t)["items"]
    assert gear.gear_up(hours(45), t)["items"] == ["warm jacket"]
    assert "raincoat" in gear.gear_up(hours(55, rain=60, sky_words="Rain Likely"), t)["items"]
    assert "snow boots" in gear.gear_up(hours(30, rain=70, sky_words="Snow"), t)["items"]
    assert gear.gear_up(hours(52), t, runs="cold")["items"] == ["warm jacket"]      # runs cold: 52 feels like 47
    assert gear.gear_up(hours(52), t)["items"] == ["hoodie"]


def test_gear_up_from_forecast(s, demo_now):
    g = m01_sky.gear_screen(s, demo_now)
    assert g["items"] and g["headline"].startswith("Gear up:")
    assert g["for"] == "2026-11-29" and g["chip"].endswith("TOMORROW")      # after 4 PM it's about tomorrow


def test_alarm_any_time_with_glow():
    a = Alarm(time="06:45", days=["mon"], glow_minutes=10)
    mon = lambda h, m: datetime(2026, 11, 30, h, m, tzinfo=CHI)
    assert alarm.state(a, mon(6, 30), "America/Chicago")["mode"] == "night"
    glow = alarm.state(a, mon(6, 40), "America/Chicago")
    assert glow["mode"] == "glow" and glow["progress"] == 0.5
    assert alarm.state(a, mon(6, 45), "America/Chicago")["mode"] == "ring"
    assert alarm.state(a, mon(6, 45), "America/Chicago", silenced="2026-11-30")["mode"] == "night"
    assert alarm.state(a, datetime(2026, 12, 1, 6, 40, tzinfo=CHI), "America/Chicago")["mode"] == "night"   # Tuesday: off


def test_server_answers_every_mission_1_screen():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        for path in m01_sky.MANIFEST["api"]:
            with urllib.request.urlopen(base + path) as r:
                assert r.status == 200 and json.loads(r.read())
        with urllib.request.urlopen(base + "/") as r:
            assert b"Sky Command" in r.read()
    finally:
        srv.shutdown()
