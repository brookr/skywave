"""Feeds: rules that mutation testing showed no test was checking.

Each test asserts what feeds.py's documented rules and the real feed formats say should happen
(NOAA SWPC Kp JSON, NWS points/hourly JSON, Launch Library 2, NASA's APOD RSS, CelesTrak TLE).
"""
import io
import json
import os
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from skywave_center import feeds

CHICAGO = "America/Chicago"


@pytest.fixture
def live(monkeypatch, tmp_path):
    """Live mode with an isolated cache folder and no real internet. Responses may be str or raw bytes."""
    monkeypatch.delenv("SKYWAVE_DEMO", raising=False)
    monkeypatch.setattr(feeds, "_failed", {})
    monkeypatch.setattr(feeds, "DATA_DIR", tmp_path)
    calls = []

    def fake_get(url):
        calls.append(url)
        resp = fake_get.responses.get(url, fake_get.default)
        if isinstance(resp, Exception):
            raise resp
        return resp if isinstance(resp, bytes) else resp.encode()

    fake_get.responses, fake_get.default, fake_get.calls = {}, OSError("offline"), calls
    monkeypatch.setattr(feeds, "_get", fake_get)
    return fake_get


def feed_text(monkeypatch, name, text):
    monkeypatch.setattr(feeds, "fetch", lambda n, **kw: text if n == name else None)


# ---------- downloading ----------

class FakeResponse(io.BytesIO):
    """What urllib.request.urlopen hands back: a readable body usable in a with-block."""


def test_downloads_identify_the_app_ask_for_json_and_have_a_time_limit(monkeypatch):
    """api.weather.gov refuses requests with no User-Agent and serves GeoJSON (application/geo+json);
    a timeout keeps a dead network from freezing the screen."""
    seen = {}

    def fake_urlopen(req, timeout=None):
        seen["req"], seen["timeout"] = req, timeout
        return FakeResponse(b'{"ok": true}')

    monkeypatch.setattr(feeds.urllib.request, "urlopen", fake_urlopen)
    url = "https://api.weather.gov/points/39.10,-94.58"
    assert feeds._get(url) == b'{"ok": true}'
    req = seen["req"]
    assert req.full_url == url
    assert req.get_header("User-agent")
    accept = [m.split(";")[0].strip().lower() for m in (req.get_header("Accept") or "").split(",")]
    assert "application/geo+json" in accept and "application/json" in accept
    assert seen["timeout"] is not None and 0 < seen["timeout"] <= 30


def test_a_runaway_download_is_cut_off(monkeypatch):
    body = b"x" * (feeds.MAX_BYTES + 1000)
    monkeypatch.setattr(feeds.urllib.request, "urlopen", lambda req, timeout=None: FakeResponse(body))
    assert len(feeds._get("https://services.swpc.noaa.gov/x.json")) <= feeds.MAX_BYTES


# ---------- caching ----------

KP = '[{"time_tag":"2026-11-28T00:00:00","kp":3.0,"observed":"predicted"}]'
HOURLY_URL = "https://api.weather.gov/gridpoints/EAX/44,51/forecast/hourly"
POINT_URL = "https://api.weather.gov/points/39.10,-94.58"
POINT = json.dumps({"properties": {"gridId": "EAX", "gridX": 44, "gridY": 51, "forecastHourly": HOURLY_URL}})


@pytest.mark.parametrize("name,fmt,answer", [
    ("kp_forecast", {}, KP),                                         # a feed's usual address
    ("nws_point", {"lat": 39.0997, "lon": -94.5786}, POINT),         # a per-location address
])
def test_first_boot_creates_the_cache_folder_and_keeps_the_feed_in_it(live, monkeypatch, tmp_path, name, fmt, answer):
    data = tmp_path / "fresh-card" / "data"            # a brand-new SD card: the data folder isn't there yet
    monkeypatch.setattr(feeds, "DATA_DIR", data)
    live.responses = {feeds.SOURCES["kp_forecast"][0]: KP, POINT_URL: POINT}
    assert feeds.fetch(name, **fmt) == answer
    assert [p.name for p in data.iterdir()] == ["cache"]          # the exact folder name, even on a case-blind disk
    assert [f.read_text() for f in (data / "cache").iterdir()] == [answer]
    assert feeds.fetch(name, **fmt) == answer and len(live.calls) == 1     # the second time comes from the cache


