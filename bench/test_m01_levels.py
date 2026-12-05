"""Bench tests for Mission 1's levels and logbook (kit/missions/01-sky-command.yaml `levels:`, kit/logbook.yaml).

Each level task and each counter names the test here that proves Command Center checks or counts it the way
the guide says. They run on the recorded demo day: 6:30 PM on Sat 28 Nov 2026 in Kansas City.

Answers come from outside the code where they can. JPL Horizons (observer at 39.0997 N, 94.5786 W, apparent,
refracted, fetched 29 Nov 2026):
- Moon, 7:30 AM CST: 28 Nov az 263.9 alt 42.4 (W); 29 Nov az 247.0 alt 49.5 (WSW); 30 Nov az 226.4 alt 53.2 (SW).
- Saturn, 6:30 PM CST 28 Nov: az 139.8 alt 44.2 (SE).
- Sun, 2:00 PM CST 28 Nov: alt 23.9 (daylight: no planet hunting).
Space station passes are from the recorded CelesTrak orbit, as the guide's demo shows them.
"""
from datetime import datetime, timedelta

import pytest

from skywave_center import progress
from skywave_center.config import Settings
from skywave_center.missions import m01_levels as L
from skywave_center.server import settings

MORNING = 660            # minutes before the demo moment: 7:30 AM
HALFWAY = 2              # the "halfway up" pointing picture (30-55 degrees)
KIT = progress.load_kit()


@pytest.fixture
def s():
    return settings()


@pytest.fixture
def log():
    return progress.Log(None)


def done(task, log, s, now=datetime.fromisoformat("2026-11-28T18:30:00-06:00")):
    """Whether the task counts as done, the way the screen works it out (counters and targets from the YAML)."""
    m = progress.mission_state(KIT["missions"][1], L.TASKS, progress.explorer_events(log.events()), s, now, light=True)
    return next(t for lv in m["levels"] for t in lv["tasks"] if t["id"] == task)["done"]


def form(name, log, s, now, **body):
    return L.FORMS[name](progress.explorer_events(log.events()), log, s, now, body)


def moon(log, s, now, angle=HALFWAY, facing="W", minutes_ago=MORNING):
    return form("moonspot", log, s, now, minutes_ago=minutes_ago, angle=angle, facing=facing)


# ---------- level 1: Command Center sees it ----------

def test_l1_setup_task(s, log):
    assert done("m01-l1-setup", log, s)
    assert not done("m01-l1-setup", log, Settings())          # no ZIP code yet


def test_l1_alarm_task(s, log, demo_now):
    log.add("saw", demo_now, what="alarm-saved")
    assert not done("m01-l1-alarm", log, s)
    assert L.TASKS["m01-l1-alarm"].progress(log.events(), s) == (1, 2)
    log.add("saw", demo_now, what="alarm-silenced")
    assert done("m01-l1-alarm", log, s)


def test_l1_tour_task(s, log, demo_now):
    log.add("saw", demo_now, what="apod")
    assert not done("m01-l1-tour", log, s)
    assert L.TASKS["m01-l1-tour"].extra(log.events(), s, demo_now) == {"panel": "moonRow"}   # spotlight moves on
    log.add("saw", demo_now, what="calendar")
    assert done("m01-l1-tour", log, s)


# ---------- level 2: checked against the real sky ----------

def test_moonspotting_check(s, log, demo_now):
    """7:30 AM: the moon was 42 degrees up in the west. "Halfway up" facing W (or NW/SW) counts."""
    wrong = moon(log, s, demo_now, angle=1)
    assert not wrong["ok"] and wrong["say"] == "Not quite. Look again, then try once more."
    right = moon(log, s, demo_now, facing="SW")                 # one compass point off still counts
    assert right["ok"] and right["counted"] and "halfway up (about 42 degrees), in the west" in right["say"]
    # three mornings (Horizons: 49.5 degrees WSW, 53.2 degrees SW) and the why question finish the task
    for day, facing in ((1, "SW"), (2, "SW")):
        assert moon(log, s, demo_now + timedelta(days=day), facing=facing)["counted"]
    assert not done("m01-l2-moon", log, s)
    log.add("why", demo_now, task="m01-l2-moon", key="2026-11-28", ok=True)
    assert done("m01-l2-moon", log, s)


def test_moonspotting_needs_the_right_direction_too(s, log, demo_now):
    got = moon(log, s, demo_now, facing="E")                     # right height, wrong side of the sky
    assert not got["ok"] and not progress.catches(log.events(), "moonspotting")


