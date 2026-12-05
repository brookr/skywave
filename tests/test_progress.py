"""The progress engine: the event log, stars, the logbook and news. See docs/progression.md."""
import json
import os
import stat
from datetime import datetime, timedelta, timezone

import pytest
from hypothesis import given, settings as hsettings, strategies as st

from skywave_center import progress
from skywave_center.progress import Task

T0 = datetime(2026, 11, 28, 18, 30, tzinfo=timezone.utc)


# ---------- the log ----------

def test_memory_log_adds_and_reads():
    log = progress.Log(None)
    ev = log.add("saw", T0, what="apod")
    assert ev["kind"] == "saw" and ev["what"] == "apod" and ev["t"] == "2026-11-28T18:30:00+00:00" and len(ev["id"]) == 16
    assert log.events() == [ev]
    log.events().clear()                                  # callers get a copy
    assert len(log.events()) == 1


def test_unknown_kinds_are_refused():
    with pytest.raises(AssertionError):
        progress.Log(None).add("cheat", T0)


def test_file_log_is_private_and_survives_a_damaged_row(tmp_path):
    import sqlite3
    path = tmp_path / "d" / "skywave.db"
    log = progress.Log(path)
    log.add("catch", T0, counter="moonsp", key="2026-11-27")
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    with sqlite3.connect(path) as db:                                  # rows no version of this code would write
        db.executemany("INSERT INTO events (id, body) VALUES (?, ?)", [("a", '{"kind": "catch", "counter": "moonsp'),
                       ("b", "[1, 2]"), ("c", json.dumps({"kind": "teleport", "t": "x"})), ("d", json.dumps({"kind": "saw"}))])
    log.add("saw", T0, what="apod")
    assert [e["kind"] for e in progress.Log(path).events()] == ["catch", "saw"]
    assert [e["kind"] for e in log.events()] == ["catch", "saw"]


def test_file_log_rereads_when_the_file_changes(tmp_path):
    path = tmp_path / "skywave.db"
    a, b = progress.Log(path), progress.Log(path)
    assert a.events() == []
    b.add("saw", T0, what="apod")
    assert len(a.events()) == 1                           # another writer added to it
    assert a.events() == a.events()                       # and a second read comes from the cache


def test_missing_or_unreadable_log_is_empty(tmp_path):
    assert progress.Log(tmp_path / "nope.db").events() == []
    d = tmp_path / "dir.db"
    d.mkdir()
    with pytest.raises(OSError):                          # can't be read: an error, never "an empty logbook"
        progress.Log(d).events()


def test_memory_log_restores_and_clears():
    mem = progress.Log(None)
    here = mem.add("saw", T0, what="apod")
    old = {"id": "a", "t": "2026-01-01T00:00:00+00:00", "kind": "seen"}
    assert mem.merge_in([old, old, {"id": "bad", "kind": "seen"}, here]) == 1
    assert mem.events() == [old, here]
    mem.clear()
    assert mem.events() == []


def test_explorer_events_start_after_the_last_new_explorer():
    log = progress.Log(None)
    log.add("saw", T0, what="apod")
    log.add("explorer", T0)
    b = log.add("saw", T0, what="calendar")
    assert progress.explorer_events(log.events()) == [b]


@pytest.mark.parametrize("path", [None, "db"])
def test_a_restore_goes_in_ahead_and_moves_nothing(tmp_path, path):
    """The Pi has no clock battery: after a power cut it can log with the time behind. A restore must not
    re-sort, or a catch logged after "new explorer" (but stamped earlier) would slip in front of it."""
    log = progress.Log(None if path is None else tmp_path / "skywave.db")
    log.add("explorer", datetime(2026, 11, 28, 20, 0, tzinfo=timezone.utc))
    catch = log.add("catch", datetime(2026, 11, 28, 19, 40, tzinfo=timezone.utc), counter="moonspotting", key="2026-11-28")
    backup = [{"id": f"b{i}", "t": f"2026-11-{20 + i}T12:00:00+00:00", "kind": "saw", "what": "apod"} for i in range(3)]
    assert log.merge_in(backup[::-1]) == 3
    assert [e["id"] for e in log.events()][:3] == ["b2", "b1", "b0"]               # the backup's own order
    assert progress.explorer_events(log.events()) == [catch]
    assert log.merge_in(backup) == 0


