"""First-start setup and alarm settings, as typed on the touchscreen.

A grown-up does setup once: the ZIP code (looked up offline, see zipgeo.py), the time zone, the times the kid
is usually outside, whether they run cold or warm, and a 4-digit grown-up PIN. After that, changing setup or
using the grown-up screens needs the PIN. The alarm is the kid's: anyone can change it.

Each function takes the current Settings and what the screen sent, and returns new Settings or an error
in words a grown-up can act on. Nothing here saves; the server does that.
"""
from __future__ import annotations

import copy
import hashlib
import hmac
import json
import os
import re
from dataclasses import fields
from datetime import datetime, timedelta
from pathlib import Path

from . import zipgeo
from .config import DAYS, HHMM, MAX_ALARMS, RULES, SOUNDS, Alarm, Settings, tidy_alarms

US_ZONES = [   # what a US family is likely to need, east to west
    ("America/New_York", "Eastern"), ("America/Chicago", "Central"), ("America/Denver", "Mountain"),
    ("America/Phoenix", "Arizona"), ("America/Los_Angeles", "Pacific"), ("America/Anchorage", "Alaska"),
    ("Pacific/Honolulu", "Hawaii"), ("America/Puerto_Rico", "Atlantic"),
]
ZONE_IDS = {z for z, _ in US_ZONES}
GLOW_CHOICES = [0, 5, 10, 15, 20, 30]
PIN = re.compile(r"^\d{4}$")


class SetupError(ValueError):
    """Something the grown-up typed can't be used. The message says what to fix."""