def test_moonspotting_below_the_horizon_and_near_new_moon(s, log, demo_now):
    below = moon(log, s, demo_now, angle=1, minutes_ago=0)       # 6:30 PM: it hasn't risen
    assert not below["ok"] and below["say"] == "At that time it was below the horizon. Check the time you looked. Look again, then try once more."
    assert len([e for e in log.events() if e["kind"] == "try"]) == 1          # probing for a time costs a try
    new_moon = datetime.fromisoformat("2026-12-09T07:00:00-06:00")
    near = moon(log, s, new_moon, minutes_ago=0)
    assert not near["ok"] and "new moon" in near["say"]


def test_moonspotting_two_tries_a_night_and_no_answer_shown(s, log, demo_now):
    assert moon(log, s, demo_now, angle=4)["say"] == "Not quite. Look again, then try once more."
    second = moon(log, s, demo_now, angle=0)
    assert second["final"] and "degrees" not in second["say"] and "two tries for tonight" in second["say"]
    blocked = moon(log, s, demo_now)                             # the right answer, too late
    assert not blocked["ok"] and "two tries" in blocked["say"]
    # picking a different "when I looked" doesn't get fresh tries: tries count by when you log
    assert not moon(log, s, demo_now, minutes_ago=MORNING + 60)["ok"]
    assert not progress.catches(log.events(), "moonspotting")
    assert moon(log, s, demo_now + timedelta(days=1))["counted"]           # tomorrow is a new night


def test_moonspotting_one_look_logged_twice_counts_once(s, log):
    """11:55 AM and 12:05 PM fall in different "nights" (they turn over at noon), but they're one look.
    1 Dec, a setting last-quarter moon in the west (Horizons 11:55 AM: az 265.9, alt 10.4)."""
    noonish = datetime.fromisoformat("2026-12-01T12:30:00-06:00")
    first = moon(log, s, noonish, minutes_ago=35, angle=0)
    assert first["counted"], first
    again = moon(log, s, noonish, minutes_ago=25, angle=0)
    assert again["ok"] and not again["counted"]


def test_planet_check(s, log, demo_now):
    """Saturn at 6:30 PM: 44 degrees up in the south-east."""
    assert not form("planet", log, s, demo_now, planet="Saturn", minutes_ago=0, angle=HALFWAY, facing="N")["ok"]
    got = form("planet", log, s, demo_now, planet="Saturn", minutes_ago=0, angle=HALFWAY, facing="SE")
    assert got["ok"] and got["counted"] and "Saturn" in got["say"]
    assert done("m01-l2-planet", log, s)
    assert not form("planet", log, s, demo_now, planet="Pluto", minutes_ago=0, angle=HALFWAY, facing="SE")["ok"]


def test_planet_in_daylight_doesnt_count(s, log, demo_now):
    """2 PM, the sun 24 degrees up: too bright to find a planet, whatever you answer."""
    got = form("planet", log, s, demo_now, planet="Venus", minutes_ago=270, angle=1, facing="S")
    assert not got["ok"] and got["say"].startswith("The sky was still too bright then")


def test_station_check(s, log, demo_now):
    """Yesterday's 5:51 PM pass came from the NW and faded out in the NE, going into Earth's shadow."""
    assert not form("station", log, s, demo_now, **{"pass": "2026-11-27T17:51-06:00", "fades": True, "to": "S"})["ok"]
    again = form("station", log, s, demo_now, **{"pass": "2026-11-27T17:51-06:00", "fades": True, "to": "NE"})
    assert not again["ok"] and again["final"] and "already answered" in again["say"]           # one go per pass
    # the 7:28 PM pass rose and faded in the north-west: N is one compass point off, and counts
    got = form("station", log, s, demo_now, **{"pass": "2026-11-27T19:28-06:00", "fades": True, "to": "N"})
    assert got["ok"] and got["counted"]
    assert done("m01-l2-station", log, s)


def test_station_that_reaches_the_horizon(s, log):
    """1 Dec, 5:52 PM: still sunlit as it sets in the south-east. "Faded out" is the wrong answer here."""
    after = datetime.fromisoformat("2026-12-01T18:30:00-06:00")
    got = form("station", log, s, after, **{"pass": "2026-12-01T17:52-06:00", "fades": True, "to": "SE"})
    assert not got["ok"] and "stayed bright all the way to the horizon in the south-east" in got["say"]
    assert form("station", progress.Log(None), s, after, **{"pass": "2026-12-01T17:52-06:00", "fades": False, "to": "SE"})["counted"]


# ---------- level 3 ----------

