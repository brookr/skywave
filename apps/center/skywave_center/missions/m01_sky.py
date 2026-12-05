"""Mission 1, Sky Command: everything the screen shows, assembled from sky.py, feeds.py, gear.py, alarm.py."""
from __future__ import annotations

import json
import threading

import traceback
from datetime import date, datetime, timedelta

from .. import alarm as alarm_mod, feeds, gear, sky
from ..config import Settings

MANIFEST = {
    "mission": 1,
    "features": ["moon-phases", "planets-tonight", "space-station-passes", "meteor-showers", "rocket-launches",
                 "nasa-picture", "aurora-chance", "sunrise-alarm", "sky-tiles", "internet-sky-tiles", "gear-up",
                 "setup-screen", "alarm-settings", "mission-levels", "logbook", "grown-up-summary"],
    "api": ["/api/sky", "/api/calendar", "/api/gear", "/api/alarm", "/api/settings", "/api/progress"],
    # the level tasks and logbook counters this mission's code checks (missions/m01_levels.py)
    "tasks": ["m01-l1-setup", "m01-l1-alarm", "m01-l1-tour", "m01-l2-moon", "m01-l2-planet", "m01-l2-station",
              "m01-l3-full-moon", "m01-l3-plan-pass", "m01-l3-meteors"],
    "logbook": ["moonspotting", "station-sightings", "planets-seen", "days-online"],
}


def place(s: Settings) -> sky.Place:
    return sky.Place(s.lat, s.lon, s.timezone)


def short_sky(forecast: str) -> str:
    """NWS words, cut to fit a tile: "Slight Chance Light Rain" -> "Rain?"."""
    f = (forecast or "").lower()
    maybe = "?" if "chance" in f else ""
    for word, short in (("snow", "Snow"), ("thunder", "Storms"), ("rain", "Rain"), ("shower", "Rain"), ("drizzle", "Drizzle"), ("fog", "Fog")):
        if word in f:
            return short + maybe
    if "mostly cloudy" in f or f.strip() == "cloudy":
        return "Cloudy"
    if "partly" in f:
        return "Some clouds"
    if "clear" in f or "sunny" in f:
        return "Clear"
    words = (forecast or "").split()
    return words[0] if words else "--"


def _launch_events(now: datetime, p: sky.Place) -> tuple[list[dict], dict[str, list[str]]]:
    out, by_day = [], {}
    for l in feeds.launches():
        try:
            t = datetime.fromisoformat(str(l["net"]).replace("Z", "+00:00")).astimezone(p.zone)
        except (TypeError, ValueError):
            continue                                    # no date yet ("TBD"): not on the calendar
        by_day.setdefault(t.date().isoformat(), []).append("rocket")
        if t >= now:
            out.append(l | {"local": t.isoformat(timespec="minutes")})
    return out, by_day


def _safe(fn, fallback):
    """One tile's data. If its feed sends something odd, that tile hides; the rest of the screen still works."""
    try:
        return fn()
    except Exception:
        traceback.print_exc()
        return fallback


def sky_screen(s: Settings, now: datetime) -> dict:
    p = place(s)
    local = now.astimezone(p.zone)
    launches = _safe(lambda: _launch_events(now, p)[0], [])
    tle = _safe(feeds.iss_tle, None)
    kp = _safe(lambda: feeds.kp_tonight(now, s.timezone), None)
    hours = _safe(lambda: feeds.hourly_forecast(s.lat, s.lon), None) or []
    # the "tonight" tile is about 8 PM; later in the evening, or after midnight, it's about the hour now
    eight = local.replace(hour=20, minute=0, second=0, microsecond=0)
    late = local > eight or local.hour < 6
    when = local if late else eight
    tonight = gear._at(hours, when)
    stargaze = gear.gear_up(hours, [when], s.runs) if tonight else None
    return {
        "place": s.place,
        "moon": {"row": sky.moon_row(now, p), "name": sky.phase_name(now), **sky.moon_state(now)},
        "sun": sky.sun_times(now, p),
        # where to face is a finding aid; how high it gets is what the planet check asks, so it stays here
        "planets": [{k: v for k, v in x.items() if k != "altitude"} for x in sky.planets_tonight(now, p)],
        "meteors": sky.meteor_showers(now, p),
        # where a pass ends and whether it fades out answer a level 2 question, so the screen doesn't get them
        "iss": [{k: v for k, v in x.items() if k not in ("fades", "to")} for x in (_safe(lambda: sky.iss_passes(now, p, tle), []) if tle else [])],
        "launches": launches[:5],
        "apod": _safe(feeds.apod, None),
        "sun_activity": {"kp": kp, "aurora": feeds.aurora_chance(kp, s.lat, s.lon)},
        "tonight": {"at": "now" if late else "8 PM", "sky": short_sky(tonight["sky"]) if tonight else None,
                    "temp_f": tonight["temp_f"] if tonight else None, "gear": stargaze["items"] if stargaze else []},
    }


