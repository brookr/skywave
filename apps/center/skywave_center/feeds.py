"""Internet sky feeds, cached on the device. Every tile still works, or hides, when the internet is down.

In demo mode (SKYWAVE_DEMO=1) nothing is fetched: answers come from apps/demo-data, recorded by
tools/refresh_demo_data.py, so screens and bench tests are the same every run.

Rules every feed follows:
- A download is only cached if it parses as that feed. An error page served with "200 OK" (a captive
  portal, a maintenance page) never replaces good data.
- Cache files are named after the exact URL, so changing the ZIP code never shows the old town's weather.
- After a failed download the feed isn't retried for a few minutes, so a dead network can't make a
  screen wait through timeout after timeout.
- Each feed function returns None (or an empty list) for anything it doesn't understand. It never raises.
- Location: the weather service needs to know where you are to send a forecast. It gets the location
  rounded to 2 decimals (about a kilometer), never the ZIP code or anything else.
"""
from __future__ import annotations

import hashlib
import html
import json
import math
import os
import re
import threading
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from .config import DATA_DIR

DEMO_DIR = Path(__file__).resolve().parents[2] / "demo-data"
UA = "skywave-center/0.1 (family radio kit)"
TIMEOUT = 8                 # seconds per download
BACKOFF = 300               # seconds to leave a feed alone after it fails
MAX_BYTES = 5_000_000

SOURCES = {
    "iss_tle": ("https://celestrak.org/NORAD/elements/gp.php?CATNR=25544&FORMAT=TLE", 12 * 3600),
    "launches": ("https://ll.thespacedevs.com/2.3.0/launches/upcoming/?limit=10&mode=normal", 3 * 3600),
    # APOD now lives at science.nasa.gov. On 28 Nov 2026 the old api.nasa.gov endpoint answered with a placeholder (NASA logo).
    "apod": ("https://science.nasa.gov/feed/apod-basic/", 6 * 3600),
    "kp_forecast": ("https://services.swpc.noaa.gov/products/noaa-planetary-k-index-forecast.json", 3 * 3600),
    "nws_point": ("https://api.weather.gov/points/{lat:.2f},{lon:.2f}", 30 * 86400),
}
_failed: dict[str, float] = {}


def demo() -> bool:
    return os.environ.get("SKYWAVE_DEMO") == "1"


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/geo+json, application/json, text/plain"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return r.read(MAX_BYTES)


# ---------- what a good answer looks like, per feed ----------

def _json(text: str | None):
    try:
        return json.loads(text) if text else None
    except ValueError:
        return None


def _tle_lines(text: str | None) -> list[str] | None:
    lines = [l.strip() for l in (text or "").splitlines() if l.strip()]
    if len(lines) >= 2 and lines[-2].startswith("1 ") and lines[-1].startswith("2 ") and min(len(lines[-2]), len(lines[-1])) >= 69:
        return lines[-3:] if len(lines) >= 3 else lines[-2:]
    return None


# HTML named entities (&nbsp; &rsquo; ...) are not XML. Turn them into characters before parsing.
_XML_ENTITIES = {"amp", "lt", "gt", "quot", "apos"}


def _fix_entity(m: re.Match) -> str:
    if m.group(1) in _XML_ENTITIES:
        return m.group(0)
    ch = html.unescape(m.group(0))
    if ch == m.group(0):
        return ""                                       # unknown entity: drop it rather than lose the whole feed
    return html.escape(ch, quote=True)                  # &AMP; -> &amp;, &QUOT; -> &quot; (safe in attributes too)


def _fix_entities(text: str) -> str:
    return re.sub(r"&([A-Za-z][A-Za-z0-9]*);", _fix_entity, text)


def _rss_item(text: str | None):
    if not text:
        return None
    try:
        channel = ET.fromstring(_fix_entities(text)).find("channel")
    except ET.ParseError:
        return None
    return channel.find("item") if channel is not None else None


FORECAST_URL = re.compile(r"^https://api\.weather\.gov/gridpoints/[A-Z]{3}/\d+,\d+/forecast/hourly$")
IMAGE_HOSTS = ("nasa.gov",)                 # the touchscreen only loads pictures from NASA


def _forecast_url(point) -> str | None:
    """Where the weather service says this spot's hourly forecast lives, if it's really the weather service."""
    url = ((point or {}).get("properties") or {}).get("forecastHourly") if isinstance(point, dict) else None
    return url if isinstance(url, str) and FORECAST_URL.match(url) else None


def _apod_ok(item) -> bool:
    return item is not None and bool((item.findtext("title") or "").strip())


