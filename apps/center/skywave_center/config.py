"""Settings a grown-up enters at setup. Stored on the device only, never in the repo.

Location comes from a ZIP code typed at setup (see zipgeo.py). Nothing here is shared off the device
unless a grown-up turns on a Share-with-science network, and those start switched off.

A settings file that is damaged (power lost mid-save) or written by a newer version never stops the
screen from starting: unknown keys are ignored and a file that can't be read gives the defaults.
"""
import json
import os
import re
import threading
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from zoneinfo import ZoneInfo

DATA_DIR = Path(os.environ.get("SKYWAVE_DATA", Path.home() / ".skywave"))


MAX_ALARMS = 5                          # weekdays, weekends, late-start Fridays...: up to five, each on or off


@dataclass
class Alarm:
    id: int = 1                         # which slot, 1 to MAX_ALARMS; stays put when another alarm is removed
    enabled: bool = True
    time: str = "07:00"                 # any time the family picks, 24-hour
    days: list = field(default_factory=lambda: ["mon", "tue", "wed", "thu", "fri"])
    glow_minutes: int = 10              # sunrise glow and rising sound start this long before
    sound: str = "chimes"               # the wake-up sound, made on the screen (ui/app.js SOUNDS); one of SOUNDS


def _known(cls, raw) -> dict:
    names = {f.name for f in fields(cls)}
    return {k: v for k, v in raw.items() if k in names} if isinstance(raw, dict) else {}


HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
SOUNDS = ("chimes", "birds", "beeper", "morse")


def _ok_zone(v) -> bool:
    try:
        ZoneInfo(v)
        return True
    except Exception:
        return False


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


RULES = {   # what a usable value looks like; anything else falls back to the default for that one field
    "id": lambda v: isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= MAX_ALARMS,
    "enabled": lambda v: isinstance(v, bool),
    "time": lambda v: isinstance(v, str) and bool(HHMM.match(v)),
    "days": lambda v: isinstance(v, list) and all(d in DAYS for d in v),
    "glow_minutes": lambda v: isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 60,
    "sound": lambda v: v in SOUNDS,
    "zip": lambda v: isinstance(v, str),
    "lat": lambda v: v is None or (_num(v) and -90 <= v <= 90),
    "lon": lambda v: v is None or (_num(v) and -180 <= v <= 180),
    "place": lambda v: isinstance(v, str),
    "timezone": lambda v: isinstance(v, str) and _ok_zone(v),
    "outside_times": lambda v: isinstance(v, list) and all(isinstance(t, str) and HHMM.match(t) for t in v),
    "runs": lambda v: v in ("cold", "normal", "warm"),
    "share": lambda v: isinstance(v, dict) and all(isinstance(x, bool) for x in v.values()),
    "pin": lambda v: isinstance(v, str) and bool(re.fullmatch(r"([0-9a-f]{32}\$[0-9a-f]{64})?", v)),
}


def _clean(obj, default):
    """Replace each field that isn't a usable value with the default's, so one bad field can't stop the screen."""
    for f in fields(obj):
        rule = RULES.get(f.name)
        if rule and not rule(getattr(obj, f.name)):
            setattr(obj, f.name, getattr(default, f.name))
    if hasattr(obj, "lat") and (obj.lat is None) != (obj.lon is None):
        obj.lat = obj.lon = None                          # half a location is no location: setup asks again
    return obj


def tidy_alarms(alarms: list) -> list:
    """At most MAX_ALARMS, each id used once: one that's missing or taken gets the lowest free id."""
    alarms, seen = alarms[:MAX_ALARMS], set()
    for a in alarms:
        a.days = [d for d in DAYS if d in a.days]          # in week order, once each
        if a.id in seen:
            a.id = 0
        seen.add(a.id)
    for a in alarms:
        if not a.id:
            a.id = min(set(range(1, MAX_ALARMS + 1)) - seen)
            seen.add(a.id)
    return alarms


@dataclass
class Settings:
    zip: str = ""
    lat: float | None = None
    lon: float | None = None
    place: str = ""
    timezone: str = "America/Chicago"
    alarms: list = field(default_factory=lambda: [Alarm()])     # up to MAX_ALARMS, each with its own id
    outside_times: list = field(default_factory=lambda: ["07:30", "12:00", "15:15"])  # bus, recess, walk home
    runs: str = "normal"                # "cold", "normal" or "warm": shifts the gear-up thresholds
    share: dict = field(default_factory=lambda: {"adsb": False, "cwop": False, "sondehub": False, "wsprnet": False})
    pin: str = ""                       # the grown-up PIN, salted and hashed (setup.py); empty until setup sets one

    @classmethod
    def load(cls, path: Path | None = None) -> "Settings":
        path = path or DATA_DIR / "settings.json"
        try:
            raw = json.loads(path.read_text())
        except (OSError, ValueError):
            return cls()
        old = raw.pop("alarm", None) if isinstance(raw, dict) else None     # before there were several: just one
        raw = _known(cls, raw)
        alarms = raw.pop("alarms", None)
        if not isinstance(alarms, list):
            alarms = [old if isinstance(old, dict) else {}]
        return _clean(cls(alarms=tidy_alarms([_clean(Alarm(**_known(Alarm, a)), Alarm()) for a in alarms if isinstance(a, dict)]), **raw), cls())

    @property
    def alarm(self) -> Alarm:
        """The first alarm (the one there was before there could be several). Off if there are none."""
        return self.alarms[0] if self.alarms else Alarm(enabled=False, days=[])

    def save(self, path: Path | None = None) -> None:
        """Write to a temporary file, then swap it in, so a power cut never leaves half a file."""
        path = path or DATA_DIR / "settings.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")   # one per writer
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)     # only this user can read the location
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(asdict(self), indent=2))
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