def night_sky(hours: list[dict], d, p: sky.Place) -> str | None:
    """"clear" or "cloudy" for the dark part of the evening that starts on day d (7 PM to 1 AM, sun 12 degrees
    down: the same hours the moonlight is judged on), from the hourly forecast. None when the forecast doesn't
    reach most of those hours (about a week out, or tonight's are mostly over) or the sky never gets dark."""
    if not hours:
        return None
    ends = sky.evening_times(d, p)[-1]                 # 1 AM: the hour that starts then is past the evening
    on_the_hour = [t for t in sky.dark_evening(d, p) if t.minute == 0 and t < ends]
    covered = [h for t in on_the_hour if (h := gear._at(hours, t))]
    if not covered or len(covered) < min(3, len(on_the_hour)):
        return None
    # an hour whose rain chance the forecast didn't give can't count as clear: unknown isn't dry
    clear = sum(1 for h in covered if short_sky(h["sky"]) == "Clear" and h.get("rain_known", True) and h["rain_chance"] < 30)
    return "clear" if clear * 3 >= len(covered) * 2 else "cloudy"


def calendar_screen(s: Settings, now: datetime) -> dict:
    """The sky calendar. A sparkle marks the best nights for stars: little moonlight in the evening, and a
    forecast that says clear. Nights past the forecast's reach can only be judged by the moon."""
    p = place(s)
    _, by_day = _safe(lambda: _launch_events(now - timedelta(days=14), p), ([], {}))
    cal = sky.calendar(now, p, by_day)
    hours = _safe(lambda: feeds.hourly_forecast(s.lat, s.lon), None) or []
    for d in cal["days"]:
        clouds = None if d["past"] else _safe(lambda: night_sky(hours, date.fromisoformat(d["date"]), p), None)
        d["clouds"] = clouds
        d["best"] = d["dark"] and clouds == "clear"
        d["mark"] = night_mark(d)
    return cal


def night_mark(d: dict) -> str:
    """The calendar's mark for a night still to come: "best" (a sparkle), "cloudy" (dark, but the forecast says
    clouds), "maybe" (dark, past the forecast's reach), or "" (too much moonlight, or already over)."""
    if d["past"] or not d["dark"]:
        return ""
    return {"clear": "best", "cloudy": "cloudy", None: "maybe"}[d["clouds"]]


def gear_screen(s: Settings, now: datetime) -> dict:
    p = place(s)
    hours = _safe(lambda: feeds.hourly_forecast(s.lat, s.lon), None) or []
    local = now.astimezone(p.zone)
    day = local if local.hour < 16 else local + timedelta(days=1)
    times = [day.replace(hour=int(t[:2]), minute=int(t[3:]), second=0, microsecond=0) for t in s.outside_times]
    word = "today" if day is local else "tomorrow"
    return gear.gear_up(hours, times, s.runs, day=word) | {"for": day.date().isoformat()}


SILENCED: dict = {"by": None}     # alarm id -> the local date that alarm was silenced on
_silence_lock = threading.Lock()  # a first read after a restart never publishes over a silence just made


def _silence_file():
    """On disk in DATA_DIR; demo mode keeps it in memory only, so demo runs never leave state behind."""
    from ..config import DATA_DIR
    return None if feeds.demo() else DATA_DIR / "silenced.txt"


def _silenced() -> dict:
    """Kept on disk too, so restarting the app during a ring doesn't start the alarm again. The file was once
    just a date, when there was only one alarm: that was alarm 1's."""
    if SILENCED["by"] is None:
        by = {}
        try:
            f = _silence_file()
            text = f.read_text().strip() if f and f.exists() else ""
            try:
                raw = json.loads(text) if text.startswith("{") else ({"1": text} if text else {})
                by = {int(k): v for k, v in raw.items() if isinstance(v, str)}
            except (ValueError, AttributeError):
                pass
        except OSError:
            pass
        with _silence_lock:
            if SILENCED["by"] is None:      # only once it's read, and only if a silence didn't land meanwhile
                SILENCED["by"] = by
    return SILENCED["by"]


def _keep_silenced(by: dict) -> None:
    with _silence_lock:
        SILENCED["by"] = by
    try:
        f = _silence_file()
        if f:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps({str(k): v for k, v in by.items()}))
    except OSError:
        pass


def alarm_screen(s: Settings, now: datetime) -> dict:
    return alarm_mod.combined(s.alarms, now, s.timezone, silenced=_silenced())


def silence_alarm(s: Settings, now: datetime) -> dict:
    """Silences the alarms ringing now, and one set to ring within a minute of them (two set a minute apart
    would otherwise take two taps). A later alarm that is only glowing keeps going: it's the "get up for real"
    one, however close it is when the tap comes. While nothing rings, the tap silences the glow on screen. At
    night it does nothing."""
    by = dict(_silenced())
    states = [(a, alarm_mod.state(a, now, s.timezone, silenced=by.get(a.id))) for a in s.alarms]
    at = lambda a, st: alarm_mod.occurrence(a, date.fromisoformat(st["date"]), s.timezone)
    rings = [at(a, st) for a, st in states if st["mode"] == "ring"]
    quiet = [(a, st) for a, st in states if st["mode"] == "ring"
             or (rings and st["mode"] == "glow" and at(a, st) - max(rings) <= timedelta(minutes=1))]
    if not quiet:
        shown = alarm_screen(s, now)
        quiet = [(a, st) for a, st in states if a.id == shown["id"] and st["mode"] == "glow"]
    for a, st in quiet:
        by[a.id] = st["date"]
    if by != _silenced():
        _keep_silenced(by)
    return alarm_screen(s, now)


def clear_silence(ids) -> None:
    """An alarm moved to a new time starts unsilenced, even on a day it was silenced (server.py decides which).
    The others stay as they were, so editing the weekend alarm doesn't wake the one just silenced."""
    by = {k: v for k, v in _silenced().items() if k not in set(ids)}
    if by != _silenced():
        _keep_silenced(by)