VALID = {
    "iss_tle": lambda t: _tle_lines(t) is not None,
    "apod": lambda t: _apod_ok(_rss_item(t)),
    "launches": lambda t: isinstance(_json(t), dict) and bool(_json(t).get("results")) and isinstance(_json(t)["results"], list),
    "kp_forecast": lambda t: bool(_kp_rows(_json(t))),
    "nws_point": lambda t: _forecast_url(_json(t)) is not None,
    "nws_hourly": lambda t: isinstance(_json(t), dict) and isinstance((_json(t).get("properties") or {}).get("periods"), list),
}


def _cache_file(name: str, url: str) -> Path:
    default = SOURCES.get(name, (None,))[0]
    if url == default:
        return DATA_DIR / "cache" / f"{name}.txt"
    return DATA_DIR / "cache" / f"{name}-{hashlib.sha1(url.encode()).hexdigest()[:12]}.txt"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")   # one temp file per writer
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)    # caches hold the rough location: private
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.replace(tmp, path)               # readers never see half a file


def fetch(name: str, url: str | None = None, max_age: int | None = None, **fmt) -> str | None:
    """Return the feed's text: fresh cache, else the internet, else stale cache, else None."""
    if demo():
        f = DEMO_DIR / f"{name}.txt"
        return f.read_text() if f.exists() else None
    src_url, src_age = SOURCES.get(name, (url, 3600))
    url = (url or src_url).format(**fmt)
    max_age = max_age or src_age
    cache = _cache_file(name, url)
    try:
        stale = cache.read_text() if cache.exists() else None
        if stale is not None and not VALID.get(name, lambda t: True)(stale):
            stale = None                                # a cache that isn't a good answer is no cache at all
        fresh = stale is not None and time.time() - cache.stat().st_mtime < max_age
    except (OSError, UnicodeDecodeError):              # a damaged cache file is just a miss
        stale, fresh = None, False
    if fresh:
        return stale
    if time.time() - _failed.get(url, 0) < BACKOFF:
        return stale
    try:
        text = _get(url).decode("utf-8", errors="replace")
        if not VALID.get(name, lambda t: True)(text):
            raise ValueError(f"{name}: not a valid answer")
    except Exception:
        _failed[url] = time.time()
        return stale
    _failed.pop(url, None)
    try:
        _write(cache, text)
    except OSError:                                     # full or read-only card: still show today's answer
        pass
    return text


def fetch_json(name: str, **kw):
    return _json(fetch(name, **kw))


# ---------- each feed, shaped for the screen ----------

def iss_tle() -> list[str] | None:
    return _tle_lines(fetch("iss_tle"))


def hourly_forecast(lat: float, lon: float) -> list[dict] | None:
    try:
        if demo():
            return fetch_json("nws_hourly")
        url = _forecast_url(fetch_json("nws_point", lat=lat, lon=lon))
        if not url:
            return None
        data = fetch_json("nws_hourly", url=url, max_age=3600)
        periods = ((data or {}).get("properties") or {}).get("periods")
        if not isinstance(periods, list):
            return None
        out = [h for p in periods if (h := _period(p))]
        return out or None
    except (KeyError, TypeError, AttributeError):
        return None


WET_WORDS = re.compile(r"rain|snow|shower|drizzle|storm|sleet", re.I)


def _period(p) -> dict | None:
    """One forecast hour, or None if it's malformed (one bad hour never hides the rest)."""
    if not isinstance(p, dict):
        return None
    try:
        start = datetime.fromisoformat(p["startTime"])
        end = datetime.fromisoformat(p["endTime"]) if p.get("endTime") else None
        temp = float(p["temperature"])
    except (KeyError, TypeError, ValueError):
        return None
    if not math.isfinite(temp):
        return None
    sky = p.get("shortForecast") if isinstance(p.get("shortForecast"), str) else ""
    chance = (p.get("probabilityOfPrecipitation") or {}).get("value") if isinstance(p.get("probabilityOfPrecipitation"), dict) else None
    known = isinstance(chance, (int, float)) and not isinstance(chance, bool)
    if not known:
        chance = 60 if WET_WORDS.search(sky) else 0     # no number given: a forecast that says rain means rain
    return {"start": start.isoformat(), "end": end.isoformat() if end else None, "temp_f": round(temp),
            "wind": p.get("windSpeed") if isinstance(p.get("windSpeed"), str) else "", "rain_chance": chance,
            "rain_known": known, "sky": sky}


def launches() -> list[dict]:
    data = fetch_json("launches")
    results = data.get("results") if isinstance(data, dict) else None
    out = []
    def d(v):
        return v if isinstance(v, dict) else {}

    def text(v):
        return v if isinstance(v, str) and v else None

    for l in results if isinstance(results, list) else []:
        if not isinstance(l, dict):
            continue
        pad, loc = d(l.get("pad")), d(d(l.get("pad")).get("location"))
        out.append({"name": text(l.get("name")), "net": text(l.get("net")), "status": text(d(l.get("status")).get("abbrev")),
                    "where": text(loc.get("name")) or text(pad.get("name")),
                    "country": text(d(pad.get("country")).get("alpha_2_code")) or text(loc.get("country_code"))})
    return out