APOD_RSS = """<?xml version="1.0" encoding="UTF-8" ?>
<rss version="2.0" xmlns:apod="https://science.nasa.gov/apod/"><channel><title>APOD Basic</title>
<item>
<title>{title}</title>
<link>https://science.nasa.gov/image-article/apod-2026-november-28-apollo-17-vip-site-anaglyph/</link>
<pubDate>Sat, 28 Nov 2026 05:05:00 +0000</pubDate>
<apod:hdurl>{hdurl}</apod:hdurl>
<apod:credit><![CDATA[<a href="https://www.nasa.gov/">Gene Cernan</a>, Apollo 17, NASA]]></apod:credit>
<apod:alt>Lunar rover on the Moon.</apod:alt>
<apod:explanation><![CDATA[<strong>Explanation:</strong> Get out your red/blue glasses for this stereo scene of the Moon.]]></apod:explanation>
<description>{desc}</description>
</item></channel></rss>"""
NASA_JPG = "https://assets.science.nasa.gov/dynamicimage/assets/science/cds/apod/apod/2026/november/a17anaglyph.jpg"


def apod_rss(title="Apollo 17 VIP Site Anaglyph", hdurl=NASA_JPG, desc="Get out your red/blue glasses."):
    return APOD_RSS.format(title=title, hdurl=hdurl, desc=desc)


def test_a_good_picture_of_the_day_is_cached(live, tmp_path):
    live.default = apod_rss()
    assert feeds.fetch("apod") == apod_rss()
    assert (tmp_path / "cache" / "apod.txt").read_text() == apod_rss()
    assert feeds.fetch("apod") and len(live.calls) == 1


def test_a_stray_non_utf8_byte_does_not_lose_the_feed(live):
    """One badly encoded character (a Latin-1 e-acute) shouldn't throw away the whole picture of the day."""
    live.default = apod_rss(desc="Café view.").encode("latin-1")
    text = feeds.fetch("apod")
    assert text and "Apollo 17 VIP Site Anaglyph" in text
    assert feeds.apod()["title"] == "Apollo 17 VIP Site Anaglyph"


# ---------- weather ----------

def nws_period(start, end, temp, **extra):
    """An hour as api.weather.gov/gridpoints/.../forecast/hourly sends it."""
    return {"number": 1, "name": "", "startTime": start, "endTime": end, "isDaytime": False, "temperature": temp,
            "temperatureUnit": "F", "temperatureTrend": "", "windSpeed": "10 mph", "windDirection": "S",
            "icon": "https://api.weather.gov/icons/land/night/bkn?size=small", "detailedForecast": ""} | extra


def test_hourly_forecast_keeps_end_time_and_the_stated_chance_of_rain(live):
    periods = [
        nws_period("2026-11-28T18:00:00-06:00", "2026-11-28T19:00:00-06:00", 41, shortForecast="Mostly Cloudy",
                   probabilityOfPrecipitation={"unitCode": "wmoUnit:percent", "value": 30}),
        nws_period("2026-11-28T19:00:00-06:00", "2026-11-28T20:00:00-06:00", 40, shortForecast=None,
                   probabilityOfPrecipitation="20%"),     # odd types: this hour still counts, nothing guessed
        nws_period("2026-11-28T20:00:00-06:00", "2026-11-28T21:00:00-06:00", 39),     # no sky words given
    ]
    live.responses = {POINT_URL: POINT, HOURLY_URL: json.dumps({"properties": {"periods": periods}})}
    out = feeds.hourly_forecast(39.0997, -94.5786)
    assert out[0] == {"start": "2026-11-28T18:00:00-06:00", "end": "2026-11-28T19:00:00-06:00", "temp_f": 41,
                      "wind": "10 mph", "rain_chance": 30, "rain_known": True, "sky": "Mostly Cloudy"}
    assert (out[1]["end"], out[1]["sky"], out[1]["rain_chance"], out[1]["rain_known"]) == ("2026-11-28T20:00:00-06:00", "", 0, False)
    assert (out[2]["sky"], out[2]["rain_chance"]) == ("", 0)


