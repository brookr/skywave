"""Settings on the device, the clock, and the offline ZIP lookup."""
import json
from datetime import datetime, timezone

import pytest

from skywave_center import clock, zipgeo
from skywave_center.config import Alarm, Settings


def test_defaults_have_every_share_network_off():
    s = Settings()
    assert s.lat is None and not any(s.share.values())
    assert s.alarm.glow_minutes == 10 and s.alarm.days == ["mon", "tue", "wed", "thu", "fri"]


def test_defaults_are_not_shared_between_instances():
    a, b = Settings(), Settings()
    a.alarm.days.append("sat")
    a.share["adsb"] = True
    assert b.alarm.days == ["mon", "tue", "wed", "thu", "fri"] and not b.share["adsb"]


def test_save_and_load_round_trip(tmp_path):
    p = tmp_path / "sub" / "settings.json"
    s = Settings(zip="64105", lat=39.1, lon=-94.6, place="Somewhere", alarms=[Alarm(time="06:15", days=["sat"]), Alarm(id=3, time="09:00", days=["sun"], sound="birds")], runs="cold")
    s.save(p)
    assert Settings.load(p) == s


def test_missing_file_gives_defaults(tmp_path):
    assert Settings.load(tmp_path / "nope.json") == Settings()


def test_partial_file_fills_in_defaults(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"zip": "64105", "lat": 39.1, "lon": -94.6, "alarm": {"time": "06:00"}}))
    s = Settings.load(p)
    assert s.alarm.time == "06:00" and s.alarm.glow_minutes == 10 and s.outside_times == Settings().outside_times


def test_unknown_keys_from_a_newer_version_are_ignored(tmp_path):
    """A settings file written by a newer app version must not stop the screen from starting."""
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"zip": "64105", "lat": 39.1, "lon": -94.6, "brightness": 3, "alarm": {"time": "06:00", "snooze": 9}}))
    s = Settings.load(p)
    assert s.zip == "64105" and s.alarm.time == "06:00"


@pytest.mark.parametrize("text", ["", "{not json", "[]", "null"])
def test_corrupt_file_gives_defaults_instead_of_crashing(tmp_path, text):
    p = tmp_path / "s.json"
    p.write_text(text)
    assert Settings.load(p) == Settings()


# ---------- clock ----------

def test_clock_frozen_by_env(monkeypatch):
    monkeypatch.setenv("SKYWAVE_NOW", "2026-11-28T18:30:00-06:00")
    assert clock.now() == datetime(2026, 11, 29, 0, 30, tzinfo=timezone.utc)
    assert clock.now().tzinfo == timezone.utc


def test_clock_live(monkeypatch):
    monkeypatch.delenv("SKYWAVE_NOW", raising=False)
    before = datetime.now(timezone.utc)
    assert before <= clock.now() <= datetime.now(timezone.utc)


# ---------- ZIP lookup ----------

ZCTA = ("GEOID\tALAND\tAWATER\tALAND_SQMI\tAWATER_SQMI\tINTPTLAT\tINTPTLONG                                                                                                               \n"
        "00601\t166847909\t799292\t64.42\t0.309\t18.180555\t-66.749961                                                                                                                \n"
        "64105\t2939436\t300929\t1.135\t0.116\t39.105935\t-94.590843                                                                                                               \n")


@pytest.fixture
def table(tmp_path):
    p = tmp_path / "zcta.txt"
    p.write_text(ZCTA)
    return p


@pytest.mark.parametrize("typed,expected", [
    ("64105", (39.105935, -94.590843)), (" 64105 ", (39.105935, -94.590843)), ("64105-1234", (39.105935, -94.590843)),
    ("00601", (18.180555, -66.749961)), ("99999", None), ("", None), ("6410", None),
])
def test_zip_lookup(table, typed, expected):
    assert zipgeo.lookup(typed, table) == expected


def test_zip_lookup_without_table(tmp_path):
    assert zipgeo.lookup("64105", tmp_path / "missing.txt") is None


def test_alarm_null_or_odd_gives_default_alarm(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"zip": "64105", "alarm": None}))
    assert Settings.load(p).alarm == Alarm()


