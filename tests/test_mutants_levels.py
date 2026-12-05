"""Edges that mutation testing found untested in the levels, logbook and grown-up code (tools/mutation.py).

Each test pins one boundary or one rule a surviving mutant changed without any other test noticing.
"""
import json
import threading
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer

import pytest

from skywave_center import play, progress, server, setup
from skywave_center.config import Settings
from skywave_center.missions import m01_levels as L
from skywave_center.progress import Task
from tests.test_setup import GOOD, ZCTA

NOW = datetime.fromisoformat("2026-11-28T18:30:00-06:00")
GEMINIDS = datetime.fromisoformat("2026-12-14T21:00:00-06:00")


@pytest.fixture
def s():
    return server.settings()


@pytest.fixture
def log():
    return progress.Log(None)


def form(name, log, s, now, **body):
    return L.FORMS[name](progress.explorer_events(log.events()), log, s, now, body)


# ---------- the why question ----------

LEVELS = [lv for m in progress.load_kit()["missions"].values() for lv in m["levels"]]


def why(log, s, now, choice):
    return L.why(progress.explorer_events(log.events()), log, s, now, {"task": "m01-l2-moon", "choice": choice}, LEVELS)


def test_why_answers_must_be_one_of_the_choices(s, log):
    assert why(log, s, NOW, 3) == {"ok": False, "say": "Pick an answer."}         # 3 choices: 0, 1, 2
    assert why(log, s, NOW, -1)["say"] == "Pick an answer."
    assert not log.events()


def test_why_right_answer(s, log):
    got = why(log, s, NOW, 1)
    assert got["ok"] and not got["final"] and got["say"].startswith("Yes! Half the moon")
    assert log.events()[-1] | {"id": "", "t": ""} == {"id": "", "t": "", "kind": "why", "task": "m01-l2-moon", "key": "2026-11-28", "ok": True}


def test_why_one_answer_a_night_then_tomorrow(s, log):
    assert why(log, s, NOW, 0)["final"]
    again = why(log, s, NOW, 1)
    assert again == {"ok": False, "final": True, "say": "You've answered tonight. Think it over, and try again tomorrow."}
    assert why(log, s, NOW + timedelta(days=1), 1)["ok"]
    other = progress.Log(None)
    other.add("why", NOW, task="m01-l2-planet", key="2026-11-28", ok=False)      # another task's answer doesn't block
    assert L.why(other.events(), other, s, NOW, {"task": "m01-l2-moon", "choice": 1}, LEVELS)["ok"]


def test_why_answered_needs_this_task_and_a_right_answer():
    m = progress.load_kit()["missions"][1]
    def answered(ev):
        return next(t for lv in progress.mission_state(m, L.TASKS, ev, Settings(lat=1.0, lon=1.0), NOW, light=True)["levels"]
                    for t in lv["tasks"] if t["id"] == "m01-l2-moon")["why"]["answered"]
    assert not answered([{"kind": "why", "task": "m01-l2-moon", "ok": False, "t": "x", "id": "1"}])
    assert not answered([{"kind": "why", "task": "m01-l2-planet", "ok": True, "t": "x", "id": "1"}])
    assert not answered([{"kind": "seen", "task": "m01-l2-moon", "ok": True, "t": "x", "id": "1"}])
    assert answered([{"kind": "why", "task": "m01-l2-moon", "ok": True, "t": "x", "id": "1"}])


# ---------- meteors, rockets, predictions, plans ----------

@pytest.mark.parametrize("n,ok", [(0, True), (500, True), (501, False), (-1, False), (True, False), ("12", False)])
def test_meteor_counts(s, log, n, ok):
    assert L.meteors([], log, s, GEMINIDS, {"count": n})["ok"] is ok


def test_meteor_count_is_logged_with_its_shower(s, log):
    L.meteors([], log, s, GEMINIDS, {"count": 0})
    e = log.events()[-1]
    assert (e["kind"], e["task"], e["shower"], e["count"]) == ("honor", "m01-l3-meteors", "Geminids", 0)


def test_meteors_off_peak_say_when_the_next_one_is(s, log):
    got = L.meteors([], log, s, NOW, {"count": 5})
    assert got == {"ok": False, "say": "Shooting star counts are for a shower's peak night. Next peak: the Geminids, Dec 14."}


@pytest.mark.parametrize("days,peak", [(-1, True), (0, True), (1, True), (2, False), (-2, False)])
def test_peak_night_window(s, days, peak):
    assert (L.peak_now(s, GEMINIDS + timedelta(days=days)) is not None) is peak