def test_weather_service_error_never_replaces_a_good_forecast(live, tmp_path):
    good = {"properties": {"periods": [nws_period("2026-11-28T18:00:00-06:00", "2026-11-28T19:00:00-06:00", 41,
                                                  shortForecast="Clear")]}}
    live.responses = {POINT_URL: POINT, HOURLY_URL: json.dumps(good)}
    first = feeds.hourly_forecast(39.0997, -94.5786)
    assert first and first[0]["temp_f"] == 41
    for f in (tmp_path / "cache").iterdir():            # an hour later: everything is due for a refresh
        os.utime(f, (0, 0))
    live.responses[HOURLY_URL] = json.dumps({        # api.weather.gov's problem+json answer, served as JSON
        "correlationId": "1a2b3c", "title": "Unexpected Problem", "type": "https://api.weather.gov/problems/UnexpectedProblem",
        "status": 500, "detail": "An unexpected problem has occurred."})
    assert feeds.hourly_forecast(39.0997, -94.5786) == first


def test_demo_hourly_forecast_comes_from_the_recorded_hourly_feed(monkeypatch):
    monkeypatch.setenv("SKYWAVE_DEMO", "1")
    hours = [{"start": "2026-11-28T18:00:00-06:00", "temp_f": 41, "wind": "10 mph", "rain_chance": 0, "sky": "Clear"}]
    feed_text(monkeypatch, "nws_hourly", json.dumps(hours))
    assert feeds.hourly_forecast(39.0997, -94.5786) == hours


# ---------- launches ----------

def test_launch_place_and_country_fall_back_to_what_the_pad_says(monkeypatch):
    """Launch Library 2 sometimes leaves the location's name or the pad's country out."""
    data = {"count": 1, "results": [{
        "name": "Falcon 9 Block 5 | Starlink Group 6-1", "net": "2026-12-01T12:00:00Z", "status": {"abbrev": "TBD"},
        "pad": {"name": "Space Launch Complex 40", "location": {"country_code": "USA"}}}]}
    feed_text(monkeypatch, "launches", json.dumps(data))
    assert feeds.launches() == [{"name": "Falcon 9 Block 5 | Starlink Group 6-1", "net": "2026-12-01T12:00:00Z",
                                 "status": "TBD", "where": "Space Launch Complex 40", "country": "USA"}]


# ---------- NASA picture ----------

def test_apod_gives_the_screen_every_field_from_nasas_feed(monkeypatch):
    feed_text(monkeypatch, "apod", apod_rss())
    a = feeds.apod()
    assert a == {
        "title": "Apollo 17 VIP Site Anaglyph", "date": "Sat, 28 Nov 2026 05:05:00 +0000",
        "explanation": "Get out your red/blue glasses for this stereo scene of the Moon.",   # the full text, not the teaser
        "media_type": "image", "url": NASA_JPG, "hdurl": NASA_JPG, "alt": "Lunar rover on the Moon.",
        "credit": "Gene Cernan, Apollo 17, NASA",
        "page": "https://science.nasa.gov/image-article/apod-2026-november-28-apollo-17-vip-site-anaglyph/"}


def test_apod_title_that_is_only_markup_gets_the_tile_name(monkeypatch):
    feed_text(monkeypatch, "apod", apod_rss(title="<![CDATA[<b></b>]]>"))
    assert feeds.apod()["title"] == "Picture of the day"


def test_markup_escaped_twice_still_comes_out_as_plain_words(monkeypatch):
    feed_text(monkeypatch, "apod", apod_rss().replace(
        "<apod:explanation>", "<apod:skip>").replace("</apod:explanation>", "</apod:skip>").replace(
        "<description>Get out your red/blue glasses.</description>",
        "<description><![CDATA[A &amp;lt;b&amp;gt;big&amp;lt;/b&amp;gt; galaxy.]]></description>"))
    assert feeds.apod()["explanation"] == "A big galaxy."


