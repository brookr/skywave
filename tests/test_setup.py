"""Grown-up setup and the alarm screen: what's accepted, what's refused, and that the PIN is never shown."""
import json
import threading
from http.server import ThreadingHTTPServer

import pytest
from hypothesis import given, settings as hsettings, strategies as st

from skywave_center import feeds, server, setup
from skywave_center.config import Alarm, Settings
from skywave_center.missions import m01_sky
from tests.test_server_and_screens import request

ZCTA = feeds.DEMO_DIR / "zcta.txt"
GOOD = {"zip": "64105", "timezone": "America/Chicago", "outside_times": ["07:30", "12:00", "15:15"], "runs": "normal", "pin": "2468"}


def fresh() -> Settings:
    return Settings()


# ---------- PIN ----------

def test_pin_is_salted_and_checks():
    a, b = setup.hash_pin("1234"), setup.hash_pin("1234")
    assert a != b                                    # a new salt every time
    assert setup.pin_ok(a, "1234") and setup.pin_ok(b, "1234")
    assert not setup.pin_ok(a, "1235")


@pytest.mark.parametrize("pin", [None, "", "123", "12345", "abcd", 1234, ["1234"]])
def test_pin_ok_refuses_anything_but_four_digits(pin):
    assert not setup.pin_ok(setup.hash_pin("1234"), pin)


def test_no_stored_pin_never_matches():
    assert not setup.pin_ok("", "1234")


# ---------- setup ----------

def test_first_setup_finds_the_zip_and_hashes_the_pin():
    s = setup.apply_setup(fresh(), GOOD, ZCTA)
    assert (s.zip, s.place, s.timezone) == ("64105", "Home", "America/Chicago")      # the ZIP never shows on screen
    assert s.lat == pytest.approx(39.106182) and s.lon == pytest.approx(-94.590621)
    assert s.pin and "2468" not in s.pin and setup.pin_ok(s.pin, "2468")


def test_setup_does_not_change_what_it_was_given():
    before = fresh()
    setup.apply_setup(before, GOOD, ZCTA)
    assert before.lat is None and before.pin == ""


@pytest.mark.parametrize("change,words", [
    ({"zip": "6410"}, "5 digits"), ({"zip": "64105-1234"}, "5 digits"), ({"zip": "abcde"}, "5 digits"),
    ({"zip": "00000"}, "doesn't know ZIP 00000"),
    ({"timezone": "Europe/London"}, "time zone"), ({"timezone": None}, "time zone"),
    ({"outside_times": []}, "1 to 4"), ({"outside_times": ["7:30"]}, "1 to 4"), ({"outside_times": ["25:00"]}, "1 to 4"),
    ({"outside_times": ["07:00"] * 5}, "1 to 4"), ({"outside_times": "07:30"}, "1 to 4"),
    ({"runs": "hot"}, "cold, normal or warm"),
    ({"pin": "12"}, "4 digits"), ({"pin": 1234}, "4 digits"),
    ({"pin": ""}, "Choose a 4-digit"),
])
def test_setup_refuses_with_words_a_grown_up_can_act_on(change, words):
    with pytest.raises(setup.SetupError, match=words):
        setup.apply_setup(fresh(), GOOD | change, ZCTA)


def test_setup_needs_a_body():
    with pytest.raises(setup.SetupError):
        setup.apply_setup(fresh(), ["not", "a", "dict"], ZCTA)


def test_changing_setup_needs_the_pin():
    s = setup.apply_setup(fresh(), GOOD, ZCTA)
    again = GOOD | {"zip": "10001", "timezone": "America/New_York", "pin": ""}
    with pytest.raises(setup.SetupError, match="PIN isn't right"):
        setup.apply_setup(s, again, ZCTA)
    with pytest.raises(setup.SetupError, match="PIN isn't right"):
        setup.apply_setup(s, again | {"current_pin": "1111"}, ZCTA)
    t = setup.apply_setup(s, again | {"current_pin": "2468"}, ZCTA)
    assert t.zip == "10001" and t.pin == s.pin              # no new PIN typed: the old one stays


def test_changing_the_pin():
    s = setup.apply_setup(fresh(), GOOD, ZCTA)
    t = setup.apply_setup(s, GOOD | {"current_pin": "2468", "pin": "9753"}, ZCTA)
    assert setup.pin_ok(t.pin, "9753") and not setup.pin_ok(t.pin, "2468")