@pytest.mark.parametrize("after,ok", [(timedelta(0), True), (timedelta(hours=3), True), (timedelta(hours=3, seconds=1), False), (-timedelta(seconds=1), False)])
def test_rocket_window(monkeypatch, s, after, ok):
    t = NOW
    monkeypatch.setattr(L.feeds, "launches", lambda: [{"name": "TBD one", "net": "TBD"}, {"name": "Falcon 9", "net": t.isoformat()}])
    log = progress.Log(None)
    got = L.rocket([], log, s, t + after, {})
    assert got["ok"] is ok
    if ok:
        assert log.events()[-1]["task"] == "m01-l3-meteors" and log.events()[-1]["rocket"] == "Falcon 9"


def test_full_moon_two_days_off_is_a_miss(s, log):
    assert not form("predict", log, s, NOW, date="2027-01-20")["ok"]
    e = log.events()[-1]
    assert (e["task"], e["key"], e["guess"], e["ok"]) == ("m01-l3-full-moon", "2027-01-22", "2027-01-20", False)
    other = progress.Log(None)
    other.add("predict", NOW, task="m01-l3-full-moon", key="2026-12-23", guess="2026-12-23", ok=True)   # a different moon
    assert form("predict", other, s, NOW, date="2027-01-22")["ok"]


def test_cant_plan_a_pass_thats_starting_now(s, log, monkeypatch):
    start = datetime.fromisoformat("2026-11-28T18:40-06:00")
    assert not form("plan", log, s, start, **{"pass": "2026-11-28T18:40-06:00"})["ok"]
    assert form("plan", log, s, NOW, **{"pass": "2026-11-28T18:40-06:00"})["ok"]
    e = log.events()[-1]
    assert (e["kind"], e["task"], e["key"]) == ("plan", "m01-l3-plan-pass", "2026-11-28T18:40-06:00")


def test_pass_lists_mark_the_planned_one(s, log):
    log.add("plan", NOW, task="m01-l3-plan-pass", key="2026-11-29T17:52-06:00")
    log.add("saw", NOW, what="apod", key="2026-11-28T18:40-06:00")          # not a plan, even with a key
    up = L.pass_lists(log.events(), s, NOW)["upcoming"]
    assert [x["planned"] for x in up][:2] == [False, True]
    assert up[0]["label"] == "Sat 6:40 PM, from the north-west, very bright"


def test_a_pass_starting_this_minute_can_be_logged(s, monkeypatch):
    monkeypatch.setattr(L.feeds, "iss_tle", lambda: "tle")
    monkeypatch.setattr(L.sky, "iss_passes", lambda *a, **k: [{"start": "2026-11-28T18:40-06:00"}, {"start": "2026-11-28T18:41-06:00"}])
    at = datetime.fromisoformat("2026-11-28T18:40:00-06:00")
    assert [x["start"] for x in L.recent_passes(s, at)] == ["2026-11-28T18:40-06:00"]


# ---------- pointing ----------

def test_pointing_last_try_is_final_and_not_ok(s, log):
    first = form("moonspot", log, s, NOW, minutes_ago=660, angle=4, facing="W")
    assert not first["ok"] and "final" not in first
    second = form("moonspot", log, s, NOW, minutes_ago=660, angle=4, facing="W")
    assert second["ok"] is False and second["final"] is True
    third = form("moonspot", log, s, NOW, minutes_ago=660, angle=2, facing="W")
    assert third["ok"] is False and third["final"] is True
    tries = [e for e in log.events() if e["kind"] == "try"]
    assert [(e["task"], e["key"], e["ok"]) for e in tries] == [("m01-l2-moon", "moonspotting:2026-11-28", False)] * 2


def test_a_catch_says_which_task_and_when_you_looked(s, log):
    form("moonspot", log, s, NOW, minutes_ago=660, angle=2, facing="W")
    e = log.events()[-1]
    assert (e["counter"], e["key"], e["task"], e["at"]) == ("moonspotting", "2026-11-27", "m01-l2-moon", "2026-11-28T07:30-06:00")


@pytest.mark.parametrize("hours,counts", [(6, True), (5.9, False)])
def test_same_look_window(s, hours, counts):
    log = progress.Log(None)
    form("moonspot", log, s, NOW, minutes_ago=660, angle=2, facing="W")             # 7:30 AM on the 28th
    later = NOW + timedelta(hours=hours)
    got = form("moonspot", log, s, later, minutes_ago=660, angle=2 if hours < 6 else 3, facing="SW")
    assert bool(got.get("counted")) is counts or not got["ok"]