# ---------- stars ----------

def level(n, tasks):
    return {"level": n, "name": f"L{n}", "tasks": [{"id": t, "text": t, "evidence": "device"} for t in tasks]}


MISSION = {"mission": 1, "name": "Sky Command", "icon": "moon",
           "levels": [level(1, ["a1", "a2"]), level(2, ["b1", "b2", "b3"]), level(3, ["c1", "c2", "c3"])]}


def tasks_done(*ids):
    return {t: Task(done=lambda ev, s, t=t: t in ids) for t in ["a1", "a2", "b1", "b2", "b3", "c1", "c2", "c3"]}


def stars(*ids, events=()):
    m = progress.mission_state(MISSION, tasks_done(*ids), list(events), None, T0)
    return [(l["open"], l["star"]) for l in m["levels"]], m


def test_level_1_needs_every_task():
    assert stars("a1")[0] == [(True, False), (False, False), (False, False)]
    assert stars("a1", "a2")[0][0] == (True, True)


def test_levels_2_and_3_need_any_two():
    assert stars("a1", "a2", "b3")[0][1] == (True, False)
    assert stars("a1", "a2", "b1", "b3")[0] == [(True, True), (True, True), (True, False)]
    assert stars("a1", "a2", "b1", "b3", "c2", "c3")[1]["stars"] == 3


def test_a_level_waits_for_the_star_before_it():
    """Tasks done early still count, but the star only lights once the level before it has its star."""
    assert stars("b1", "b2", "c1", "c2")[0] == [(True, False), (False, False), (False, False)]
    assert stars("a1", "a2", "b1", "b2", "c1", "c2")[1]["stars"] == 3


def test_a_grown_up_can_mark_a_task_done():
    ev = [{"kind": "mark", "task": "a2", "t": "x", "id": "1"}]
    got, m = stars("a1", events=ev)
    assert got[0] == (True, True)
    row = m["levels"][0]["tasks"][1]
    assert row["done"] and row["marked"]


def test_stars_needed():
    assert progress.stars_needed(level(1, ["a", "b", "c"])) == 3
    assert progress.stars_needed(level(2, ["a", "b", "c"])) == 2
    assert progress.stars_needed(level(2, ["a"])) == 1


def test_hints_only_for_open_tasks_and_never_crash():
    def boom(*a):
        raise RuntimeError("feed down")
    impl = tasks_done("a1", "a2") | {"b1": Task(done=lambda ev, s: False, chance=boom, extra=boom, progress=lambda ev, s: (5, 3)),
                                     "c1": Task(done=lambda ev, s: False, chance=lambda s, now: "never shown")}
    m = progress.mission_state(MISSION, impl, [], None, T0)
    b1 = m["levels"][1]["tasks"][0]
    assert b1["chance"] is None and b1["progress"] == [3, 3]       # progress is capped at the target
    assert "chance" not in m["levels"][2]["tasks"][0]              # level 3 isn't open
    light = progress.mission_state(MISSION, impl, [], None, T0, light=True)
    assert "chance" not in light["levels"][1]["tasks"][0]


def test_why_question_never_sends_the_answer():
    m = {**MISSION, "levels": [level(1, ["a1"]), {**level(2, ["b1"]), "tasks": [
        {"id": "b1", "text": "x", "evidence": "checked", "why": {"question": "Why?", "choices": ["x", "y"], "answer": 1, "because": "z"}}]}]}
    ev = [{"kind": "why", "task": "b1", "ok": True, "t": "x", "id": "1"}]
    row = progress.mission_state(m, {}, ev, None, T0)["levels"][1]["tasks"][0]
    assert row["why"] == {"question": "Why?", "choices": ["x", "y"], "answered": True}


@pytest.mark.parametrize("missions,level1,want", [
    ([1], set(), {"name": "Cadet", "star": False}),
    ([1, 2, 3], {1, 2, 3}, {"name": "Cadet", "star": True}),
    ([1, 2, 3, 4], {1, 2, 3}, {"name": "Operator", "star": False}),
    ([], set(), {"name": "Cadet", "star": False}),
    (list(range(1, 13)), set(range(10, 13)), {"name": "Commander", "star": True}),
])
def test_rank(missions, level1, want):
    assert progress.rank(missions, level1) == want


