"""Command Center's mission codes: the code wakes a mission, the Plugged in tap starts it (apps/center/.../unlock.py)."""
import pytest

# ---------- Command Center: the code wakes a mission, the hardware tap starts it ----------
import json
import threading
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer

from skywave_center import play, progress, server, unlock
from tests.test_server_and_screens import request

NOW = datetime(2026, 12, 6, 12, tzinfo=timezone.utc)


@pytest.fixture
def kit():
    return progress.load_kit()


@pytest.fixture
def log():
    return progress.Log(None)


@pytest.fixture
def usb(tmp_path, monkeypatch):
    monkeypatch.setenv("SKYWAVE_USB_SYSFS", str(tmp_path))

    def plug(vendor="0bda", product="2838", name="1-1"):
        d = tmp_path / name
        d.mkdir()
        (d / "idVendor").write_text(vendor + "\n")
        (d / "idProduct").write_text(product + "\n")
    return plug


def test_the_right_code_wakes_its_mission_and_nothing_else(kit, log):
    code, out = unlock.enter(kit, log, NOW, "1090")
    assert code == 200 and out["mission"] == 2 and out["name"] == "Plane Spotter"
    st = unlock.states(kit, log.events())
    assert st[1] == "live" and st[2] == "waiting"
    assert all(v == "locked" for n, v in st.items() if n > 2)


def test_a_wrong_or_odd_code_wakes_nothing(kit, log):
    for bad in ["", "1091", "SKY-0102-ALPHA", None, 1090, ["1090"], " "]:
        code, out = unlock.enter(kit, log, NOW, bad)
        assert code == 404 and not out["ok"]
    assert log.events() == []


def test_entering_a_code_twice_is_harmless_and_spaces_are_forgiven(kit, log):
    unlock.enter(kit, log, NOW, " 433 ")
    unlock.enter(kit, log, NOW, "433")
    assert [e["key"] for e in log.events()] == ["3"]


def test_a_woken_mission_stays_dormant_until_the_kid_says_plugged_in(kit, log):
    unlock.enter(kit, log, NOW, "1090")
    assert unlock.states(kit, log.events())[2] == "waiting"      # nothing but the tap changes this
    code, out = unlock.ready(kit, log, NOW, 2, anyway=True)
    assert out["ok"] and unlock.states(kit, log.events())[2] == "live"


def test_no_code_no_ready(kit, log):
    code, out = unlock.ready(kit, log, NOW, 2)
    assert code == 409 and unlock.states(kit, log.events())[2] == "locked"


def test_ready_sees_a_plugged_in_receiver_stick(kit, log, usb):
    usb()
    unlock.enter(kit, log, NOW, "1090")
    _, out = unlock.ready(kit, log, NOW, 2)
    assert out["ok"] and out["found"] is True and unlock.states(kit, log.events())[2] == "live"


def test_ready_without_the_stick_says_so_and_stays_waiting(kit, log, usb):
    usb(vendor="1d6b", product="0002", name="usb1")                      # only the Pi's own hub
    unlock.enter(kit, log, NOW, "1090")
    _, out = unlock.ready(kit, log, NOW, 2)
    assert not out["ok"] and out["found"] is False and out["can_override"]
    assert unlock.states(kit, log.events())[2] == "waiting"
    _, out = unlock.ready(kit, log, NOW, 2, anyway=True)                 # never locked out by a wrong guess
    assert out["ok"] and unlock.states(kit, log.events())[2] == "live"


def test_missions_with_nothing_to_detect_trust_the_tap(kit, log, usb):
    unlock.enter(kit, log, NOW, "902")                                   # Outpost: radio module, nothing on USB to see
    _, out = unlock.ready(kit, log, NOW, 8)
    assert out["ok"] and out["found"] is None


@pytest.mark.parametrize("n", [0, 1, 13, True, "2", None, 2.0])
def test_ready_rejects_odd_missions(kit, log, n):
    code, out = unlock.ready(kit, log, NOW, n)
    assert code == 400 and not out["ok"]


def test_a_missing_usb_folder_means_not_found_not_a_crash(kit, log, monkeypatch, tmp_path):
    monkeypatch.setenv("SKYWAVE_USB_SYSFS", str(tmp_path / "nope"))
    unlock.enter(kit, log, NOW, "1090")
    assert unlock.ready(kit, log, NOW, 2)[1]["found"] is False