def _strip(text: str | None) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", "", html.unescape(text or "")))
    text = re.sub(r"<[^>]+>", "", text)            # tags that were escaped once
    return re.sub(r"\s+", " ", text).replace("Explanation:", "").strip()


def _https(url: str | None, hosts: tuple[str, ...] | None = None) -> str:
    url = (url or "").strip()
    u = urlparse(url)
    if u.scheme != "https" or re.search(r"[\s\"'<>]", url) or not u.hostname:
        return ""
    if hosts and not any(u.hostname == h or u.hostname.endswith("." + h) for h in hosts):
        return ""
    return url


def apod(key: str | None = None) -> dict | None:
    """Today's Astronomy Picture of the Day from NASA's own APOD feed. No key needed."""
    item = _rss_item(fetch("apod"))
    if item is None:
        return None
    ns = "{https://science.nasa.gov/apod/}"
    hd = _https(item.findtext(ns + "hdurl"), IMAGE_HOSTS)
    image = bool(re.search(r"\.(jpe?g|png|gif|webp)$", urlparse(hd).path, re.I))
    return {"title": _strip(item.findtext("title")) or "Picture of the day", "date": item.findtext("pubDate"),
            "explanation": _strip(item.findtext(ns + "explanation") or item.findtext("description")),
            "media_type": "image" if image else "other", "url": hd, "hdurl": hd,
            "alt": _strip(item.findtext(ns + "alt")), "credit": _strip(item.findtext(ns + "credit")),   # empty: APOD didn't say
            "page": _https(item.findtext("link"))}


def _kp_rows(rows) -> list[dict]:
    if not isinstance(rows, list) or not rows:
        return []
    if isinstance(rows[0], list):                       # older format: header row then lists
        rows = [dict(zip(rows[0], r)) for r in rows[1:] if isinstance(r, list)]
    out = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        kp = r.get("kp", r.get("Kp"))
        try:
            kp = float(kp)
        except (TypeError, ValueError):
            continue
        if math.isfinite(kp) and 0 <= kp <= 9:
            out.append(r | {"kp": kp})
    return out


def _tag_time(tag) -> datetime | None:
    try:
        t = datetime.fromisoformat(str(tag).replace(" ", "T").replace("Z", ""))
    except ValueError:
        return None
    return t.replace(tzinfo=timezone.utc) if t.tzinfo is None else t


def kp_tonight(now: datetime | None = None, tz: str | None = None) -> float | None:
    """The strongest predicted Kp for tonight (dusk to dawn, about 18:00 to 06:00 local), or the latest reading."""
    rows = _kp_rows(fetch_json("kp_forecast"))
    if not rows:
        return None
    if now is not None:
        local = now.astimezone(ZoneInfo(tz)) if tz else now
        start = local.replace(hour=18, minute=0, second=0, microsecond=0)
        if local.hour < 6:
            start -= timedelta(days=1)
        end = start + timedelta(hours=12)
        # each row is a 3-hour block starting at time_tag (UTC); keep blocks that overlap tonight
        tonight = [r["kp"] for r in rows if (t := _tag_time(r.get("time_tag"))) and start - timedelta(hours=3) < t < end]
        return max(tonight) if tonight else None        # nothing for tonight: an old forecast isn't tonight's
    ahead = [r["kp"] for r in rows if (r.get("observed") or "") in ("predicted", "estimated")]
    return max(ahead[:8]) if ahead else rows[-1]["kp"]


# The north geomagnetic pole (IGRF-14 dipole, 2025). The aurora follows magnetic latitude, not the map's.
POLE_LAT, POLE_LON = 80.8, -72.7


def geomagnetic_latitude(lat: float, lon: float) -> float:
    p, l, pl = math.radians(POLE_LAT), math.radians(lat), math.radians(lon - POLE_LON)
    return math.degrees(math.asin(math.sin(l) * math.sin(p) + math.cos(l) * math.cos(p) * math.cos(pl)))


def aurora_chance(kp: float | None, lat: float, lon: float = -95.0) -> str | None:
    """Rough guide from NOAA's viewing tips: each step of Kp brings the aurora about 2 degrees of magnetic
    latitude further from the pole (Kp 5 reaches about 55 degrees, Kp 9 about 47: the May 2024 storm
    was seen across Kansas and Missouri)."""
    if kp is None:
        return None
    need = (65 - abs(geomagnetic_latitude(lat, lon))) / 2
    return "likely" if kp >= need else "possible" if kp >= need - 1 else "low"