def test_outside_times_are_kept_in_order():
    s = setup.apply_setup(fresh(), GOOD | {"outside_times": ["15:15", "07:30"]}, ZCTA)
    assert s.outside_times == ["07:30", "15:15"]


def test_form_never_shows_the_pin():
    s = setup.apply_setup(fresh(), GOOD, ZCTA)
    f = setup.form(s)
    assert f["has_pin"] is True and "pin" not in f and s.pin not in json.dumps(f)
    assert f["configured"] and f["zip"] == "64105" and f["alarm"]["time"] == "07:00"
    assert [z["id"] for z in f["zones"]][:2] == ["America/New_York", "America/Chicago"]


def test_form_before_setup_suggests_the_pis_own_zone(monkeypatch):
    monkeypatch.setattr(setup, "system_zone", lambda: "America/Denver")
    f = setup.form(fresh())
    assert not f["configured"] and not f["has_pin"] and f["timezone"] == "America/Denver"


def test_system_zone(tmp_path):
    zi = tmp_path / "usr/share/zoneinfo/America"
    zi.mkdir(parents=True)
    (zi / "Denver").write_text("")
    (zi / "Bogota").write_text("")
    link = tmp_path / "localtime"
    link.symlink_to(zi / "Denver")
    assert setup.system_zone(link) == "America/Denver"
    link.unlink()
    link.symlink_to(zi / "Bogota")
    assert setup.system_zone(link) == "America/Chicago"      # not a US zone we list: the default
    assert setup.system_zone(tmp_path / "missing") == "America/Chicago"


# ---------- alarm ----------

ALARM = {"enabled": True, "time": "06:45", "days": ["fri", "mon"], "glow_minutes": 15}


def test_alarm_saves_and_puts_days_in_week_order():
    s = setup.apply_alarm(fresh(), ALARM)
    assert s.alarm == Alarm(enabled=True, time="06:45", days=["mon", "fri"], glow_minutes=15)


def test_alarm_days_count_once():
    assert setup.apply_alarm(fresh(), ALARM | {"days": ["mon", "mon"]}).alarm.days == ["mon"]


@pytest.mark.parametrize("change,words", [
    ({"enabled": "yes"}, "on or off"), ({"time": "6:45"}, "like 06:45"), ({"time": "24:00"}, "like 06:45"),
    ({"days": ["monday"]}, "days"), ({"days": "mon"}, "days"),
    ({"glow_minutes": 7}, "glow"), ({"glow_minutes": 61}, "glow"), ({"glow_minutes": True}, "glow"),
])
def test_alarm_refuses_bad_values(change, words):
    with pytest.raises(setup.SetupError, match=words):
        setup.apply_alarm(fresh(), ALARM | change)


def test_alarm_needs_a_body():
    with pytest.raises(setup.SetupError):
        setup.apply_alarm(fresh(), "06:45")


def test_alarm_can_be_off_with_no_days():
    s = setup.apply_alarm(fresh(), ALARM | {"enabled": False, "days": []})
    assert not s.alarm.enabled and s.alarm.days == []


@hsettings(max_examples=200)
@given(st.integers(0, 23), st.integers(0, 59), st.lists(st.sampled_from(setup.DAYS), max_size=10),
       st.sampled_from(setup.GLOW_CHOICES), st.booleans())
def test_every_alarm_the_screen_can_make_is_accepted(h, m, days, glow, on):
    s = setup.apply_alarm(fresh(), {"enabled": on, "time": f"{h:02d}:{m:02d}", "days": days, "glow_minutes": glow})
    assert s.alarm.days == [d for d in setup.DAYS if d in days]


# ---------- over the local server ----------

@pytest.fixture
def srv():
    server.demo_reset()
    s = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s.server_address
    s.shutdown()
    s.server_close()
    server.demo_reset()


def post(addr, path, body, headers=None):
    data = json.dumps(body).encode() if not isinstance(body, bytes) else body
    h = {"Content-Type": "application/json", "Content-Length": str(len(data))} | (headers or {})
    code, _, out = request(addr, "POST", path, data, h)
    return code, json.loads(out)


def test_settings_screen_data(srv):
    code, _, body = request(srv, "GET", "/api/settings")
    f = json.loads(body)
    assert code == 200 and f["configured"] and f["zip"] == "" and f["locked"] and "pin" not in f   # ZIP needs the PIN


