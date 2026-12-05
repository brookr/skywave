"""Mission 1, Sky Command: the sky over your house, worked out on the Pi.

Positions come from Skyfield and the JPL DE421 ephemeris (downloaded once, about 17 MB), so the moon,
sun, planets and meteor showers work with no internet. Space station passes need a fresh orbit (TLE)
from CelesTrak every day or two; when it is too old the pass tile hides instead of guessing.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo

from skyfield import almanac
from skyfield.api import EarthSatellite, Loader, wgs84

from .config import DATA_DIR

PHASES8 = ["New moon", "Waxing crescent", "First quarter", "Waxing gibbous",
           "Full moon", "Waning gibbous", "Last quarter", "Waning crescent"]
PRINCIPAL = {0: "New moon", 1: "First quarter", 2: "Full moon", 3: "Last quarter"}
EVENT_ORDER = ["meteor", "rocket"]
COMPASS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]

# Major annual showers: (name, peak month, peak day, meteors per hour under a dark sky)
SHOWERS = [
    ("Quadrantids", 1, 3, 110), ("Lyrids", 4, 22, 18), ("Eta Aquariids", 5, 5, 50),
    ("Perseids", 8, 12, 100), ("Orionids", 10, 21, 20), ("Leonids", 11, 17, 15),
    ("Geminids", 12, 14, 150), ("Ursids", 12, 22, 10),
]
PLANETS = [("Mercury", "mercury"), ("Venus", "venus"), ("Mars", "mars"),
           ("Jupiter", "jupiter barycenter"), ("Saturn", "saturn barycenter")]


@lru_cache(maxsize=1)
def _sky():
    load = Loader(str(DATA_DIR / "skyfield"), verbose=False)
    return load.timescale(), load("de421.bsp")


def compass(az_degrees: float) -> str:
    return COMPASS[int((az_degrees % 360) / 45 + 0.5) % 8]


@dataclass
class Place:
    lat: float
    lon: float
    tz: str

    @property
    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.tz)


# ---------- moon ----------

def moon_state(when: datetime) -> dict:
    ts, eph = _sky()
    t = ts.from_datetime(when)
    angle = almanac.moon_phase(eph, t).degrees          # 0 new, 90 first quarter, 180 full, 270 last quarter
    illum = float(almanac.fraction_illuminated(eph, "moon", t))
    return {"angle": float(angle), "illumination": illum, "waxing": bool(angle < 180)}


def _principal_events(start: datetime, end: datetime) -> list[tuple[datetime, str]]:
    ts, eph = _sky()
    times, kinds = almanac.find_discrete(ts.from_datetime(start), ts.from_datetime(end), almanac.moon_phases(eph))
    return [(t.utc_datetime(), PRINCIPAL[int(k)]) for t, k in zip(times, kinds)]


def phase_timeline(start: datetime, end: datetime) -> list[tuple[datetime, str]]:
    """All eight phases as dated steps. In-between phases are dated halfway between the main ones."""
    ev = _principal_events(start - timedelta(days=8), end + timedelta(days=8))
    out: list[tuple[datetime, str]] = []
    for (t0, n0), (t1, _) in zip(ev, ev[1:]):
        out.append((t0, n0))
        out.append((t0 + (t1 - t0) / 2, PHASES8[(PHASES8.index(n0) + 1) % 8]))
    out.append(ev[-1])
    return out


def phase_name(when: datetime) -> str:
    """Name for one moment. Within a day of new, quarter or full, it gets that name."""
    for t, name in _principal_events(when - timedelta(days=2), when + timedelta(days=2)):
        if abs((t - when).total_seconds()) <= 86400:
            return name
    a = moon_state(when)["angle"]
    return PHASES8[[1, 3, 5, 7][int(a // 90)]]


def moon_row(when: datetime, place: Place) -> list[dict]:
    """The bottom row: two phases before today, today, and two after, with local dates."""
    today_name = phase_name(when)
    steps = phase_timeline(when - timedelta(days=20), when + timedelta(days=20))
    before = [s for s in steps if s[0] < when and s[1] != today_name]
    after = [s for s in steps if s[0] > when and s[1] != today_name]
    state = moon_state(when)

    def item(t, name, today=False):
        s = state if today else moon_state(t)
        return {"name": name, "date": t.astimezone(place.zone).date().isoformat(), "today": today,
                "illumination": round(s["illumination"], 3), "waxing": s["waxing"]}

    return [item(*before[-2]), item(*before[-1]), item(when, today_name, True), item(*after[0]), item(*after[1])]


# When a kid is out looking: 7 PM to 1 AM, every half hour, counting only the moments the sky is properly dark
# (sun 12+ degrees down; before that, twilight hides the faint stars anyway).
EVENING = [(19 + i // 2, 30 * (i % 2)) for i in range(13)]
STARS_OUT = -12
DARK_NIGHT = 0.25        # under this much moonlight on average, the Milky Way and faint stars show


def evening_times(d: date, place: Place) -> list[datetime]:
    """The evening that starts on day d: 7 PM to 1 AM the next morning, on the family's clock."""
    seven = datetime(d.year, d.month, d.day, 19, tzinfo=place.zone)
    return [seven + timedelta(minutes=30 * i) for i in range(len(EVENING))]