def test_other_counters_catches_dont_count_as_the_same_moon(s, log):
    log.add("catch", NOW, counter="planets-seen", key="Saturn", at="2026-11-28T07:30-06:00")
    assert form("moonspot", log, s, NOW, minutes_ago=660, angle=2, facing="W")["counted"]


@pytest.mark.parametrize("minutes,ok", [(1080, True), (1081, False)])
def test_lookback_is_18_hours(minutes, ok):
    assert (L.looked_at({"minutes_ago": minutes}, NOW) is not None) is ok
    assert L.looked_at({}, NOW) == NOW                       # no time given: just now


@pytest.mark.parametrize("hour,part", [(11, "morning"), (12, "afternoon"), (16, "afternoon"), (17, "evening")])
def test_part_of_day(hour, part):
    t = datetime(2026, 11, 28, hour, 59 if hour in (11, 16) else 0, tzinfo=L.place(Settings(lat=1, lon=1)).zone)
    assert L.part_of_day(t, t.tzinfo) == f"Sat {part}"


# ---------- passes, counting and reminders ----------

@pytest.mark.parametrize("a,b,same", [("2026-11-28T18:40-06:00", "2026-11-28T18:50-06:00", True),
                                      ("2026-11-28T18:40-06:00", "2026-11-28T18:51-06:00", False),
                                      ("soon", "2026-11-28T18:40-06:00", False), (None, "2026-11-28T18:40-06:00", False)])
def test_same_pass(a, b, same):
    assert L.same_pass(a, b) is same


def test_distinct_counts_clusters():
    keys = {"not a time", "2026-11-28T18:40-06:00", "2026-11-28T18:50-06:00", "2026-11-29T17:52-06:00", "2026-11-30T18:41-06:00"}
    assert progress.distinct(keys, 10) == 3                 # 18:40 and 18:50 are one pass; the odd key isn't a pass
    assert progress.distinct({"2026-11-28T18:40-06:00", "2026-11-28T18:51-06:00"}, 10) == 2
    assert progress.distinct({"2026-11-28T18:40", "2026-11-28T18:41-06:00"}, 10) == 1      # no zone: not counted
    assert progress.distinct({"a", "b"}, None) == 2


def test_count_uses_the_window_from_either_logbook_section():
    book = {"yours": [{"id": "x", "same_within_minutes": 10}], "station": [{"id": "y", "same_within_minutes": 10}]}
    ev = [{"kind": "catch", "counter": c, "key": k, "t": "t", "id": c + k} for c in "xy" for k in ("2026-11-28T18:40-06:00", "2026-11-28T18:45-06:00")]
    assert progress.count(ev, "x", book) == 1 and progress.count(ev, "y", book) == 1
    assert progress.count(ev, "x", None) == 2


def test_task_counts_use_the_window(s, log):
    for k in ("2026-11-27T17:51-06:00", "2026-11-27T17:53-06:00"):
        log.add("catch", NOW, counter="station-sightings", key=k)
    m = progress.full_state(progress.load_kit(), {1: L.TASKS}, log.events(), s, NOW, [1], light=True)["missions"][0]
    assert next(t for lv in m["levels"] for t in lv["tasks"] if t["id"] == "m01-l2-station")["progress"] == [1, 1]


@pytest.mark.parametrize("minutes,shown", [(0, True), (3, True), (3.02, False), (-0.02, False)])
def test_reminder_window(s, minutes, shown):
    start = datetime.fromisoformat("2026-11-28T18:40-06:00")
    ev = [{"kind": "catch", "key": "x"}, {"kind": "plan", "key": start.isoformat()}]
    assert (play.reminder(ev, start - timedelta(minutes=minutes), s) is not None) is shown


def test_station_round_numbers_go_by_tens():
    st = {"missions": [], "logbook": {"yours": [], "firsts": [], "station": [{"id": "d", "name": "Days online", "count": 100}]}}
    assert list(progress.achievements(st)) == ["station:d:10", "station:d:100"]


def test_firsts_say_their_name():
    st = {"missions": [], "logbook": {"yours": [], "station": [], "firsts": [{"id": "f", "name": "First plane", "got": True}]}}
    assert progress.achievements(st) == {"first:f": "First plane!"}


def test_records_only_count_their_own_catches():
    book = {"records": [{"id": "far", "mission": 1, "name": "Farthest", "status": "built"}]}
    ev = [{"kind": "catch", "record": "far", "value": 40, "label": "40 mi"}, {"kind": "catch", "record": "high", "value": 99},
          {"kind": "seen", "record": "far", "value": 500}, {"kind": "catch", "record": "far", "label": "no value"}]
    assert progress.logbook(book, ev, [], [1])["records"][0]["value"] == 40