# ---------- the logbook ----------

BOOK = {"yours": [{"id": "moon", "mission": 1, "name": "Moonspotting", "counts": "x", "milestones": [3, 15, 50], "status": "built"},
                  {"id": "planes", "mission": 2, "name": "Planes", "counts": "x", "milestones": [1], "status": "built"},
                  {"id": "later", "mission": 1, "name": "Later", "counts": "x", "milestones": [1], "status": "planned"}],
        "station": [{"id": "days", "mission": 1, "name": "Days online", "counts": "x", "status": "built"}],
        "records": [{"id": "far", "mission": 1, "name": "Farthest", "status": "built"}],
        "firsts": [{"id": "first-x", "mission": 1, "name": "First X", "status": "built"}]}


def catch(counter, key, **more):
    return {"kind": "catch", "counter": counter, "key": key, "t": "x", "id": key + counter} | more


@pytest.mark.parametrize("n,reached,nxt,ring", [
    (0, [], 3, 0.0), (2, [], 3, 0.667), (3, [3], 15, 0.2), (14, [3], 15, 0.933), (50, [3, 15, 50], None, 1.0), (80, [3, 15, 50], None, 1.0),
])
def test_counter_milestones_and_ring(n, reached, nxt, ring):
    c = progress.counter_state(BOOK["yours"][0], [catch("moon", str(i)) for i in range(n)])
    assert (c["count"], c["reached"], c["next"], c["ring"]) == (n, reached, nxt, ring)


def test_same_catch_twice_counts_once():
    assert progress.counter_state(BOOK["yours"][0], [catch("moon", "a"), catch("moon", "a")])["count"] == 1


def test_logbook_shows_built_counters_for_unlocked_missions_only():
    lb = progress.logbook(BOOK, [], [], [1])
    assert [c["id"] for c in lb["yours"]] == ["moon"]
    assert [c["id"] for c in progress.logbook(BOOK, [], [], [1, 2])["yours"]] == ["moon", "planes"]


def test_station_counts_all_explorers_yours_counts_this_one():
    old = [catch("moon", "a"), catch("days", "2026-11-27")]
    new = [catch("moon", "b"), catch("days", "2026-11-28")]
    lb = progress.logbook(BOOK, old + new, new, [1])
    assert lb["yours"][0]["count"] == 1 and lb["station"][0]["count"] == 2


def test_records_and_firsts_are_house_wide():
    ev = [catch("x", "1", record="far", value=40, label="40 mi"), catch("x", "2", record="far", value=92, label="92 mi"),
          catch("x", "3", first="first-x")]
    lb = progress.logbook(BOOK, ev, [], [1])
    assert lb["records"] == [{"id": "far", "name": "Farthest", "value": 92, "label": "92 mi"}]
    assert lb["firsts"] == [{"id": "first-x", "name": "First X", "got": True}]
    assert progress.logbook(BOOK, [], [], [1])["records"][0]["value"] is None


def test_at_most_three_rings_closest_first():
    book = {"yours": [{"id": f"c{i}", "mission": 1, "name": f"C{i}", "counts": "x", "milestones": [10], "status": "built"} for i in range(5)]}
    ev = [catch(f"c{i}", str(k)) for i in range(5) for k in range(i * 2)]
    assert progress.logbook(book, ev, ev, [1])["rings"] == ["c4", "c3", "c2"]


# ---------- news ----------

KIT = {"missions": {1: MISSION}, "logbook": BOOK}