@pytest.mark.parametrize("hdurl", [
    'https://apod.nasa.gov/apod/image/a.jpg" onerror="alert(2)',      # NASA host, but would break out of src="..."
    "https://apod.nasa.gov/apod/image/a b.jpg",
    "https://tracker.example/a.jpg",                                  # not NASA
])
def test_unsafe_picture_link_is_dropped_whole(monkeypatch, hdurl):
    feed_text(monkeypatch, "apod", apod_rss(hdurl=hdurl))
    a = feeds.apod()
    assert a["url"] == "" and a["hdurl"] == "" and a["media_type"] == "other"


# ---------- space station orbit ----------

L1 = "1 25544U 98067A   26332.50000000  .00016717  00000+0  30000-3 0  9990"
L2 = "2 25544  51.6400 200.0000 0005000  90.0000 270.0000 15.50000000400000"


def test_tle_is_the_name_and_two_element_lines_only(monkeypatch):
    feed_text(monkeypatch, "iss_tle", f"CelesTrak GP data\nISS (ZARYA)\n{L1}\n{L2}\n")
    assert feeds.iss_tle() == ["ISS (ZARYA)", L1, L2]


# ---------- sun activity: SWPC Kp formats ----------

def kp_feed(monkeypatch, rows):
    feed_text(monkeypatch, "kp_forecast", json.dumps(rows))


def test_kp_old_format_first_data_row_counts(monkeypatch):
    kp_feed(monkeypatch, [["time_tag", "kp", "observed", "noaa_scale"],
                          ["2026-11-28 00:00:00", "5.00", "predicted", "G1"], ["2026-11-28 03:00:00", "2.67", "predicted", None]])
    assert feeds.kp_tonight() == 5.0


def test_kp_with_capital_K_key(monkeypatch):
    """SWPC's planetary K-index product spells it "Kp"."""
    kp_feed(monkeypatch, [{"time_tag": "2026-11-28T00:00:00", "Kp": 2.33, "a_running": 9, "station_count": 8},
                          {"time_tag": "2026-11-28T03:00:00", "Kp": 3.0, "a_running": 15, "station_count": 8}])
    assert feeds.kp_tonight() == 3.0


def test_one_odd_kp_row_does_not_hide_the_rest(monkeypatch):
    kp_feed(monkeypatch, [None, {"time_tag": "t0", "kp": "n/a", "observed": "predicted"},
                          {"time_tag": "t1", "kp": 4.0, "observed": "predicted"}])
    assert feeds.kp_tonight() == 4.0


@pytest.mark.parametrize("kp,expected", [(9, 9.0), (9.0, 9.0), (10, None), (12, None), (-1, None)])
def test_kp_scale_runs_0_to_9(monkeypatch, kp, expected):
    """Kp 9 is real (the May 2024 storm); anything outside 0-9 is a broken answer."""
    kp_feed(monkeypatch, [{"time_tag": "2026-11-28T00:00:00", "kp": kp, "observed": "predicted"}])
    assert feeds.kp_tonight() == expected


def test_kp_estimated_block_is_part_of_whats_ahead(monkeypatch):
    """SWPC marks the current block "estimated" until it's observed: it's still ahead of the last observation."""
    kp_feed(monkeypatch, [{"kp": 3.0, "observed": "observed"}, {"kp": 5.0, "observed": "estimated"}]
            + [{"kp": 2.0, "observed": "predicted"}] * 7)
    assert feeds.kp_tonight() == 5.0


def test_kp_ahead_means_the_next_24_hours(monkeypatch):
    """Eight 3-hour blocks make a day; a storm two days out isn't today's answer."""
    kp_feed(monkeypatch, [{"kp": 1.0, "observed": "estimated"}] + [{"kp": 1.0, "observed": "predicted"}] * 7
            + [{"kp": 7.0, "observed": "predicted"}])
    assert feeds.kp_tonight() == 1.0


def test_kp_all_observed_gives_the_latest_reading(monkeypatch):
    kp_feed(monkeypatch, [{"kp": k, "observed": "observed"} for k in (1.0, 2.0, 3.0)])
    assert feeds.kp_tonight() == 3.0


# ---------- sun activity: which blocks are "tonight" ----------

