"""Mission codes: each mission's unlock code is in its mission book, and typing it wakes the mission up.

Waking up comes BEFORE the hardware goes on. A woken mission is "waiting": it looks for nothing and shows nothing
until the kid reaches the plug-in step and taps Plugged in. Where Command Center can see the hardware (a receiver
stick on a USB port) it checks; if it can't see it, it says so and waits, but the kid can always say "it is
plugged in" and go on, since a wrong guess here must never lock a kid out. Codes are the same for every kid and are
in kit/missions/*.yaml: this is a sequencing aid, not a secret.
"""
from __future__ import annotations

import os
from pathlib import Path

RTLSDR = {("0bda", "2832"), ("0bda", "2838")}          # the two ids common receiver sticks show on USB
HARDWARE = {"rtlsdr": RTLSDR}


def usb_ids() -> set[tuple[str, str]]:
    root = Path(os.environ.get("SKYWAVE_USB_SYSFS") or "/sys/bus/usb/devices")
    out = set()
    try:
        for d in root.iterdir():
            try:        # (idVendor/idProduct are the kernel's exact names; a case-changing mutant only survives on a Mac's case-blind disk)
                out.add(((d / "idVendor").read_text().strip().lower(), (d / "idProduct").read_text().strip().lower()))
            except OSError:
                continue
    except OSError:
        pass
    return out


def seen(kind: str | None) -> bool | None:
    """True or False where Command Center can look, None where it can't (then the kid's word is what counts)."""
    if kind not in HARDWARE:
        return None
    return bool(usb_ids() & HARDWARE[kind])


def states(kit: dict, events: list[dict]) -> dict[int, str]:
    """Each mission's state (device-wide, not per explorer: a new explorer finds the hardware still plugged in): 'live' (mission 1 always, others once ready), 'waiting' (code entered), 'locked'."""
    woke = {e["key"] for e in events if e["kind"] == "unlock"}
    ready = {e["key"] for e in events if e["kind"] == "ready"}
    out = {}
    for n in kit["missions"]:
        out[n] = "live" if n == 1 or str(n) in ready and str(n) in woke else "waiting" if str(n) in woke else "locked"
    return out


def enter(kit: dict, log, now, code) -> tuple[int, dict]:
    code = code.strip() if isinstance(code, str) else ""     # anything but text is "no code" (any non-matching stand-in is equivalent)
    n = next((m["mission"] for m in kit["missions"].values() if (m.get("unlock") or {}).get("code") == code), None) if code else None
    if n is None:
        return 404, {"ok": False, "error": "That code doesn't match a mission. Check your mission book and try again."}
    name = kit["missions"][n]["name"]
    state = states(kit, log.events())[n]
    if state == "live":
        return 200, {"ok": True, "mission": n, "name": name, "say": f"{name} is already running."}
    if state == "locked":
        log.add("unlock", now, key=str(n))
    return 200, {"ok": True, "mission": n, "name": name,
                 "say": f"{name} is awake. It will wait until you tell it your hardware is plugged in."}


def ready(kit: dict, log, now, n, anyway=False) -> tuple[int, dict]:
    m = kit["missions"].get(n) if isinstance(n, int) and not isinstance(n, bool) else None
    st = states(kit, log.events()).get(n) if m else None
    if st is None or n == 1:
        return 400, {"ok": False, "error": "No such mission."}
    if st == "locked":
        return 409, {"ok": False, "error": "Enter this mission's code first."}
    if st == "live":
        return 200, {"ok": True, "mission": n, "found": True, "say": f"{m['name']} is already running."}
    found = seen((m.get("unlock") or {}).get("hardware"))
    if found is False and not anyway:
        return 200, {"ok": False, "mission": n, "found": False, "can_override": True,
                     "say": "Command Center can't see your receiver stick yet. Check it's pushed all the way into a USB port, then tap again."}
    log.add("ready", now, key=str(n))
    return 200, {"ok": True, "mission": n, "found": found, "say": f"{m['name']} is looking for your hardware now."}
