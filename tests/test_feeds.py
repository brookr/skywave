"""Feeds: caching, offline fallback, and parsing real-world variations of each feed."""
import json
import os
import time

import pytest

from skywave_center import feeds


@pytest.fixture
def live(monkeypatch, tmp_path):
    """Live mode with an isolated cache folder and no real internet."""
    monkeypatch.delenv("SKYWAVE_DEMO", raising=False)
    monkeypatch.setattr(feeds, "_failed", {})
    monkeypatch.setattr(feeds, "DATA_DIR", tmp_path)
    calls = []

    def fake_get(url):
        calls.append(url)
        resp = fake_get.responses.get(url, fake_get.default)
        if isinstance(resp, Exception):
            raise resp
        return resp.encode()

    fake_get.responses, fake_get.default, fake_get.calls = {}, OSError("offline"), calls
    monkeypatch.setattr(feeds, "_get", fake_get)
    return fake_get


def feed_text(monkeypatch, name, text):
    monkeypatch.setattr(feeds, "fetch", lambda n, **kw: text if n == name else None)


# ---------- fetch and cache ----------

KP = '[{"time_tag":"2026-11-28T00:00:00","kp":3.0,"observed":"predicted"}]'


def test_fetch_downloads_and_caches(live, tmp_path):
    live.default = KP
    assert feeds.fetch("kp_forecast") == KP
    assert (tmp_path / "cache" / "kp_forecast.txt").read_text() == KP
    assert feeds.fetch("kp_forecast") == KP and len(live.calls) == 1        # second time: fresh cache, no download


def test_fetch_refreshes_stale_cache(live, tmp_path):
    cache = tmp_path / "cache" / "kp_forecast.txt"
    cache.parent.mkdir(parents=True)
    cache.write_text("[]")
    old = time.time() - 4 * 3600
    os.utime(cache, (old, old))
    live.default = KP
    assert feeds.fetch("kp_forecast") == KP and cache.read_text() == KP


def test_fetch_backs_off_after_a_failure(live, tmp_path):
    assert feeds.fetch("kp_forecast") is None
    assert feeds.fetch("kp_forecast") is None
    assert len(live.calls) == 1                      # the second call didn't wait on the dead network again
    feeds._failed.clear()


def test_each_location_has_its_own_weather_cache(live):
    kc = {"properties": {"forecastHourly": "https://api.weather.gov/gridpoints/EAX/44,51/forecast/hourly"}}
    den = {"properties": {"forecastHourly": "https://api.weather.gov/gridpoints/BOU/63,62/forecast/hourly"}}
    live.responses = {"https://api.weather.gov/points/39.10,-94.58": json.dumps(kc),
                      "https://api.weather.gov/points/39.74,-104.99": json.dumps(den)}
    assert feeds.fetch_json("nws_point", lat=39.1, lon=-94.58) == kc
    assert feeds.fetch_json("nws_point", lat=39.74, lon=-104.99) == den         # not Kansas City's cached answer
    assert feeds.fetch_json("nws_point", lat=39.1, lon=-94.58) == kc
    assert len(live.calls) == 2                                                  # both were cached, separately


def test_fetch_falls_back_to_stale_cache_when_offline(live, tmp_path):
    cache = tmp_path / "cache" / "kp_forecast.txt"
    cache.parent.mkdir(parents=True)
    cache.write_text(KP)
    os.utime(cache, (0, 0))
    assert feeds.fetch("kp_forecast") == KP


def test_fetch_offline_with_no_cache_is_none(live):
    assert feeds.fetch("apod") is None
    assert feeds.fetch_json("kp_forecast") is None


def test_fetch_formats_url_and_uses_explicit_url(live):
    live.default = "{}"
    feeds.fetch("nws_point", lat=39.09971, lon=-94.57861)
    assert live.calls[-1] == "https://api.weather.gov/points/39.10,-94.58"      # rounded: about a kilometer
    feeds._failed.clear()
    feeds.fetch("nws_hourly", url="https://example.test/hourly", max_age=60)
    assert live.calls[-1] == "https://example.test/hourly"


def test_fetch_json_survives_a_garbage_response(live):
    live.default = "<html>Service Unavailable</html>"
    assert feeds.fetch_json("kp_forecast") is None