def test_setup_over_the_server_keeps_demo_changes_in_memory(srv):
    before = (feeds.DEMO_DIR / "settings.json").read_text()
    code, f = post(srv, "/api/setup", GOOD | {"zip": "10001", "timezone": "America/New_York", "current_pin": "1234"})   # the demo PIN
    assert code == 200 and f["zip"] == "10001" and f["has_pin"]
    assert server.settings().timezone == "America/New_York"
    assert (feeds.DEMO_DIR / "settings.json").read_text() == before     # the recorded demo file is untouched
    code, f = post(srv, "/api/setup", GOOD)
    assert code == 400 and "PIN" in f["error"]


def test_setup_from_scratch(srv):
    post(srv, "/api/demo/reset", {"configured": False})
    code, _, body = request(srv, "GET", "/api/status")
    assert json.loads(body)["configured"] is False
    code, _, _ = request(srv, "GET", "/api/sky")
    assert code == 409
    code, f = post(srv, "/api/setup", GOOD)
    assert code == 200 and f["configured"]
    code, _, _ = request(srv, "GET", "/api/gear")
    assert code == 200


def test_alarm_settings_over_the_server(srv):
    code, a = post(srv, "/api/alarm/settings", ALARM)
    assert code == 200 and a["alarm"] == "06:45" and a["glow_minutes"] == 15
    assert server.settings().alarm.days == ["mon", "fri"]
    code, a = post(srv, "/api/alarm/settings", ALARM | {"time": "noon"})
    assert code == 400 and a["error"] == "Pick a time like 06:45."


@pytest.mark.parametrize("path", ["/api/setup", "/api/alarm/settings"])
@pytest.mark.parametrize("headers,body", [
    ({"Content-Type": "text/plain"}, b'{"time":"06:45"}'),            # a plain web form can't post here
    ({}, b"not json"),
    ({}, b""),
    ({"Content-Length": "999999"}, b"{}"),
    ({"Content-Length": "abc"}, b"{}"),
])
def test_settings_need_real_json(srv, path, headers, body):
    code, out = post(srv, path, body, headers)
    assert code == 400 and out["error"] == "Send JSON."


def test_settings_from_another_site_are_refused(srv):
    code, _ = post(srv, "/api/alarm/settings", ALARM, {"Origin": "http://evil.example"})
    assert code == 403
    assert server.settings().alarm.time == "07:00"


def test_demo_reset_only_in_demo(srv, monkeypatch):
    monkeypatch.setattr(feeds, "demo", lambda: False)
    monkeypatch.setattr(server, "settings", lambda: Settings(lat=1.0, lon=1.0))
    code, _ = post(srv, "/api/demo/reset", {})
    assert code == 404


def test_saving_outside_demo_writes_the_settings_file(monkeypatch, tmp_path):
    monkeypatch.setattr(feeds, "demo", lambda: False)
    saved = {}
    monkeypatch.setattr(Settings, "save", lambda self, path=None: saved.setdefault("s", self))
    server.save_settings(Settings(zip="10001"))
    assert saved["s"].zip == "10001"


def test_demo_reset_clears_the_silenced_alarm():
    m01_sky.SILENCED["by"] = {1: "2026-11-30"}
    server.demo_reset()
    assert m01_sky.SILENCED["by"] is None


# ---------- several alarms ----------

def test_saving_several_alarms_gives_new_ones_free_ids():
    s = setup.apply_alarm(fresh(), {"alarms": [ALARM | {"id": 1}, ALARM | {"time": "09:00", "days": ["sat"]}, ALARM | {"id": 3, "sound": "morse"}]})
    assert [a.id for a in s.alarms] == [1, 2, 3] and s.alarms[1].time == "09:00" and s.alarms[2].sound == "morse"
    assert s.alarms[0].sound == "chimes"                                   # not sent: the one already set
    s2 = setup.apply_alarm(s, {"alarms": [ALARM | {"id": 3}]})               # two removed; 3 keeps its id and its sound
    assert [(a.id, a.sound) for a in s2.alarms] == [(3, "morse")]
    assert setup.apply_alarm(s2, {"alarms": []}).alarms == []


@pytest.mark.parametrize("body,error", [
    ({"alarms": [ALARM] * 6}, "Up to 5 alarms."),
    ({"alarms": "all"}, "Up to 5 alarms."),
    ({"alarms": [ALARM | {"id": 2}, ALARM | {"id": 2}]}, "That alarm isn't there."),
    ({"alarms": [ALARM | {"id": 9}]}, "That alarm isn't there."),
    ({"alarms": [ALARM | {"id": True}]}, "That alarm isn't there."),
    ({"alarms": ["07:00"]}, "The alarm didn't arrive. Try again."),
    ({"alarms": [ALARM | {"sound": "foghorn"}]}, "Pick a wake-up sound."),
])
def test_bad_alarm_lists_are_refused(body, error):
    with pytest.raises(setup.SetupError, match=error.replace(".", r"\.")):
        setup.apply_alarm(fresh(), body)