def test_full_moon_prediction(s, log, demo_now):
    """From 28 Nov 2026 the next full moon is 23 Dec (local), and the one after it 22 Jan 2027 (USNO: 24 Dec
    01:28 UTC and 22 Jan 2027, both full moons)."""
    assert L.predict_target(demo_now, L.place(s).zone)[1].isoformat() == "2027-01-22"
    got = form("predict", log, s, demo_now, date="2027-01-21")
    assert got["ok"] and "Jan 22" in got["say"]
    assert done("m01-l3-full-moon", log, s)
    again = form("predict", log, s, demo_now, date="2027-01-22")
    assert not again["ok"] and "already predicted" in again["say"]


def test_full_moon_prediction_too_far_off(s, log, demo_now):
    got = form("predict", log, s, demo_now, date="2027-01-25")
    assert not got["ok"] and got["final"] and "29 and a half days" in got["say"]
    assert not done("m01-l3-full-moon", log, s)


def test_planned_pass(s, log, demo_now):
    """Plan tonight's 6:40 PM pass before it happens, then log it after: the task is done. It went over almost
    straight up (80 degrees) from the NW and faded out in the NW."""
    assert form("plan", log, s, demo_now, **{"pass": "2026-11-28T18:40-06:00"})["ok"]
    after = demo_now + timedelta(minutes=20)
    assert form("station", log, s, after, **{"pass": "2026-11-28T18:40-06:00", "fades": True, "to": "NW"})["counted"]
    assert done("m01-l3-plan-pass", log, s)


def test_planned_pass_still_matches_after_fresh_orbit_data(s, log, demo_now):
    """New orbit data moved the pass a minute: still the pass the kid planned (within 10 minutes is one pass)."""
    log.add("plan", demo_now, task="m01-l3-plan-pass", key="2026-11-28T18:41-06:00")
    log.add("catch", demo_now + timedelta(minutes=20), counter="station-sightings", key="2026-11-28T18:40-06:00")
    assert done("m01-l3-plan-pass", log, s)
    far = progress.Log(None)
    far.add("plan", demo_now, task="m01-l3-plan-pass", key="2026-11-28T18:55-06:00")     # 15 minutes: another pass
    far.add("catch", demo_now + timedelta(minutes=20), counter="station-sightings", key="2026-11-28T18:40-06:00")
    assert not done("m01-l3-plan-pass", far, s)


def test_planning_after_the_pass_doesnt_count(s, log, demo_now):
    log.add("catch", demo_now, counter="station-sightings", key="2026-11-28T18:40-06:00")
    log.add("plan", demo_now + timedelta(hours=1), task="m01-l3-plan-pass", key="2026-11-28T18:40-06:00")
    assert not done("m01-l3-plan-pass", log, s)


# ---------- the logbook ----------

def test_moonspotting_counts_once_a_night(s, log, demo_now):
    assert moon(log, s, demo_now)["counted"]
    again = moon(log, s, demo_now, minutes_ago=MORNING - 30)          # 8 AM, same look
    assert again["ok"] and not again["counted"]
    assert L.night_of(demo_now - timedelta(minutes=MORNING), L.place(s).zone) == "2026-11-27"   # last night's moon
    assert len(progress.catches(log.events(), "moonspotting")) == 1


def test_station_sightings_count_once_a_pass(s, log, demo_now):
    body = {"pass": "2026-11-27T17:51-06:00", "fades": True, "to": "NE"}
    assert form("station", log, s, demo_now, **body)["counted"]
    again = form("station", log, s, demo_now, **body)
    assert again["ok"] and not again["counted"]
    assert len(progress.catches(log.events(), "station-sightings")) == 1


def test_planets_seen_count_each_planet_once(s, log, demo_now):
    assert form("planet", log, s, demo_now, planet="Saturn", minutes_ago=0, angle=HALFWAY, facing="SE")["counted"]
    again = form("planet", log, s, demo_now + timedelta(days=1), planet="Saturn", minutes_ago=0, angle=HALFWAY, facing="SE")
    assert again["ok"] and not again["counted"] and "different planet" in again["say"]
    assert progress.catches(log.events(), "planets-seen") == {"Saturn"}


def test_days_online_counts_once_a_day(s, demo_now, monkeypatch):
    from skywave_center import play
    play.reset()
    for minutes in (0, 60, 300):                     # 6:30, 7:30 and 11:30 PM: one day
        play.note_online(demo_now + timedelta(minutes=minutes), s)
    play.note_online(demo_now + timedelta(hours=6), s)      # 12:30 AM the next day
    assert progress.catches(play.log().events(), "days-online") == {"2026-11-28", "2026-11-29"}
    play._state["online"] = set()                     # the app restarted: still once a day
    play.note_online(demo_now, s)
    assert len(progress.catches(play.log().events(), "days-online")) == 2
    play.reset()