def dark_evening(d: date, place: Place) -> list[datetime]:
    """The evening's half hours when the sky is properly dark: in a northern summer that's only the end of it."""
    ts, eph = _sky()
    here = eph["earth"] + wgs84.latlon(place.lat, place.lon)
    times = evening_times(d, place)
    sun = here.at(ts.from_datetimes(times)).observe(eph["sun"]).apparent().altaz()[0].degrees
    return [x for x, a in zip(times, sun) if a < STARS_OUT]


def evening_moonlight(days: list[date], place: Place) -> dict[date, float | None]:
    """How much moonlight there is while a kid is out stargazing, from 0 (none) to 1 (full moon up all evening).

    A bright moon that rises after midnight leaves the evening dark; a thin crescent that sets at 8 PM barely
    counts. So it's the moon's brightness times whether it's up, averaged over the dark part of the evening.
    None when the sky never gets properly dark (summer nights far north).
    """
    if not days:
        return {}
    ts, eph = _sky()
    here = eph["earth"] + wgs84.latlon(place.lat, place.lon)
    times = [t for d in days for t in evening_times(d, place)]
    t = ts.from_datetimes(times)
    sun = here.at(t).observe(eph["sun"]).apparent().altaz()[0].degrees
    moon = here.at(t).observe(eph["moon"]).apparent().altaz()[0].degrees
    lit = almanac.fraction_illuminated(eph, "moon", t)
    out, n = {}, len(EVENING)
    for i, d in enumerate(days):
        light = [float(lit[j]) if moon[j] > 0 else 0.0 for j in range(i * n, (i + 1) * n) if sun[j] < STARS_OUT]
        out[d] = sum(light) / len(light) if light else None
    return out


def calendar(when: datetime, place: Place, events: dict[str, list[str]] | None = None) -> dict:
    """Five weeks, always: last week, this week, and the next three. Sunday first.

    "dark" is about the evening's moonlight, not the phase: a half moon that rises at midnight still makes a
    dark evening. Clouds come from the forecast, which m01_sky adds for the nights it reaches.
    """
    events = events or {}
    today = when.astimezone(place.zone).date()
    start = today - timedelta(days=(today.weekday() + 1) % 7 + 7)
    dates = [start + timedelta(days=i) for i in range(35)]
    light = evening_moonlight(dates, place)
    days = []
    for d in dates:
        ten_pm = datetime(d.year, d.month, d.day, 22, tzinfo=place.zone)
        s = moon_state(ten_pm)
        ev = list(events.get(d.isoformat(), []))
        for name, m, day, _ in SHOWERS:
            if (d.month, d.day) == (m, day):
                ev.append("meteor")
        days.append({"date": d.isoformat(), "illumination": round(s["illumination"], 3), "waxing": s["waxing"],
                     "moonlight": None if light[d] is None else round(light[d], 3),
                     "dark": light[d] is not None and light[d] < DARK_NIGHT, "past": d < today, "today": d == today,
                     "events": sorted(set(ev), key=lambda e: (EVENT_ORDER.index(e) if e in EVENT_ORDER else 99, e))})
    return {"start": start.isoformat(), "end": (start + timedelta(days=34)).isoformat(), "days": days}


# ---------- sun and planets ----------

def sun_times(when: datetime, place: Place) -> dict:
    ts, eph = _sky()
    local = when.astimezone(place.zone)
    midnight = datetime(local.year, local.month, local.day, tzinfo=place.zone)
    topos = wgs84.latlon(place.lat, place.lon)
    t, up = almanac.find_discrete(ts.from_datetime(midnight), ts.from_datetime(midnight + timedelta(days=1)),
                                  almanac.sunrise_sunset(eph, topos))
    out = {}
    for ti, u in zip(t, up):
        out["sunrise" if u else "sunset"] = ti.utc_datetime().astimezone(place.zone).isoformat(timespec="minutes")
    return out