def test_fetch_does_not_cache_an_error_page_over_good_data(live, tmp_path):
    cache = tmp_path / "cache" / "kp_forecast.txt"
    cache.parent.mkdir(parents=True)
    cache.write_text('[{"time_tag":"x","kp":3.0,"observed":"predicted"}]')
    os.utime(cache, (0, 0))
    live.default = "<html>502 Bad Gateway</html>"
    feeds.fetch_json("kp_forecast")
    assert json.loads(cache.read_text())[0]["kp"] == 3.0


def test_demo_mode_never_touches_the_network(monkeypatch):
    monkeypatch.setenv("SKYWAVE_DEMO", "1")
    monkeypatch.setattr(feeds, "_get", lambda url: pytest.fail("network used in demo mode"))
    assert feeds.fetch("apod")
    assert feeds.fetch("not-a-feed") is None


# ---------- space station orbit ----------

L1 = "1 25544U 98067A   26332.50000000  .00016717  00000+0  30000-3 0  9990"
L2 = "2 25544  51.6400 200.0000 0005000  90.0000 270.0000 15.50000000400000"


@pytest.mark.parametrize("text,expected", [
    (f"ISS (ZARYA)\n{L1}\n{L2}\n", ["ISS (ZARYA)", L1, L2]),
    (f"{L1}\n{L2}", [L1, L2]),
    (f"\n\nISS (ZARYA)\r\n{L1}\r\n{L2}\r\n\n", ["ISS (ZARYA)", L1, L2]),
    ("", None), (None, None), ("No GP data found", None),
])
def test_iss_tle_shapes(monkeypatch, text, expected):
    feed_text(monkeypatch, "iss_tle", text)
    assert feeds.iss_tle() == expected


# ---------- launches ----------

def test_launches_tolerate_missing_fields(monkeypatch):
    data = {"results": [
        {"name": "A", "net": "2026-12-01T12:00:00Z", "status": {"abbrev": "Go"},
         "pad": {"name": "LC-39A", "location": {"name": "Kennedy, FL, USA", "country_code": "USA"}, "country": {"alpha_2_code": "US"}}},
        {"name": "B", "net": None, "status": None, "pad": None},
        {"name": "C"},
    ]}
    feed_text(monkeypatch, "launches", json.dumps(data))
    out = feeds.launches()
    assert out[0] == {"name": "A", "net": "2026-12-01T12:00:00Z", "status": "Go", "where": "Kennedy, FL, USA", "country": "US"}
    assert out[1]["where"] is None and out[2]["net"] is None


@pytest.mark.parametrize("text", [None, "{}", '{"results": []}', '{"detail": "Request was throttled."}'])
def test_launches_empty_or_throttled(monkeypatch, text):
    feed_text(monkeypatch, "launches", text)
    assert feeds.launches() == []


# ---------- NASA picture ----------

RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:apod="https://science.nasa.gov/apod/"><channel><title>APOD</title>
<item><title>{title}</title><link>https://science.nasa.gov/apod/x</link><pubDate>Sat, 28 Nov 2026 05:00:00 +0000</pubDate>
<description>{desc}</description>{extra}</item></channel></rss>"""


def apod_from(monkeypatch, title="M31", desc="<![CDATA[Explanation: A <b>big</b> galaxy.]]>", extra=""):
    feed_text(monkeypatch, "apod", RSS.format(title=title, desc=desc, extra=extra))
    return feeds.apod()


def test_apod_image(monkeypatch):
    a = apod_from(monkeypatch, extra="<apod:hdurl>https://apod.nasa.gov/image/m31.JPG</apod:hdurl><apod:credit>Jane &amp; Co</apod:credit>")
    assert a["media_type"] == "image" and a["url"].endswith("m31.JPG")
    assert a["explanation"] == "A big galaxy." and a["credit"] == "Jane & Co"


def test_apod_video_day_is_not_an_image(monkeypatch):
    a = apod_from(monkeypatch, extra="<apod:hdurl>https://www.youtube.com/embed/abc</apod:hdurl>")
    assert a["media_type"] == "other"


def test_apod_url_that_merely_contains_jpg_is_not_an_image(monkeypatch):
    a = apod_from(monkeypatch, extra="<apod:hdurl>https://example.com/jpg-gallery/video.mp4</apod:hdurl>")
    assert a["media_type"] == "other"


def test_apod_escaped_html_in_description(monkeypatch):
    a = apod_from(monkeypatch, desc="&lt;p&gt;Explanation: Stars &amp;amp; dust.&lt;/p&gt;")
    assert a["explanation"] == "Stars & dust."


def test_apod_missing_credit_is_left_empty_not_guessed(monkeypatch):
    """APOD shows many photographers' work: with no credit given, don't claim it's NASA's."""
    assert apod_from(monkeypatch)["credit"] == ""


def test_apod_pictures_only_from_nasa(monkeypatch):
    for url, ok in [("https://apod.nasa.gov/apod/image/a.jpg", True), ("https://science.nasa.gov/a.png", True),
                    ("https://tracker.example/a.jpg", False), ("https://nasa.gov.evil.test/a.jpg", False)]:
        a = apod_from(monkeypatch, extra=f"<apod:hdurl>{url}</apod:hdurl>")
        assert (a["url"] == url) == ok, url


def test_apod_with_empty_item_is_not_cached_over_good_data():
    assert not feeds.VALID["apod"](RSS.format(title="", desc="", extra=""))


@pytest.mark.parametrize("text", [None, "", "not xml", "<rss/>", "<rss><channel/></rss>", "<html><body>Maintenance</body></html>"])
def test_apod_broken_feed_is_none(monkeypatch, text):
    feed_text(monkeypatch, "apod", text)
    assert feeds.apod() is None


# ---------- sun activity ----------

def test_kp_new_format_takes_max_of_next_day(monkeypatch):
    rows = [{"time_tag": f"t{i}", "kp": k, "observed": o} for i, (k, o) in enumerate(
        [(6.0, "observed"), (2.33, "estimated"), (3.67, "predicted"), (4.0, "predicted")] + [(1.0, "predicted")] * 8)]
    feed_text(monkeypatch, "kp_forecast", json.dumps(rows))
    assert feeds.kp_tonight() == 4.0


def test_kp_old_format_with_header_row(monkeypatch):
    rows = [["time_tag", "kp", "observed", "noaa_scale"], ["t0", "5.00", "observed", None], ["t1", "2.67", "predicted", None]]
    feed_text(monkeypatch, "kp_forecast", json.dumps(rows))
    assert feeds.kp_tonight() == 2.67


def test_kp_all_observed_falls_back_to_latest(monkeypatch):
    feed_text(monkeypatch, "kp_forecast", json.dumps([{"kp": 1.0, "observed": "observed"}, {"kp": 2.0, "observed": "observed"}]))
    assert feeds.kp_tonight() == 2.0


@pytest.mark.parametrize("text", [None, "[]", '[["time_tag","kp","observed"]]', '[{"kp": null, "observed": "predicted"}]'])
def test_kp_empty_or_odd_is_none(monkeypatch, text):
    feed_text(monkeypatch, "kp_forecast", text)
    assert feeds.kp_tonight() is None


@pytest.mark.parametrize("place,lat,lon,mag", [
    ("Kansas City", 39.1, -94.6, 48.5), ("Minneapolis", 44.98, -93.27, 53.5), ("Fairbanks", 64.8, -147.7, 65.0),
    ("Honolulu", 21.3, -157.9, 21.5), ("Hobart", -42.9, 147.3, -50.0),
])
def test_geomagnetic_latitude(place, lat, lon, mag):
    """Centered-dipole latitude (IGRF-14, 2025 pole), within 2 degrees of these reference values."""
    assert abs(feeds.geomagnetic_latitude(lat, lon) - mag) <= 2, place


@pytest.mark.parametrize("kp,lat,lon,chance", [
    (None, 45, -95, None),
    (9, 39.1, -94.6, "likely"), (8, 39.1, -94.6, "possible"), (7, 39.1, -94.6, "low"),       # Kansas City: May 2024 Kp 9 was seen
    (6, 44.98, -93.27, "likely"), (5, 44.98, -93.27, "possible"), (4, 44.98, -93.27, "low"),   # Minneapolis
    (1, 64.8, -147.7, "likely"),                                                              # Fairbanks: under the oval
    (9, 21.3, -157.9, "low"),                                                                 # Honolulu
    (9, -42.9, 147.3, "likely"),                                                              # Hobart: southern lights
])
def test_aurora_chance(kp, lat, lon, chance):
    assert feeds.aurora_chance(kp, lat, lon) == chance


def test_same_latitude_different_longitude_differs():
    """Maine sits closer to the magnetic pole than Oregon at the same latitude."""
    assert feeds.geomagnetic_latitude(45, -69) > feeds.geomagnetic_latitude(45, -123) + 3


def test_kp_not_a_number_is_ignored(monkeypatch):
    feed_text(monkeypatch, "kp_forecast", '[{"time_tag":"2026-11-29T00:00:00","kp":"NaN","observed":"predicted"}]')
    assert feeds.kp_tonight() is None


def test_old_kp_forecast_is_not_tonights(monkeypatch):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    feed_text(monkeypatch, "kp_forecast", '[{"time_tag":"2026-10-01T00:00:00","kp":9,"observed":"predicted"}]')
    assert feeds.kp_tonight(datetime(2026, 11, 28, 18, 30, tzinfo=ZoneInfo("America/Chicago")), "America/Chicago") is None


# ---------- weather ----------

def test_hourly_forecast_live_shape(live):
    point = {"properties": {"forecastHourly": "https://api.weather.gov/gridpoints/EAX/1,2/forecast/hourly"}}
    periods = {"properties": {"periods": [
        {"startTime": "2026-11-28T18:00:00-06:00", "temperature": 47, "windSpeed": "10 mph",
         "probabilityOfPrecipitation": {"unitCode": "wmoUnit:percent", "value": None}, "shortForecast": "Cloudy"},
        {"startTime": "2026-11-28T19:00:00-06:00", "temperature": 45, "shortForecast": "Rain"},
    ]}}
    live.responses = {"https://api.weather.gov/points/39.10,-94.58": json.dumps(point),
                      point["properties"]["forecastHourly"]: json.dumps(periods)}
    out = feeds.hourly_forecast(39.0997, -94.5786)
    assert out == [
        {"start": "2026-11-28T18:00:00-06:00", "end": None, "temp_f": 47, "wind": "10 mph", "rain_chance": 0, "rain_known": False, "sky": "Cloudy"},
        {"start": "2026-11-28T19:00:00-06:00", "end": None, "temp_f": 45, "wind": "", "rain_chance": 60, "rain_known": False, "sky": "Rain"},   # says rain, no %
    ]


def test_hourly_forecast_offline_is_none(live):
    assert feeds.hourly_forecast(39.0997, -94.5786) is None


def test_hourly_forecast_outside_the_us_is_none(live):
    live.default = json.dumps({"title": "Data Unavailable For Requested Point", "status": 404})
    assert feeds.hourly_forecast(51.5, -0.12) is None


def test_demo_hourly_forecast_has_the_screen_shape():
    out = feeds.hourly_forecast(39.0997, -94.5786)
    assert out and {"start", "temp_f", "wind", "rain_chance", "sky"} <= set(out[0])


def test_apod_title_with_markup_is_plain_text(monkeypatch):
    a = apod_from(monkeypatch, title="&lt;img src=x onerror=alert(1)&gt;Moon",
                  extra='<apod:hdurl>https://x.test/a.jpg" onerror="alert(2)</apod:hdurl>')
    assert "<" not in a["title"] and a["url"] == "" and a["media_type"] == "other"


def test_apod_html_entities_outside_cdata(monkeypatch):
    a = apod_from(monkeypatch, title="Mars&nbsp;&amp;&nbsp;Venus", desc="It&rsquo;s here.")
    assert a["title"] == "Mars & Venus" and a["explanation"] == "It\u2019s here."


def test_apod_only_https_links(monkeypatch):
    a = apod_from(monkeypatch, extra="<apod:hdurl>http://apod.nasa.gov/a.jpg</apod:hdurl>")
    assert a["url"] == "" and a["media_type"] == "other"


def test_kp_zero_is_a_real_reading(monkeypatch):
    feed_text(monkeypatch, "kp_forecast", json.dumps([{"time_tag": "2026-11-29T00:00:00", "kp": 0, "observed": "predicted"}]))
    assert feeds.kp_tonight() == 0.0


def test_kp_tonight_uses_tonight_not_this_morning(monkeypatch):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    rows = [{"time_tag": t, "kp": k, "observed": "predicted"} for t, k in [
        ("2026-11-28T12:00:00", 5.0),      # 6 AM CST: this morning, not tonight
        ("2026-11-29T00:00:00", 2.33),     # 6 PM CST
        ("2026-11-29T03:00:00", 2.67),     # 9 PM CST
        ("2026-11-29T18:00:00", 6.0),      # noon tomorrow
    ]]
    feed_text(monkeypatch, "kp_forecast", json.dumps(rows))
    now = datetime(2026, 11, 28, 18, 30, tzinfo=ZoneInfo("America/Chicago"))
    assert feeds.kp_tonight(now, "America/Chicago") == 2.67


def test_launches_with_odd_results(monkeypatch):
    feed_text(monkeypatch, "launches", '{"results": null}')
    assert feeds.launches() == []
    feed_text(monkeypatch, "launches", '{"results": ["x", 3, {"name": "ok"}]}')
    assert [l["name"] for l in feeds.launches()] == ["ok"]


def test_hourly_forecast_missing_fields_is_none(live):
    live.default = json.dumps({"properties": {}})
    assert feeds.hourly_forecast(39.1, -94.6) is None




def test_forecast_url_must_be_the_weather_service(live):
    point = {"properties": {"forecastHourly": "https://evil.test/hourly"}}
    live.responses = {"https://api.weather.gov/points/39.10,-94.58": json.dumps(point)}
    assert feeds.hourly_forecast(39.0997, -94.5786) is None
    assert live.calls == ["https://api.weather.gov/points/39.10,-94.58"]          # never followed


def test_one_malformed_hour_is_dropped_not_the_forecast(live):
    point = {"properties": {"forecastHourly": "https://api.weather.gov/gridpoints/EAX/44,51/forecast/hourly"}}
    periods = {"properties": {"periods": [
        {"startTime": "2026-11-28T18:00:00-06:00", "endTime": "unavailable", "temperature": 47},
        {"startTime": "2026-11-28T19:00:00-06:00", "temperature": "warm"},
        "junk",
        {"startTime": "2026-11-28T20:00:00-06:00", "temperature": 44, "shortForecast": "Clear"},
    ]}}
    live.responses = {"https://api.weather.gov/points/39.10,-94.58": json.dumps(point),
                      point["properties"]["forecastHourly"]: json.dumps(periods)}
    assert [h["temp_f"] for h in feeds.hourly_forecast(39.0997, -94.5786)] == [44]


def test_launch_with_odd_types(monkeypatch):
    feed_text(monkeypatch, "launches", json.dumps({"results": [{"name": 5, "pad": "TBD", "status": "Go", "net": 7}]}))
    assert feeds.launches() == [{"name": None, "net": None, "status": None, "where": None, "country": None}]


def test_short_tle_lines_are_not_an_orbit():
    assert not feeds.VALID["iss_tle"]("1 25544U\n2 25544")


def test_unreadable_or_unwritable_cache_never_raises(live, tmp_path, monkeypatch):
    cache = tmp_path / "cache" / "kp_forecast.txt"
    cache.parent.mkdir(parents=True)
    cache.write_bytes(b"\xff\xfe\x00broken")
    live.default = KP
    assert feeds.fetch("kp_forecast") == KP                   # a damaged cache is a miss, not a crash
    monkeypatch.setattr(feeds, "_write", lambda p, t: (_ for _ in ()).throw(PermissionError("read-only")))
    os.utime(cache, (0, 0))
    assert feeds.fetch("kp_forecast") == KP                   # can't save it, still shows it


def test_uppercase_and_unknown_entities_keep_the_feed(monkeypatch):
    a = apod_from(monkeypatch, title="Sun &AMP; Moon &bogus; &LT;3")
    assert a["title"] == "Sun & Moon <3"


def test_html_quote_entity_inside_an_attribute_keeps_the_feed(monkeypatch):
    a = apod_from(monkeypatch, extra='<guid isPermaLink="x&QUOT;y">id</guid>')
    assert a is not None and a["title"] == "M31"


def test_two_writers_never_leave_a_mixed_cache(tmp_path):
    import threading
    path = tmp_path / "cache" / "nws_hourly.txt"
    a, b = "A" * 250_000, "B" * 250_000
    errs = []

    def write(text):
        try:
            for _ in range(60):
                feeds._write(path, text)
        except Exception as e:
            errs.append(e)
    ts = [threading.Thread(target=write, args=(t,)) for t in (a, b, a, b)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert errs == [] and path.read_text() in (a, b)
    assert oct(path.stat().st_mode & 0o777) == "0o600"


def test_a_corrupt_fresh_cache_is_not_trusted(live, tmp_path):
    cache = tmp_path / "cache" / "kp_forecast.txt"
    cache.parent.mkdir(parents=True)
    cache.write_text("[{garbage")                     # fresh, but not a good answer
    live.default = KP
    assert feeds.fetch("kp_forecast") == KP