def test_news_is_what_was_earned_and_not_yet_shown():
    tasks = {1: {"a1": Task(done=lambda ev, s: progress.saw(ev, "x")), "a2": Task(done=lambda ev, s: True)}}
    ev = [{"kind": "saw", "what": "x", "t": "1", "id": "1"}] + [catch("moon", str(i)) for i in range(3)] + [catch("days", str(i)) for i in range(10)]
    got = progress.news(KIT, tasks, ev, None, T0, [1])
    assert [n["id"] for n in got] == ["e0:star:1:1", "e0:milestone:moon:3", "station:days:10"]
    assert got[0]["say"] == "Star earned: Sky Command, level 1 (L1)" and got[2]["say"] == "Your station: 10 days online"
    one = ev + [{"kind": "seen", "t": "2", "id": "s", "ids": ["e0:star:1:1"]}]          # only the star was on screen
    assert [n["id"] for n in progress.news(KIT, tasks, one, None, T0, [1])] == ["e0:milestone:moon:3", "station:days:10"]
    all_ = one + [{"kind": "seen", "t": "3", "id": "s2", "ids": ["e0:milestone:moon:3", "station:days:10"]}]
    assert progress.news(KIT, tasks, all_, None, T0, [1]) == []
    later = all_ + [catch("moon", str(i)) for i in range(3, 15)]
    assert [n["say"] for n in progress.news(KIT, tasks, later, None, T0, [1])] == ["Moonspotting: 15!"]


def test_a_new_explorer_hears_about_their_own_first_star():
    tasks = {1: {"a1": Task(done=lambda ev, s: True), "a2": Task(done=lambda ev, s: True)}}
    ev = [{"kind": "seen", "t": "1", "id": "s", "ids": ["e0:star:1:1"]}, {"kind": "explorer", "t": "2", "id": "e"}]
    assert [n["id"] for n in progress.news(KIT, tasks, ev, None, T0, [1])] == ["e1:star:1:1"]


def test_seen_ids_ignore_junk():
    ev = [{"kind": "seen", "ids": ["a", 3, None]}, {"kind": "seen"}, {"kind": "seen", "ids": "abc"}]
    assert progress.seen_ids(ev) == {"a"}


def test_counter_tasks_take_their_target_from_the_kit():
    m = {**MISSION, "levels": [level(1, ["a1"]), {**level(2, ["b1"]), "tasks": [
        {"id": "b1", "text": "x", "evidence": "checked", "counter": "moon", "target": 3}]}]}
    tasks = {"a1": Task(done=lambda ev, s: True)}
    row = lambda ev, t=tasks: progress.mission_state(m, t, ev, None, T0)["levels"][1]["tasks"][0]
    assert (row([])["done"], row([])["progress"]) == (False, [0, 3])
    three = [catch("moon", str(i)) for i in range(3)]
    assert (row(three)["done"], row(three)["progress"]) == (True, [3, 3])
    extra = tasks | {"b1": Task(done=lambda ev, s: False)}                # the count is there, the why isn't
    assert not row(three, extra)["done"]


def test_a_task_with_nothing_to_check_is_never_done_by_itself():
    m = {**MISSION, "levels": [level(1, ["a1"])]}
    assert not progress.mission_state(m, {}, [], None, T0)["levels"][0]["tasks"][0]["done"]


@pytest.mark.parametrize("ev,ok", [
    ({"id": "1", "t": "2026-11-28T00:00:00+00:00", "kind": "seen"}, True),
    ({"id": "1", "t": "2026-11-28T00:00:00+00:00", "kind": "plan", "key": "2026-11-28T18:40-06:00"}, True),
    ({"id": "1", "t": "2026-11-28T00:00:00+00:00", "kind": "plan", "key": "soon"}, False),
    ({"id": "1", "t": "2026-11-28T00:00:00+00:00", "kind": "plan"}, False),
    ({"id": "1", "t": "2026-11-28T00:00:00+00:00", "kind": "catch", "counter": "x"}, False),
    ({"id": "1", "t": "2026-11-28T00:00:00+00:00", "kind": "catch", "counter": "x", "key": 5}, False),
    ({"id": "1", "t": "yesterday", "kind": "seen"}, False),
    ({"id": 1, "t": "2026-11-28T00:00:00+00:00", "kind": "seen"}, False),
    ({"t": "2026-11-28T00:00:00+00:00", "kind": "seen"}, False),
    ({"id": "1", "t": "2026-11-28T00:00:00+00:00", "kind": "levelup"}, False),
    ({"id": "1", "t": "2026-11-28T00:00:00+00:00", "kind": ["seen"]}, False),           # not text: skipped, not a crash
    ({"id": "1", "t": "2026-11-28T00:00:00", "kind": "seen"}, False),                  # a time with no zone
    (["not", "a", "dict"], False),
])
def test_sane_events(ev, ok):
    assert progress.sane(ev) is ok