def test_save_leaves_no_temp_file(tmp_path):
    p = tmp_path / "settings.json"
    Settings(zip="1").save(p)
    Settings(zip="2").save(p)
    assert [f.name for f in tmp_path.iterdir()] == ["settings.json"] and Settings.load(p).zip == "2"


@pytest.mark.parametrize("bad,field,default", [
    ({"alarm": {"days": None}}, "alarm.days", ["mon", "tue", "wed", "thu", "fri"]),
    ({"alarm": {"days": ["monday"]}}, "alarm.days", ["mon", "tue", "wed", "thu", "fri"]),
    ({"alarm": {"time": "6:45 AM"}}, "alarm.time", "07:00"),
    ({"alarm": {"time": "24:00"}}, "alarm.time", "07:00"),
    ({"alarm": {"glow_minutes": "10"}}, "alarm.glow_minutes", 10),
    ({"alarm": {"enabled": "yes"}}, "alarm.enabled", True),
    ({"timezone": "Central"}, "timezone", "America/Chicago"),
    ({"outside_times": ["7:30"]}, "outside_times", ["07:30", "12:00", "15:15"]),
    ({"runs": "freezing"}, "runs", "normal"),
    ({"lat": "39.1", "lon": -94.6}, "lat", None),
    ({"lat": 39.1, "lon": 500}, "lat", None),
    ({"share": {"adsb": "true"}}, "share", {"adsb": False, "cwop": False, "sondehub": False, "wsprnet": False}),
])
def test_one_bad_value_falls_back_to_its_default(tmp_path, bad, field, default):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"zip": "64105", "lat": 39.1, "lon": -94.6} | bad))
    s = Settings.load(p)
    obj = s
    for part in field.split("."):
        obj = getattr(obj, part)
    assert obj == default
    assert s.zip == "64105"


def test_good_values_survive_cleaning(tmp_path):
    p = tmp_path / "s.json"
    good = Settings(zip="99701", lat=64.84, lon=-147.72, timezone="America/Anchorage", runs="warm",
                    alarms=[Alarm(enabled=False, time="23:59", days=["sat", "sun"], glow_minutes=0, sound="morse")], outside_times=["00:00"])
    good.save(p)
    assert Settings.load(p) == good


def test_saved_settings_are_private_to_the_user(tmp_path):
    import os, stat
    p = tmp_path / "settings.json"
    old = os.umask(0o022)
    try:
        Settings(zip="64105", lat=39.1, lon=-94.6).save(p)
    finally:
        os.umask(old)
    assert stat.S_IMODE(p.stat().st_mode) == 0o600


def test_concurrent_saves_dont_collide(tmp_path):
    import threading
    p = tmp_path / "settings.json"
    errs = []

    def save(i):
        try:
            for _ in range(20):
                Settings(zip=str(i)).save(p)
        except Exception as e:
            errs.append(e)
    ts = [threading.Thread(target=save, args=(i,)) for i in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert errs == [] and Settings.load(p).zip in {"0", "1", "2", "3"}


# ---------- several alarms ----------

def test_settings_from_before_several_alarms_become_the_first(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"zip": "64105", "alarm": {"time": "06:00", "days": ["sat"]}}))
    s = Settings.load(p)
    assert s.alarms == [Alarm(time="06:00", days=["sat"])] and s.alarm is s.alarms[0]


def test_alarm_lists_are_cleaned(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"alarms": [{"id": 2, "time": "06:00"}, {"id": 2, "time": "07:00"}, "junk", {"id": 77, "sound": "x"},
                                        {}, {}, {}, {}]}))
    s = Settings.load(p)
    assert [(a.id, a.time) for a in s.alarms] == [(2, "06:00"), (3, "07:00"), (1, "07:00"), (4, "07:00"), (5, "07:00")]   # the 77 became 1; the second 2 a free id
    assert s.alarms[2].sound == "chimes"


def test_no_alarms_at_all(tmp_path):
    p = tmp_path / "s.json"
    Settings(alarms=[]).save(p)
    s = Settings.load(p)
    assert s.alarms == [] and not s.alarm.enabled