def test_the_server_takes_codes_and_reports_activation(monkeypatch):
    server.demo_reset()
    s = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        h = {"Content-Type": "application/json"}
        c, _, b = request(s.server_address, "POST", "/api/unlock", json.dumps({"code": "1090"}), h)
        assert c == 200 and json.loads(b)["mission"] == 2
        c, _, b = request(s.server_address, "POST", "/api/unlock", json.dumps({"code": "0000"}), h)
        assert c == 404
        c, _, b = request(s.server_address, "GET", "/api/status")
        assert json.loads(b)["activation"]["2"] == "waiting" and json.loads(b)["activation"]["1"] == "live"
        c, _, b = request(s.server_address, "POST", "/api/ready", json.dumps({"mission": 2, "anyway": True}), h)
        assert c == 200 and json.loads(b)["ok"]
    finally:
        s.shutdown()
        s.server_close()
        server.demo_reset()


# ---------- exact answers: the touchscreen reads these fields by name ----------

def test_enter_answers_exactly(kit, log):
    assert unlock.enter(kit, log, NOW, "1090") == (200, {
        "ok": True, "mission": 2, "name": "Plane Spotter",
        "say": "Plane Spotter is awake. It will wait until you tell it your hardware is plugged in."})
    assert unlock.enter(kit, log, NOW, "7") == (404, {
        "ok": False, "error": "That code doesn't match a mission. Check your mission book and try again."})


def test_a_blank_code_matches_nothing_even_if_a_kit_had_a_blank(kit, log):
    kit["missions"][5]["unlock"]["code"] = ""
    assert unlock.enter(kit, log, NOW, "")[0] == 404 and log.events() == []


def test_ready_answers_exactly(kit, log, usb):
    assert unlock.ready(kit, log, NOW, 99) == (400, {"ok": False, "error": "No such mission."})
    assert unlock.ready(kit, log, NOW, 2) == (409, {"ok": False, "error": "Enter this mission's code first."})
    unlock.enter(kit, log, NOW, "1090")
    assert unlock.ready(kit, log, NOW, 2) == (200, {
        "ok": False, "mission": 2, "found": False, "can_override": True,
        "say": "Command Center can't see your receiver stick yet. Check it's pushed all the way into a USB port, then tap again."})
    usb()
    assert unlock.ready(kit, log, NOW, 2) == (200, {
        "ok": True, "mission": 2, "found": True, "say": "Plane Spotter is looking for your hardware now."})
    assert unlock.ready(kit, log, NOW, 2) == (200, {
        "ok": True, "mission": 2, "found": True, "say": "Plane Spotter is already running."})
    assert [e["kind"] for e in log.events()] == ["unlock", "ready"]       # asking again adds nothing


def test_usb_ids_reads_vendor_and_product_in_lower_case_and_skips_odd_entries(tmp_path, monkeypatch):
    monkeypatch.setenv("SKYWAVE_USB_SYSFS", str(tmp_path))
    (tmp_path / "a-empty").mkdir()                                        # no id files: skipped, and the rest still read
    (tmp_path / "b-half").mkdir()
    (tmp_path / "b-half" / "idVendor").write_text("0BDA\n")               # vendor but no product: skipped
    (tmp_path / "c-dev").mkdir()
    (tmp_path / "c-dev" / "idVendor").write_text("ABCD\n")
    (tmp_path / "c-dev" / "idProduct").write_text("EF01\n")
    assert unlock.usb_ids() == {("abcd", "ef01")}


def test_usb_ids_looks_in_the_real_sysfs_folder_by_default(monkeypatch):
    seen = []

    class Spy:
        def __init__(self, p):
            seen.append(str(p))

        def iterdir(self):
            raise OSError
    monkeypatch.delenv("SKYWAVE_USB_SYSFS", raising=False)
    monkeypatch.setattr(unlock, "Path", Spy)
    assert unlock.usb_ids() == set() and seen == ["/sys/bus/usb/devices"]


def test_retyping_a_live_missions_code_says_it_is_running(kit, log):
    unlock.enter(kit, log, NOW, "1090")
    unlock.ready(kit, log, NOW, 2, anyway=True)
    assert unlock.enter(kit, log, NOW, "1090") == (200, {"ok": True, "mission": 2, "name": "Plane Spotter",
                                                         "say": "Plane Spotter is already running."})


def test_a_new_explorer_keeps_the_hardware_they_found_plugged_in(kit, log):
    unlock.enter(kit, log, NOW, "1090")
    unlock.ready(kit, log, NOW, 2, anyway=True)
    log.add("explorer", NOW)
    assert unlock.states(kit, log.events())[2] == "live"