def hash_pin(pin: str, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", pin.encode(), salt, 100_000)
    return f"{salt.hex()}${digest.hex()}"


def pin_ok(stored: str, pin) -> bool:
    if not stored or not isinstance(pin, str) or not PIN.match(pin):
        return False
    salt, _ = stored.split("$")
    return hmac.compare_digest(hash_pin(pin, bytes.fromhex(salt)), stored)


class PinGuard:
    """Five wrong PINs, then 15 minutes before the next try, so a kid can't work through all 10,000 on the keypad.
    Kept on disk (DATA_DIR/pin-guard.json), so unplugging Command Center doesn't reset it; in memory in demo mode."""
    TRIES, WAIT = 5, timedelta(minutes=15)

    def __init__(self, path: Path | None):
        self.path, self._mem = path, {"wrong": 0, "until": None}

    def _load(self) -> dict:
        if self.path is None:
            return dict(self._mem)
        try:
            d = json.loads(self.path.read_text())
            return {"wrong": int(d["wrong"]), "until": d.get("until")}
        except (OSError, ValueError, KeyError, TypeError):
            return {"wrong": 0, "until": None}

    def _save(self, d: dict) -> None:
        if self.path is None:
            self._mem = d
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(d, f)

    def wait(self, now: datetime) -> int:
        """Minutes until the next try is allowed (0 = now)."""
        until = self._load()["until"]
        left = (datetime.fromisoformat(until) - now).total_seconds() if until else 0
        return max(0, -(-int(left) // 60))

    def check(self, stored: str, pin, now: datetime) -> bool:
        if self.wait(now):
            return False
        if pin_ok(stored, pin):
            self._save({"wrong": 0, "until": None})
            return True
        d = self._load()
        d["wrong"] += 1
        if d["wrong"] >= self.TRIES:
            d = {"wrong": 0, "until": (now + self.WAIT).isoformat()}
        self._save(d)
        return False

    def refused(self, now: datetime) -> str:
        m = self.wait(now)
        return f"Too many tries. Wait {m} minute{'s' if m != 1 else ''}, then try again." if m else "That grown-up PIN isn't right."


def system_zone(localtime: Path = Path("/etc/localtime")) -> str:
    """The Pi's own time zone (set when the memory card was made), if it's one of ours; otherwise Central."""
    try:
        name = str(localtime.resolve()).split("zoneinfo/", 1)[1]
    except (OSError, IndexError):
        return "America/Chicago"
    return name if name in ZONE_IDS else "America/Chicago"


def form(s: Settings) -> dict:
    """What the setup and alarm screens show. Never the PIN."""
    return {"configured": s.lat is not None, "has_pin": bool(s.pin), "zip": s.zip, "place": s.place,
            "timezone": s.timezone if s.lat is not None else system_zone(), "outside_times": s.outside_times,
            "runs": s.runs, "alarm": {f.name: getattr(s.alarm, f.name) for f in fields(Alarm)},
            "alarms": [{f.name: getattr(a, f.name) for f in fields(Alarm)} for a in s.alarms], "max_alarms": MAX_ALARMS,
            "zones": [{"id": z, "name": n} for z, n in US_ZONES], "glow_choices": GLOW_CHOICES,
            "sound_choices": list(SOUNDS)}


def public_form(s: Settings) -> dict:
    """What any screen may read: the alarm and the choices. The ZIP code and when the kid is outside only come
    with the grown-up PIN, or on a first start when there's no PIN to ask for."""
    f = form(s)
    if s.pin:
        f |= {"zip": "", "place": "", "outside_times": [], "runs": "", "locked": True}
    return f


def apply_setup(s: Settings, body: dict, zcta: Path | None = None, guard: PinGuard | None = None,
                now: datetime | None = None) -> Settings:
    """Setup from the touchscreen. Once a PIN exists, the right PIN is needed to change anything."""
    if not isinstance(body, dict):
        raise SetupError("Setup didn't arrive. Try again.")
    if s.pin:
        guard, now = guard or PinGuard(None), now or datetime.now().astimezone()
        if not guard.check(s.pin, body.get("current_pin"), now):
            raise SetupError(guard.refused(now))
    zip_code = str(body.get("zip", "")).strip()
    if not re.fullmatch(r"\d{5}", zip_code):
        raise SetupError("A ZIP code is 5 digits.")
    found = zipgeo.lookup(zip_code, zcta)
    if found is None:
        raise SetupError(f"Command Center doesn't know ZIP {zip_code}. Check it, or try a nearby ZIP.")
    zone = body.get("timezone")
    if zone not in ZONE_IDS:
        raise SetupError("Pick your time zone.")
    times = body.get("outside_times")
    if not (isinstance(times, list) and 1 <= len(times) <= 4 and all(isinstance(t, str) and HHMM.match(t) for t in times)):
        raise SetupError("Outside times need 1 to 4 times like 07:30.")
    runs = body.get("runs")
    if not RULES["runs"](runs):
        raise SetupError("Pick cold, normal or warm.")
    new_pin = body.get("pin")
    if new_pin not in (None, "") and not (isinstance(new_pin, str) and PIN.match(new_pin)):
        raise SetupError("The grown-up PIN is 4 digits.")
    if not s.pin and not new_pin:
        raise SetupError("Choose a 4-digit grown-up PIN. You'll need it to change setup.")
    out = copy.deepcopy(s)
    out.zip, (out.lat, out.lon), out.place, out.timezone = zip_code, found, "Home", zone   # never the ZIP on screen
    out.outside_times, out.runs = sorted(times), runs
    if new_pin:
        out.pin = hash_pin(new_pin)
    return out


def _one_alarm(body, was: Alarm) -> Alarm:
    if not isinstance(body, dict):
        raise SetupError("The alarm didn't arrive. Try again.")
    a = Alarm(id=was.id, enabled=body.get("enabled"), time=body.get("time"), days=body.get("days"),
              glow_minutes=body.get("glow_minutes"), sound=body.get("sound", was.sound))
    for f in fields(Alarm):
        if not RULES[f.name](getattr(a, f.name)):
            raise SetupError({"enabled": "Turn the alarm on or off.", "time": "Pick a time like 06:45.",
                              "days": "Pick the days.", "glow_minutes": "Pick how long the glow lasts.",
                              "sound": "Pick a wake-up sound.", "id": "That alarm isn't there."}[f.name])
    if a.glow_minutes not in GLOW_CHOICES and a.glow_minutes != was.glow_minutes:     # an old odd one can stay
        raise SetupError("Pick how long the glow lasts.")
    a.days = [d for d in DAYS if d in a.days]          # in week order, once each
    return a


def apply_alarm(s: Settings, body: dict) -> Settings:
    """The alarm screen. {"alarms": [...]}: all of them, up to MAX_ALARMS, each on or off, with a time, days, how
    long the sunrise glow lasts and a sound. An alarm with an id keeps it; a new one (no id) gets a free one.
    A body that's one alarm (from before there could be several) changes the first. A screen that doesn't send
    a sound keeps the one already set."""
    if not isinstance(body, dict):
        raise SetupError("The alarm didn't arrive. Try again.")
    out = copy.deepcopy(s)
    if "alarms" not in body:
        out.alarms = [_one_alarm(body, s.alarm)] + out.alarms[1:]
        return out
    items = body["alarms"]
    if not isinstance(items, list) or len(items) > MAX_ALARMS:
        raise SetupError(f"Up to {MAX_ALARMS} alarms.")
    have = {a.id: a for a in s.alarms}
    alarms, ids = [], [x.get("id") for x in items if isinstance(x, dict) and x.get("id") is not None]
    if len(ids) != len(set(ids)) or not all(RULES["id"](i) for i in ids):
        raise SetupError("That alarm isn't there.")
    for x in items:
        was = have.get(x.get("id")) if isinstance(x, dict) else None
        a = _one_alarm(x, was or Alarm(id=x.get("id") or 1 if isinstance(x, dict) else 1))
        if not (isinstance(x, dict) and x.get("id")):
            a.id = 0                                     # new: tidy_alarms gives it the lowest free id
        alarms.append(a)
    out.alarms = tidy_alarms(alarms)
    return out