def test_merge_in_adds_only_whats_missing_and_reads_back(tmp_path):
    log = progress.Log(tmp_path / "skywave.db")
    a = log.add("saw", T0, what="apod")
    b = {"id": "zz", "t": "2026-01-01T00:00:00+00:00", "kind": "seen"}
    assert log.merge_in([a, b, {"id": "bad", "t": "x", "kind": "seen"}]) == 1
    assert [e["id"] for e in log.events()] == [a["id"], "zz"]          # where the backup had it, and nothing twice
    assert log.merge_in([b]) == 0
    assert log.merge_in([{"id": "old", "t": "2025-01-01T00:00:00+00:00", "kind": "seen"}]) == 1
    assert [e["id"] for e in log.events()] == ["old", a["id"], "zz"]   # a backup sharing nothing: history, ahead


def test_first_milestone_says_your_first():
    book = {"yours": [{"id": "st", "mission": 1, "name": "Space station sightings", "counts": "x", "milestones": [1, 5], "status": "built"}]}
    kit = {"missions": {}, "logbook": book}
    got = progress.news(kit, {}, [catch("st", "a")], None, T0, [1])
    assert [n["say"] for n in got] == ["Space station sightings: your first!"]


# ---------- properties ----------

EVENTS = st.lists(st.one_of(
    st.builds(lambda c, k: catch(c, k), st.sampled_from(["moon", "days", "planes"]), st.text("abc", min_size=1, max_size=3)),
    st.just({"kind": "seen", "t": "x", "id": "s"}),
    st.just({"kind": "explorer", "t": "x", "id": "e"}),
), max_size=40)


@hsettings(max_examples=200)
@given(EVENTS, EVENTS)
def test_station_counts_never_go_down(first, more):
    before = progress.logbook(BOOK, first, progress.explorer_events(first), [1, 2])
    after = progress.logbook(BOOK, first + more, progress.explorer_events(first + more), [1, 2])
    for a, b in zip(before["station"], after["station"]):
        assert b["count"] >= a["count"]


@hsettings(max_examples=200)
@given(EVENTS)
def test_order_of_catches_doesnt_change_counts(ev):
    catches = [e for e in ev if e["kind"] == "catch"]
    a = progress.logbook(BOOK, catches, catches, [1, 2])
    b = progress.logbook(BOOK, catches[::-1], catches[::-1], [1, 2])
    assert [c["count"] for c in a["yours"] + a["station"]] == [c["count"] for c in b["yours"] + b["station"]]


@hsettings(max_examples=100)
@given(EVENTS)
def test_news_once_everything_is_shown_is_empty(ev):
    shown = [n["id"] for n in progress.news(KIT, {}, ev, None, T0, [1, 2])]
    ev = ev + [{"kind": "seen", "t": "z", "id": "last", "ids": shown}]
    assert progress.news(KIT, {}, ev, None, T0, [1, 2]) == []


def test_real_kit_loads():
    kit = progress.load_kit()
    assert [lv["level"] for lv in kit["missions"][1]["levels"]] == [1, 2, 3]
    assert kit["missions"][2]["levels"] == []
    assert "orbits" in kit["concepts"]


def test_manifest_code_and_kit_list_the_same_mission_1_tasks():
    """check.py trusts MANIFEST["tasks"]; this makes sure the code really has a check for each one."""
    from skywave_center.missions import m01_levels, m01_sky
    kit_ids = [t["id"] for lv in progress.load_kit()["missions"][1]["levels"] for t in lv["tasks"]]
    assert m01_sky.MANIFEST["tasks"] == kit_ids
    assert set(m01_levels.TASKS) == set(kit_ids)
    for t in (t for lv in progress.load_kit()["missions"][1]["levels"] for t in lv["tasks"]):
        impl = m01_levels.TASKS[t["id"]]
        assert impl.done or t.get("counter"), f"{t['id']} could never be done"