def dark_times(when: datetime, place: Place, step_minutes: int = 20) -> list[datetime]:
    """Moments every 20 minutes when the sky is dark (sun 6+ degrees below the horizon) for "tonight": from now
    (or noon, if earlier) to midnight; after midnight and before 6 AM, the rest of the night that's still going.

    Worked out from the sun's height, not sunset times, so it is right everywhere: far north in summer the sky
    may never get dark (no times), and in polar night it is dark all afternoon.
    """
    ts, eph = _sky()
    here = eph["earth"] + wgs84.latlon(place.lat, place.lon)
    local = when.astimezone(place.zone)
    noon = datetime(local.year, local.month, local.day, 12, tzinfo=place.zone)
    late = datetime(local.year, local.month, local.day, 23, 59, tzinfo=place.zone)
    first = max(noon, local)
    if local.hour < 6:                                   # 1 AM: tonight is the night we're in, until dawn
        first, late = local, datetime(local.year, local.month, local.day, 8, tzinfo=place.zone)
    if first > late:
        return []
    n = int((late - first).total_seconds() // (step_minutes * 60)) + 1
    times = [first + timedelta(minutes=step_minutes * i) for i in range(n)]
    alt = here.at(ts.from_datetimes(times)).observe(eph["sun"]).apparent().altaz()[0].degrees
    return [t for t, a in zip(times, alt) if a < -6]


def planets_tonight(when: datetime, place: Place) -> list[dict]:
    """Planets higher than 10 degrees while the sky is dark, from now until midnight."""
    ts, eph = _sky()
    here = eph["earth"] + wgs84.latlon(place.lat, place.lon)
    samples = dark_times(when, place)
    if not samples:
        return []
    t = ts.from_datetimes(samples)
    out = []
    for label, key in PLANETS:
        alt, az, _ = here.at(t).observe(eph[key]).apparent().altaz()
        seen = [i for i in range(len(samples)) if alt.degrees[i] > 10]
        if seen:
            top = max(seen, key=lambda i: alt.degrees[i])
            out.append({"name": label, "from": samples[seen[0]].isoformat(timespec="minutes"),
                        "to": samples[seen[-1]].isoformat(timespec="minutes"),
                        "direction": compass(az.degrees[top]), "altitude": round(alt.degrees[top])})
    return out


def meteor_showers(when: datetime, place: Place, days_ahead: int = 60) -> list[dict]:
    """Shower peaks from last night to 60 days ahead, rated by the moon: under 30% lit is great, under 60% good."""
    today = when.astimezone(place.zone).date()
    out = []
    for name, m, d, rate in SHOWERS:
        for year in (today.year, today.year + 1):
            peak = date(year, m, d)
            if -1 <= (peak - today).days <= days_ahead:      # a peak last night still counts: showers last days
                moon = moon_state(datetime(year, m, d, 23, tzinfo=place.zone))["illumination"]
                rating = "great" if moon < 0.3 else "good" if moon < 0.6 else "washed out by the moon"
                out.append({"name": name, "peak": peak.isoformat(), "per_hour": rate, "moon": round(moon, 2), "rating": rating})
    return sorted(out, key=lambda x: x["peak"])


# ---------- space station ----------

def iss_passes(when: datetime, place: Place, tle: list[str], days: float = 5, max_tle_age_days: float = 5) -> list[dict]:
    """Passes you can see in the next 5 days (as far as the orbit data can be trusted): station in sunlight, sky dark at your house (sun below -6 degrees),
    higher than 10 degrees. A pass that climbs to 40 degrees or more is "very bright", lower ones "bright".

    Each pass is checked every 10 seconds, not just at its highest point: in the evening the station often
    slides into Earth's shadow before it peaks, and that first part is still a great pass. A pass already
    overhead counts until it's over. Predictions stop where the orbit would be too old to trust.
    `fades` says whether it slid into Earth's shadow while still up, the way you'd see it vanish mid-sky;
    the sky screen keeps that to itself, because it's the answer to a Mission 1 question.
    """
    ts, eph = _sky()
    sat = EarthSatellite(tle[-2], tle[-1], tle[0].strip() if len(tle) == 3 else "ISS", ts)
    t_now = ts.from_datetime(when)
    trust_until = sat.epoch + max_tle_age_days
    if abs(t_now - sat.epoch) > max_tle_age_days:
        return []
    end = min(ts.from_datetime(when + timedelta(days=days)), trust_until)
    if end.tt <= t_now.tt:
        return []
    topos = wgs84.latlon(place.lat, place.lon)
    here = eph["earth"] + topos
    search_from = ts.from_datetime(when - timedelta(minutes=20))
    # search 20 minutes past the end, so a pass that rises before the cutoff isn't lost because it sets after
    times, kinds = sat.find_events(topos, search_from, ts.tt_jd(end.tt + 20 / 1440), altitude_degrees=10.0)
    out = []
    rises = [t for t, k in zip(times, kinds) if k == 0]
    sets = [t for t, k in zip(times, kinds) if k == 2]
    for rise in rises:
        if rise.tt > end.tt:
            break
        set_ = next((s for s in sets if s.tt > rise.tt), None)
        if set_ is None:
            break
        n = max(2, int((set_.tt - rise.tt) * 86400 // 10) + 1)
        sample = ts.tt_jd([rise.tt + (set_.tt - rise.tt) * i / (n - 1) for i in range(n)])
        alt, az, _ = (sat - topos).at(sample).altaz()
        sun_alt = here.at(sample).observe(eph["sun"]).apparent().altaz()[0].degrees
        lit = sat.at(sample).is_sunlit(eph)
        seen = [i for i in range(n) if lit[i] and sun_alt[i] < -6 and alt.degrees[i] >= 10 and sample[i].tt >= t_now.tt]
        if not seen:
            continue
        first, last = seen[0], seen[-1]
        top = round(max(alt.degrees[i] for i in seen))     # the height shown, and the one brightness is judged by
        start = sample[first].utc_datetime()
        # it "fades out" if it goes into Earth's shadow while still well above the horizon
        fades = any(not lit[i] and alt.degrees[i] >= 10 for i in range(last + 1, n))
        out.append({"start": start.astimezone(place.zone).isoformat(timespec="minutes"),
                    "from": compass(az.degrees[first]), "to": compass(az.degrees[last]), "max_altitude": top,
                    "minutes": max(1, round((sample[last].tt - sample[first].tt) * 1440)),
                    "brightness": "very bright" if top >= 40 else "bright", "fades": bool(fades)})
    return out


# ---------- pointing at things, for the logbook ----------

# The five pictures of a kid pointing, low to high. Near a boundary (within ANGLE_SLACK), either picture counts.
ANGLES = [("along the ground", 0, 10), ("low", 10, 30), ("halfway up", 30, 55), ("high", 55, 80), ("straight up", 80, 90)]
ANGLE_SLACK = 5
BODIES = {"moon": "moon", "sun": "sun"} | {label: key for label, key in PLANETS}


def position(name: str, when: datetime, place: Place) -> dict:
    """Where the moon or a planet was at one moment: height above the horizon (degrees) and compass direction."""
    ts, eph = _sky()
    here = eph["earth"] + wgs84.latlon(place.lat, place.lon)
    alt, az, _ = here.at(ts.from_datetime(when)).observe(eph[BODIES[name]]).apparent().altaz()
    return {"altitude": float(alt.degrees), "direction": compass(az.degrees)}


def angle_for(altitude: float) -> int:
    """Which pointing picture fits a height best."""
    for i, (_, lo, hi) in enumerate(ANGLES):
        if altitude < hi:
            return i
    return len(ANGLES) - 1


def angle_matches(choice: int, altitude: float) -> bool:
    """The kid's picture fits if the height is inside it, or within ANGLE_SLACK degrees of its edges."""
    if not 0 <= choice < len(ANGLES) or altitude < 0:
        return False
    _, lo, hi = ANGLES[choice]
    return lo - ANGLE_SLACK <= altitude <= hi + ANGLE_SLACK


def moon_findable(when: datetime) -> bool:
    """Within about two days of new moon it's too thin and too close to the sun to find."""
    return moon_state(when)["illumination"] >= 0.06


def next_up(name: str, when: datetime, place: Place, hours: int = 72, min_altitude: float = 10,
            awake: tuple[int, int] = (6, 21), step_minutes: int = 15) -> datetime | None:
    """The first time, from now, that the moon or a planet is well up while a kid is awake (6 AM to 9 PM).
    For planets the sky must be dark too (sun 6 degrees down). The moon counts in daylight: you can see it."""
    ts, eph = _sky()
    here = eph["earth"] + wgs84.latlon(place.lat, place.lon)
    n = hours * 60 // step_minutes
    times = [when + timedelta(minutes=step_minutes * i) for i in range(n + 1)]
    t = ts.from_datetimes(times)
    alt = here.at(t).observe(eph[BODIES[name]]).apparent().altaz()[0].degrees
    sun = here.at(t).observe(eph["sun"]).apparent().altaz()[0].degrees
    for i, when_i in enumerate(times):
        local = when_i.astimezone(place.zone)
        if not awake[0] <= local.hour < awake[1] or alt[i] < min_altitude:
            continue
        if name == "moon" and not moon_findable(when_i):
            continue
        if name != "moon" and sun[i] > -6:
            continue
        return when_i
    return None


def full_moons(start: datetime, end: datetime) -> list[datetime]:
    return [t for t, name in _principal_events(start, end) if name == "Full moon"]