def test_one_alarm_on_its_own_changes_the_first_and_keeps_the_rest():
    s = setup.apply_alarm(fresh(), {"alarms": [ALARM | {"id": 2}, ALARM | {"id": 5, "time": "08:30"}]})
    s2 = setup.apply_alarm(s, ALARM | {"time": "06:10"})
    assert [(a.id, a.time) for a in s2.alarms] == [(2, "06:10"), (5, "08:30")]
    assert setup.apply_alarm(setup.apply_alarm(fresh(), {"alarms": []}), ALARM).alarms[0].id == 1


def test_the_alarm_form_lists_every_alarm():
    f = setup.form(setup.apply_alarm(fresh(), {"alarms": [ALARM, ALARM | {"time": "09:00"}]}))
    assert [a["time"] for a in f["alarms"]] == ["06:45", "09:00"] and f["max_alarms"] == 5
    assert f["sound_choices"] == ["chimes", "birds", "beeper", "morse"]


def test_editing_one_alarm_keeps_another_silenced(srv):
    """Silencing the school alarm, then changing the weekend one, must not make the school alarm ring again."""
    post(srv, "/api/alarm/settings", {"alarms": [ALARM | {"id": 1, "time": "18:25", "days": ["sat"]}, ALARM | {"id": 2, "time": "09:00", "days": ["sun"]}]})
    assert json.loads(request(srv, "GET", "/api/alarm")[2])["mode"] == "ring"          # demo: 6:30 PM on Saturday
    post(srv, "/api/alarm/silence", b"")
    code, a = post(srv, "/api/alarm/settings", {"alarms": [ALARM | {"id": 1, "time": "18:25", "days": ["sat"]}, ALARM | {"id": 2, "time": "10:00", "days": ["sun"]}]})
    assert code == 200 and a["mode"] == "night"
    code, a = post(srv, "/api/alarm/settings", {"alarms": [ALARM | {"id": 1, "time": "18:20", "days": ["sat"]}, ALARM | {"id": 2, "time": "10:00", "days": ["sun"]}]})
    assert a["mode"] == "ring" and a["id"] == 1                                         # the one changed starts fresh


def test_silencing_one_ringing_alarm_leaves_a_later_glowing_one_to_ring(srv):
    post(srv, "/api/alarm/settings", {"alarms": [ALARM | {"id": 1, "time": "18:28", "days": ["sat"], "glow_minutes": 10},
                                                 ALARM | {"id": 2, "time": "18:45", "days": ["sat"], "glow_minutes": 30}]})
    post(srv, "/api/alarm/silence", b"")                                  # demo clock: 6:30 PM, alarm 1 rings
    assert m01_sky.SILENCED["by"] == {1: "2026-11-28"}
    a = json.loads(request(srv, "GET", "/api/alarm")[2])
    assert a["mode"] == "glow" and a["id"] == 2                            # the "get up for real" one is still coming


def test_two_alarms_a_minute_apart_take_one_tap(srv):
    post(srv, "/api/alarm/settings", {"alarms": [ALARM | {"id": 1, "time": "18:30", "days": ["sat"]},
                                                 ALARM | {"id": 2, "time": "18:31", "days": ["sat"]}]})
    post(srv, "/api/alarm/silence", b"")
    assert m01_sky.SILENCED["by"] == {1: "2026-11-28", 2: "2026-11-28"}


def test_silencing_a_glow_with_nothing_ringing_silences_that_one(srv):
    post(srv, "/api/alarm/settings", {"alarms": [ALARM | {"id": 1, "time": "18:35", "days": ["sat"]},
                                                 ALARM | {"id": 2, "time": "18:38", "days": ["sat"], "glow_minutes": 10}]})
    post(srv, "/api/alarm/silence", b"")
    assert m01_sky.SILENCED["by"] == {1: "2026-11-28"}