# SWPC 3-hour blocks start at 00, 03, ... 21 UTC. Candidates from 27 Nov 12:00 UTC to 30 Nov 15:00 UTC.
BLOCKS = [datetime(2026, 11, 27, 12, tzinfo=timezone.utc) + timedelta(hours=3 * i) for i in range(26)]


def tonight_blocks(monkeypatch, now, tz=CHICAGO, fmt=lambda b: b.strftime("%Y-%m-%dT%H:%M:%S")):
    """The blocks kp_tonight counts, found by offering it one block at a time."""
    out = []
    for b in BLOCKS:
        kp_feed(monkeypatch, [{"time_tag": fmt(b), "kp": 5.0, "observed": "predicted"}])
        if feeds.kp_tonight(now, tz) is not None:
            out.append(b)
    return out


def utc_blocks(day, *hours):
    return [datetime(2026, 11, day, h, tzinfo=timezone.utc) for h in hours]


# Kansas City is UTC-6 in November: 6 PM to 6 AM local is 00:00 to 12:00 UTC, i.e. the 00, 03, 06 and 09 UTC blocks.
EVENING_OF_28 = utc_blocks(29, 0, 3, 6, 9)
EVENING_OF_29 = utc_blocks(30, 0, 3, 6, 9)


@pytest.mark.parametrize("local,expected", [
    (datetime(2026, 11, 28, 23, 30, 45, 500000), EVENING_OF_28),     # late evening
    (datetime(2026, 11, 28, 18, 0, 0), EVENING_OF_28),               # dusk
    (datetime(2026, 11, 29, 2, 30), EVENING_OF_28),                  # after midnight: still last night
    (datetime(2026, 11, 29, 6, 30), EVENING_OF_29),                  # morning: tonight is this evening
    (datetime(2026, 11, 29, 13, 15), EVENING_OF_29),                 # afternoon
])
def test_tonight_is_dusk_to_dawn_local(monkeypatch, local, expected):
    now = local.replace(tzinfo=ZoneInfo(CHICAGO))
    assert tonight_blocks(monkeypatch, now) == expected


def test_tonight_uses_the_home_time_zone_not_the_clocks(monkeypatch):
    monkeypatch.setenv("TZ", "UTC")                    # the Pi's system clock set to UTC
    time.tzset()
    try:
        now = datetime(2026, 11, 29, 5, 30, tzinfo=timezone.utc)      # 11:30 PM on the 28th in Kansas City
        assert tonight_blocks(monkeypatch, now) == EVENING_OF_28
    finally:
        monkeypatch.undo()
        time.tzset()


def test_tonight_without_a_time_zone_uses_the_clocks_own(monkeypatch):
    now = datetime(2026, 11, 28, 23, 30, tzinfo=ZoneInfo(CHICAGO))
    assert tonight_blocks(monkeypatch, now, tz=None) == EVENING_OF_28


@pytest.mark.parametrize("fmt", [
    lambda b: b.strftime("%Y-%m-%d %H:%M:%S"),        # older SWPC files: a space, no zone
    lambda b: b.strftime("%Y-%m-%dT%H:%M:%SZ"),       # "Z" for UTC
    lambda b: b.astimezone(ZoneInfo(CHICAGO)).isoformat(),   # a time that states its own offset
])
def test_kp_time_tag_formats(monkeypatch, fmt):
    now = datetime(2026, 11, 28, 23, 30, tzinfo=ZoneInfo(CHICAGO))
    assert tonight_blocks(monkeypatch, now, fmt=fmt) == EVENING_OF_28


# ---------- aurora ----------

def test_aurora_chance_at_exactly_the_kp_that_reaches_you(monkeypatch):
    """NOAA's rule of thumb: Kp 5 reaches about 55 degrees magnetic latitude, each Kp step about 2 degrees."""
    monkeypatch.setattr(feeds, "geomagnetic_latitude", lambda lat, lon: 55.0)
    assert feeds.aurora_chance(5, 46.0, -72.7) == "likely"
    assert feeds.aurora_chance(4, 46.0, -72.7) == "possible"
    assert feeds.aurora_chance(3.9, 46.0, -72.7) == "low"