def test_rank_star_comes_from_level_1():
    kit = progress.load_kit()
    s = Settings(lat=1.0, lon=1.0)
    ev = [{"kind": "mark", "task": t, "t": "x", "id": t} for t in ("m01-l1-setup", "m01-l1-alarm", "m01-l1-tour")]
    st = progress.full_state(kit, {1: L.TASKS}, ev, s, NOW, [1], light=True)
    assert st["missions"][0]["levels"][0]["star"] and not st["missions"][0]["levels"][1]["star"]


def test_marked_shows_only_when_not_earned_another_way():
    m = {"mission": 1, "name": "x", "icon": "moon", "levels": [{"level": 1, "name": "a", "tasks": [{"id": "a1", "text": "t", "evidence": "device"}]}]}
    ev = [{"kind": "mark", "task": "a1", "t": "x", "id": "1"}]
    earned = progress.mission_state(m, {"a1": Task(done=lambda e, s: True)}, ev, None, NOW)["levels"][0]["tasks"][0]
    assert earned["done"] and not earned["marked"]
    only = progress.mission_state(m, {"a1": Task(done=lambda e, s: False)}, ev, None, NOW)["levels"][0]["tasks"][0]
    assert only["done"] and only["marked"]
    neither = progress.mission_state(m, {"a1": Task(done=lambda e, s: False)}, [], None, NOW)["levels"][0]["tasks"][0]
    assert not neither["done"] and not neither["marked"]


def test_hints_get_the_settings_and_the_time(s):
    seen = {}
    m = {"mission": 1, "name": "x", "icon": "moon", "levels": [{"level": 1, "name": "a", "tasks": [
        {"id": "a1", "text": "t", "evidence": "checked", "needs": "sky", "alt": "or this"}]}]}
    impl = {"a1": Task(done=lambda e, st: False, progress=lambda e, st: seen.setdefault("p", st) and (0, 1),
                       chance=lambda st, now: seen.setdefault("c", (st, now)) and "soon")}
    row = progress.mission_state(m, impl, [], s, NOW)["levels"][0]["tasks"][0]
    assert seen["c"] == (s, NOW) and seen["p"] is s and row["chance"] == "soon"
    assert (row["needs"], row["alt"]) == ("sky", "or this")


# ---------- the server side of levels ----------

@pytest.fixture
def srv():
    server.demo_reset()
    sv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=sv.serve_forever, daemon=True).start()
    yield sv.server_address
    sv.shutdown()
    sv.server_close()
    server.demo_reset()


def post(addr, path, body):
    from tests.test_setup import post as p
    return p(addr, path, body)


@pytest.mark.parametrize("ids,code", [([], 400), (["a"] * 50, 200), (["a"] * 51, 400), (["x" * 99], 200), (["x" * 100], 400), ([3], 400)])
def test_news_seen_limits(srv, ids, code):
    assert post(srv, "/api/news/seen", {"ids": ids})[0] == code


@pytest.mark.parametrize("hour,marked", [(6, False), (7, True), (20, True), (21, False)])
def test_earned_is_marked_seen_only_in_the_daytime(s, monkeypatch, hour, marked):
    play.reset()
    t = datetime(2026, 11, 28, hour, 30 if hour in (6, 21) else 0, tzinfo=L.place(s).zone)
    play.log().add("mark", t, task="m01-l1-alarm")
    play.saw(s, t, "apod")
    out = play.saw(s, t, "calendar")[1]
    assert out["earned"] == ["Star earned: Sky Command, level 1 (Get it working)"]
    seen = [e for e in play.log().events() if e["kind"] == "seen"]
    assert bool(seen) is marked and (not seen or seen[0]["ids"] == ["e0:star:1:1"])
    play.reset()


def test_grown_up_answers(srv):
    gu = lambda **b: post(srv, "/api/grownup", {"pin": "1234"} | b)
    assert gu(do="settings")[0] == 200
    assert gu(do="mark", task="m01-l1-tour") == (200, {"ok": True, "say": "Marked done."})
    assert gu(do="new-explorer")[0] == 200
    code, out = gu(do="restore")
    assert code == 400


def test_summary_lists_the_ideas_from_every_starred_level(s):
    play.reset()
    for t in ("m01-l1-alarm", "m01-l1-tour", "m01-l2-moon", "m01-l2-planet"):
        play.log().add("mark", NOW, task=t)
    assert play.summary(s, NOW)["ideas"] == ["Your sky, calculated", "Directions in the sky", "How high things are", "Orbits"]
    play.reset()