def test_a_silenced_alarm_given_a_new_sound_or_switched_off_and_on_stays_quiet(srv):
    one = ALARM | {"id": 1, "time": "18:25", "days": ["sat"]}
    post(srv, "/api/alarm/settings", {"alarms": [one]})
    post(srv, "/api/alarm/silence", b"")
    for change in ({"sound": "birds"}, {"days": ["sat", "sun"]}, {"enabled": False}, {"enabled": True}, {"glow_minutes": 30}):
        code, a = post(srv, "/api/alarm/settings", {"alarms": [one | change]})
        assert code == 200 and a["mode"] == "night", change


def test_an_odd_glow_from_before_can_stay_but_not_be_picked_new():
    s = setup.apply_alarm(fresh(), {"alarms": [ALARM]})
    s.alarms[0].glow_minutes = 12                                          # set by an older version
    s2 = setup.apply_alarm(s, {"alarms": [ALARM | {"id": 1, "glow_minutes": 12}, ALARM]})
    assert s2.alarms[0].glow_minutes == 12
    with pytest.raises(setup.SetupError, match="glow"):
        setup.apply_alarm(s, {"alarms": [ALARM | {"id": 1, "glow_minutes": 7}]})


def test_a_glowing_alarm_due_soon_after_the_tap_but_long_after_the_ring_keeps_going(srv):
    """06:30 rings; 06:45 glows. A tap at 06:44 silences 06:30 only: they weren't set a minute apart."""
    post(srv, "/api/alarm/settings", {"alarms": [ALARM | {"id": 1, "time": "18:15", "days": ["sat"]},
                                                 ALARM | {"id": 2, "time": "18:31", "days": ["sat"], "glow_minutes": 10}]})
    post(srv, "/api/alarm/silence", b"")                                  # demo clock 6:30: 6:15 still ringing
    assert m01_sky.SILENCED["by"] == {1: "2026-11-28"}


def test_a_new_alarm_in_a_freed_slot_doesnt_inherit_its_silence(srv):
    post(srv, "/api/alarm/settings", {"alarms": [ALARM | {"id": 1, "time": "18:25", "days": ["sat"]}, ALARM | {"id": 2, "time": "09:00"}]})
    post(srv, "/api/alarm/silence", b"")
    code, a = post(srv, "/api/alarm/settings", {"alarms": [ALARM | {"id": 2, "time": "09:00"}, ALARM | {"time": "18:25", "days": ["sat"]}]})
    assert code == 200 and a["mode"] == "ring" and a["id"] == 1             # removed, then a new one: it rings


@pytest.mark.parametrize("change,message", [
    ({"enabled": "yes"}, "Turn the alarm on or off."), ({"time": "7"}, "Pick a time like 06:45."),
    ({"days": "mon"}, "Pick the days."), ({"glow_minutes": 7}, "Pick how long the glow lasts."),
    ({"glow_minutes": -1}, "Pick how long the glow lasts."), ({"sound": "x"}, "Pick a wake-up sound."),
])
def test_alarm_messages_word_for_word(change, message):
    """A kid reads these on the screen: each one exactly as written."""
    with pytest.raises(setup.SetupError) as e:
        setup.apply_alarm(fresh(), {"alarms": [ALARM | change]})
    assert str(e.value) == message


@pytest.mark.parametrize("body,message", [
    ("x", "The alarm didn't arrive. Try again."), ({"alarms": [ALARM | {"id": 7}]}, "That alarm isn't there."),
    ({"alarms": [ALARM] * 6}, "Up to 5 alarms."),
])
def test_alarm_list_messages_word_for_word(body, message):
    with pytest.raises(setup.SetupError) as e:
        setup.apply_alarm(fresh(), body)
    assert str(e.value) == message


def test_five_alarms_is_allowed_and_a_new_one_never_takes_a_kept_id():
    s = setup.apply_alarm(fresh(), {"alarms": [ALARM] * 5})
    assert [a.id for a in s.alarms] == [1, 2, 3, 4, 5]
    s = setup.apply_alarm(fresh(), {"alarms": [ALARM, ALARM | {"id": 1, "time": "09:00"}]})       # the new one first
    assert [(a.id, a.time) for a in s.alarms] == [(2, "06:45"), (1, "09:00")]


def test_an_alarm_two_minutes_after_the_ringing_one_isnt_silenced_with_it(srv):
    post(srv, "/api/alarm/settings", {"alarms": [ALARM | {"id": 1, "time": "18:29", "days": ["sat"]},
                                                 ALARM | {"id": 2, "time": "18:31", "days": ["sat"], "glow_minutes": 5}]})
    post(srv, "/api/alarm/silence", b"")
    assert m01_sky.SILENCED["by"] == {1: "2026-11-28"}