def test_note_online_without_a_location_uses_the_utc_date():
    play.reset()
    t = datetime(2026, 11, 29, 3, 0, tzinfo=timezone.utc)                   # 9 PM on the 28th in Chicago
    play.note_online(t, Settings())
    assert progress.catches(play.log().events(), "days-online") == {"2026-11-29"}
    play.note_online(t, Settings(lat=39.1, lon=-94.6))
    assert progress.catches(play.log().events(), "days-online") == {"2026-11-29", "2026-11-28"}
    play.reset()


def test_four_outside_times_are_allowed():
    s = setup.apply_setup(Settings(), GOOD | {"outside_times": ["07:30", "10:00", "12:00", "15:15"]}, ZCTA)
    assert len(s.outside_times) == 4


def test_setup_works_on_a_copy():
    before = Settings()
    after = setup.apply_setup(before, GOOD, ZCTA)
    after.alarm.time = "05:00"
    assert before.alarm.time == "07:00"                     # a deep copy: the old settings' alarm is untouched


def test_files_are_made_in_folders_that_dont_exist_yet(tmp_path):
    deep = tmp_path / "a" / "b"
    progress.Log(deep / "log.db").add("seen", NOW)
    progress.Log(deep / "log2.db").merge_in([{"id": "1", "t": "2026-11-28T00:00:00+00:00", "kind": "seen"}])
    setup.PinGuard(deep / "c" / "guard.json").check(setup.hash_pin("1234"), "0000", NOW)
    assert (deep / "log.db").exists() and (deep / "log2.db").exists() and (deep / "c" / "guard.json").exists()
    assert json.loads((deep / "c" / "guard.json").read_text())["wrong"] == 1


# ---------- second round: what the rerun still let through ----------

PASS = {"start": "2026-11-28T18:40-06:00", "fades": True, "to": "NE"}


@pytest.fixture
def one_pass(monkeypatch):
    monkeypatch.setattr(L, "recent_passes", lambda s, now: [dict(PASS)])


def test_station_catch_is_logged_with_its_task(s, log, one_pass):
    got = form("station", log, s, NOW, **{"pass": PASS["start"], "fades": True, "to": "NE"})
    assert got == {"ok": True, "counted": True, "say": "Logged! It faded out in the north-east as it went into Earth's shadow."}
    tried, caught = log.events()
    assert (tried["kind"], tried["task"], tried["key"], tried["ok"]) == ("try", "m01-l2-station", PASS["start"], True)
    assert (caught["kind"], caught["counter"], caught["key"], caught["task"]) == ("catch", "station-sightings", PASS["start"], "m01-l2-station")


def test_station_miss_is_final_and_says_what_really_happened(s, log, one_pass):
    got = form("station", log, s, NOW, **{"pass": PASS["start"], "fades": False, "to": "NE"})
    assert got["ok"] is False and got["final"] is True
    assert got["say"] == "Not this time: it faded out in the north-east as it went into Earth's shadow. Watch the very end of the next one."
    assert [(e["kind"], e["ok"]) for e in log.events()] == [("try", False)]
    assert form("station", log, s, NOW, **{"pass": PASS["start"], "fades": True, "to": "NE"})["final"] is True


def test_a_counter_task_counts_clustered_catches_once():
    m = {"mission": 1, "name": "x", "icon": "moon", "levels": [{"level": 1, "name": "a", "tasks": [
        {"id": "a1", "text": "t", "evidence": "checked", "counter": "station-sightings", "target": 2}]}]}
    book = progress.load_kit()["logbook"]
    ev = [{"kind": "catch", "counter": "station-sightings", "key": k, "t": "x", "id": k}
          for k in ("2026-11-27T17:51-06:00", "2026-11-27T17:53-06:00")]
    row = progress.mission_state(m, {}, ev, None, NOW, book=book)["levels"][0]["tasks"][0]
    assert not row["done"]                                   # one pass, listed twice, isn't two
    ev.append({"kind": "catch", "counter": "station-sightings", "key": "2026-11-28T18:40-06:00", "t": "x", "id": "3"})
    assert progress.mission_state(m, {}, ev, None, NOW, book=book)["levels"][0]["tasks"][0]["done"]


def test_a_second_reader_sees_what_another_wrote(tmp_path):
    path = tmp_path / "log.db"
    a, b = progress.Log(path), progress.Log(path)
    a.add("seen", NOW)
    assert len(b.events()) == 1
    a.add("seen", NOW)
    assert len(b.events()) == 2                              # the cache notices the file changed


def test_alarm_changes_work_on_a_copy():
    from tests.test_setup import ALARM, fresh
    before = fresh()
    old = list(before.alarm.days)
    after = setup.apply_alarm(before, ALARM)
    after.alarm.days.append("sun")
    assert before.alarm.days == old
