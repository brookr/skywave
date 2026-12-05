"""Tests written to close gaps that mutation testing found in sky.py, gear.py and alarm.py.

Each test asserts what the code should do from an outside answer (published moon phases, the NWS wind chill
chart, IMO meteor rates) or a rule written in the module docstrings, checked independently with Skyfield where
the sky is involved, never numbers copied from this code's own output.
"""
import os
import time
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from hypothesis import given, settings, strategies as st

from skywave_center import alarm, gear, sky
from skywave_center.config import Alarm

UTC = timezone.utc
CHI = ZoneInfo("America/Chicago")
KC = sky.Place(39.0997, -94.5786, "America/Chicago")


@pytest.fixture
def device_zone(monkeypatch):
    """Set the Pi's own clock zone. The family's setting, not the device's, must decide local dates."""
    def set_zone(name):
        monkeypatch.setenv("TZ", name)
        time.tzset()
    yield set_zone
    monkeypatch.undo()
    time.tzset()


def _sun_alt(when, place):
    from skyfield.api import wgs84
    ts, eph = sky._sky()
    here = eph["earth"] + wgs84.latlon(place.lat, place.lon)
    return here.at(ts.from_datetime(when)).observe(eph["sun"]).apparent().altaz()[0].degrees


# ---------- gear ----------

def hour(start, temp, rain=0, sky_="Cloudy", wind="0 mph", **extra):
    return {"start": start, "temp_f": temp, "wind": wind, "rain_chance": rain, "sky": sky_, **extra}


BUS = datetime(2026, 11, 30, 7, 30, tzinfo=CHI)


def test_forecast_hour_without_an_end_covers_only_its_own_hour():
    """NWS hourly periods are one hour long: a 7 AM hour says nothing about 8 AM."""
    h = [hour("2026-11-30T07:00:00-06:00", 30)]
    assert gear._at(h, datetime(2026, 11, 30, 7, 59, tzinfo=CHI)) is h[0]
    assert gear._at(h, datetime(2026, 11, 30, 8, 0, tzinfo=CHI)) is None
    assert gear._at(h, datetime(2026, 11, 30, 8, 30, tzinfo=CHI)) is None


def test_one_malformed_hour_never_hides_the_others():
    good = hour("2026-11-30T07:00:00-06:00", 30)
    assert gear._at([{"start": "not a time"}, {"temp_f": 10}, good], BUS) is good


@pytest.mark.parametrize("runs,temp,first", [
    ("cold", 40, "warm jacket"),      # feels 35 to a kid who runs cold: just a jacket
    ("warm", 29, "winter coat"),      # feels 34 to a kid who runs warm: still the coat
])
def test_runs_cold_or_warm_shifts_exactly_five_degrees(runs, temp, first):
    assert gear.gear_up([hour("2026-11-30T07:00:00-06:00", temp)], [BUS], runs=runs)["items"][0] == first


def test_no_forecast_has_nothing_to_say_in_the_detail():
    """The screen shows headline + '. ' + detail: with no forecast the detail must be empty, not missing."""
    assert gear.gear_up([], [BUS]) == {"items": [], "headline": "No forecast yet", "detail": ""}


def test_gear_up_uses_the_wind_chill():
    """NWS wind chill chart: 30°F with a 15 mph wind feels like 19°F, cold enough for snow pants."""
    g = gear.gear_up([hour("2026-11-30T07:00:00-06:00", 30, wind="15 mph")], [BUS])
    assert g["items"] == ["winter coat", "hat", "gloves", "snow pants"]
    assert g["detail"].startswith("Feels like 19°F")


def test_coldest_time_wins_even_when_it_comes_later_in_the_day():
    hours = [hour("2026-11-30T07:00:00-06:00", 55), hour("2026-11-30T15:00:00-06:00", 30)]
    g = gear.gear_up(hours, [BUS, datetime(2026, 11, 30, 15, 30, tzinfo=CHI)])
    assert g["items"][0] == "winter coat" and g["detail"].startswith("Feels like 30°F at 3:30 PM.")


def test_rain_detail_and_icon():
    seven = datetime(2026, 11, 30, 7, 0, tzinfo=CHI)
    g = gear.gear_up([hour("2026-11-30T07:00:00-06:00", 55, rain=60, sky_="Showers")], [seven])
    assert g["icon"] == "rain"
    assert g["detail"] == "Feels like 55°F at 7 AM. Rain likely around 7 AM."


@pytest.mark.parametrize("temp,icon", [(20, "coat"), (34, "coat"), (35, "jacket"), (61, "jacket"), (62, "tshirt")])
def test_icon_matches_the_main_layer(temp, icon):
    """35°F is warm-jacket weather and 62°F t-shirt weather (the clothing thresholds), so the icon agrees."""
    assert gear.gear_up([hour("2026-11-30T07:00:00-06:00", temp)], [BUS])["icon"] == icon


# ---------- alarm: the family's time zone, whatever the device clock says ----------

def test_alarm_occurrence_is_in_utc(device_zone):
    device_zone("Asia/Tokyo")
    t = alarm.occurrence(Alarm(time="06:45", days=["mon"]), date(2026, 11, 30), "America/Chicago")
    assert t.utcoffset() == timedelta(0) and t == datetime(2026, 11, 30, 6, 45, tzinfo=CHI)


def test_next_alarm_uses_the_family_zone_not_the_device_clock(device_zone):
    """10 AM Monday in Kansas City is already Tuesday in Tokyo; Monday's 23:00 alarm is still to come."""
    device_zone("Asia/Tokyo")
    a = Alarm(time="23:00", days=["mon"])
    assert alarm.next_alarm(a, datetime(2026, 11, 30, 10, 0, tzinfo=CHI), "America/Chicago") == \
        datetime(2026, 11, 30, 23, 0, tzinfo=CHI)


def test_alarm_state_uses_the_family_zone_not_the_device_clock(device_zone):
    """A family on Kiritimati (UTC+14) with a Pi left on Pago Pago time (UTC-11): their 00:30 alarm still rings."""
    device_zone("Pacific/Pago_Pago")
    zone = "Pacific/Kiritimati"
    a = Alarm(time="00:30", days=alarm.DAYS)
    now = datetime(2026, 11, 30, 0, 35, tzinfo=ZoneInfo(zone))
    assert alarm.state(a, now, zone)["mode"] == "ring"


# ---------- compass ----------

@settings(max_examples=300, deadline=None)
@given(st.integers(-3600, 3600))
def test_compass_is_the_same_every_full_turn(az):
    assert sky.compass(az) == sky.compass(az % 360) == sky.compass(az + 360)


@pytest.mark.parametrize("az,expected", [(-22.6, "NW"), (-337.6, "N"), (360 + 337.6, "N")])
def test_compass_beyond_one_turn(az, expected):
    assert sky.compass(az) == expected


# ---------- moon ----------

FULL_NOV_2026 = datetime(2026, 11, 24, 14, 53, tzinfo=UTC)       # published full moon


@pytest.mark.parametrize("hours,waxing", [(-3, True), (-1, True), (1, False), (3, False), (12, False)])
def test_moon_wanes_from_the_moment_it_is_full(hours, waxing):
    assert sky.moon_state(FULL_NOV_2026 + timedelta(hours=hours))["waxing"] is waxing


def test_moon_row_shows_each_phase_with_its_own_moon():
    """28 Nov 2026: full moon on the 24th (published), last quarter 1 Dec. Each step is drawn with its own moon."""
    row = sky.moon_row(datetime(2026, 11, 28, 18, 30, tzinfo=CHI), KC)
    by = {r["name"]: r for r in row}
    assert by["Full moon"]["date"] == "2026-11-24" and by["Full moon"]["illumination"] > 0.99
    assert by["Waxing gibbous"]["waxing"] is True
    assert by["Last quarter"]["waxing"] is False and 0.4 < by["Last quarter"]["illumination"] < 0.6
    assert by["Waning crescent"]["illumination"] < 0.4


@pytest.mark.parametrize("day,waxing", [
    ("2026-11-23", True),     # full moon 24 Nov 08:53 CST (published): the night before is still waxing
    ("2026-11-24", False),    # that night the moon is already past full
    ("2026-12-07", False),    # new moon 8 Dec 18:52 CST (published)
    ("2026-12-08", True),     # by that night it is a new, waxing moon
])
def test_calendar_shows_each_days_evening_moon(day, waxing):
    cal = sky.calendar(datetime(2026, 11, 28, 12, tzinfo=CHI), KC)
    assert next(d for d in cal["days"] if d["date"] == day)["waxing"] is waxing


def test_calendar_marks_meteors_only_on_shower_peaks():
    cal = sky.calendar(datetime(2026, 12, 10, 12, tzinfo=CHI), KC)
    meteor_days = [d["date"] for d in cal["days"] if "meteor" in d["events"]]
    assert meteor_days == ["2026-12-14", "2026-12-22"]          # Geminids and Ursids


# ---------- local dates come from the family's zone, not the device clock ----------

def test_calendar_today_ignores_the_device_zone(device_zone):
    device_zone("Asia/Tokyo")
    cal = sky.calendar(datetime(2026, 11, 29, 3, 30, tzinfo=UTC), KC)    # 9:30 PM on the 28th in Kansas City
    assert next(d for d in cal["days"] if d["today"])["date"] == "2026-11-28"


def test_sun_times_ignore_the_device_zone(device_zone):
    device_zone("Asia/Tokyo")
    t = sky.sun_times(datetime(2026, 11, 29, 5, 0, tzinfo=UTC), KC)     # 11 PM on the 28th in Kansas City
    assert t["sunrise"].startswith("2026-11-28") and t["sunset"].startswith("2026-11-28")


def test_meteor_showers_ignore_the_device_zone(device_zone):
    device_zone("Asia/Tokyo")
    # 11 PM on 11 Dec in Kansas City: the Geminids (14th) are 3 days away, outside a 2-day look-ahead
    assert sky.meteor_showers(datetime(2026, 12, 12, 5, tzinfo=UTC), KC, days_ahead=2) == []


# ---------- dark times ----------

SVALBARD = sky.Place(78.22, 15.65, "Arctic/Longyearbyen")


def test_polar_night_is_dark_from_noon():
    """Longyearbyen at midwinter: the sun stays more than 6 degrees down all day, so dark times start at noon."""
    noon = datetime(2026, 12, 21, 12, tzinfo=ZoneInfo(SVALBARD.tz))
    assert _sun_alt(noon, SVALBARD) < -6
    times = sky.dark_times(datetime(2026, 12, 21, 8, tzinfo=ZoneInfo(SVALBARD.tz)), SVALBARD)
    assert times[0] == noon


@pytest.mark.parametrize("start", [(10, 0), (18, 30)])
@pytest.mark.parametrize("step", [1, 20])
def test_dark_times_run_until_midnight(start, step):
    times = sky.dark_times(datetime(2026, 11, 28, *start, tzinfo=CHI), KC, step_minutes=step)
    last = datetime(2026, 11, 28, 23, 59, tzinfo=CHI)
    assert last - timedelta(minutes=step) < times[-1] <= last


def test_one_minute_to_midnight_is_still_dark():
    t = datetime(2026, 11, 28, 23, 59, tzinfo=CHI)
    assert sky.dark_times(t, KC) == [t]


def test_dark_starts_when_the_sun_is_six_degrees_down():
    times = sky.dark_times(datetime(2026, 11, 28, 16, 0, tzinfo=CHI), KC, step_minutes=1)
    assert _sun_alt(times[0], KC) < -6 <= _sun_alt(times[0] - timedelta(minutes=1), KC)


# ---------- planets ----------

@pytest.mark.parametrize("when", [datetime(2026, 11, 28, 17, 0, tzinfo=CHI),
                                  datetime(2026, 12, 2, 17, 0, tzinfo=CHI)])   # Jupiter clears 10° at 23:40
def test_planets_tonight_match_an_independent_check(when):
    """Every planet above 10 degrees at a dark moment is listed, from its first such moment to its last,
    with its highest altitude and the direction it is in then."""
    from skyfield.api import wgs84
    ts, eph = sky._sky()
    here = eph["earth"] + wgs84.latlon(KC.lat, KC.lon)
    samples = sky.dark_times(when, KC)
    t = ts.from_datetimes(samples)
    expected = []
    for label, key in sky.PLANETS:
        alt, az, _ = here.at(t).observe(eph[key]).apparent().altaz()
        up = [i for i, a in enumerate(alt.degrees) if a > 10]
        if up:
            top = max(up, key=lambda i: alt.degrees[i])
            expected.append({"name": label, "from": samples[up[0]].isoformat(timespec="minutes"),
                             "to": samples[up[-1]].isoformat(timespec="minutes"),
                             "direction": sky.compass(az.degrees[top]), "altitude": round(alt.degrees[top])})
    assert sky.planets_tonight(when, KC) == expected


def test_jupiter_rising_late_on_2_december_is_listed():
    out = sky.planets_tonight(datetime(2026, 12, 2, 17, 0, tzinfo=CHI), KC)
    assert "Jupiter" in [p["name"] for p in out]


# ---------- meteor showers ----------

def test_meteor_peak_two_nights_ago_is_gone():
    assert sky.meteor_showers(datetime(2026, 8, 14, 12, tzinfo=CHI), KC, days_ahead=0) == []


def test_perseids_2026_peak_on_the_eclipse_new_moon():
    """12 Aug 2026 is a total solar eclipse, so a new moon: the Perseids (IMO rate 100 an hour) are great."""
    out = sky.meteor_showers(datetime(2026, 8, 1, 12, tzinfo=CHI), KC, days_ahead=20)
    per = next(m for m in out if m["name"] == "Perseids")
    assert per["peak"] == "2026-08-12" and per["per_hour"] == 100
    assert per["moon"] < 0.05 and per["rating"] == "great"


@pytest.mark.parametrize("name,m,d", [(n, m, d) for n, m, d, _ in sky.SHOWERS])
def test_meteor_moon_is_the_moon_on_the_peak_night(name, m, d):
    """The rating is about the night of the peak: the moon then, not the morning before or another day."""
    when = datetime(2026, m, d, 12, tzinfo=CHI)
    shower = next(x for x in sky.meteor_showers(when, KC, days_ahead=0) if x["name"] == name)
    night = sky.moon_state(datetime(2026, m, d, 22, tzinfo=CHI))["illumination"]
    assert abs(shower["moon"] - night) <= 0.02


# ---------- space station: checked against an independent, one-second look at the three rules ----------

@pytest.fixture(scope="module")
def tle():
    from skywave_center import feeds
    return feeds.iss_tle()


def _visible_passes(tle, place, now, until):
    """Every stretch, sampled each second, when the station is sunlit, the sun is 6+ degrees down and the
    station is 10+ degrees up, from now until the last pass that rises by `until`."""
    import numpy as np
    from skyfield.api import EarthSatellite, wgs84
    ts, eph = sky._sky()
    sat = EarthSatellite(tle[-2], tle[-1], "ISS", ts)
    topos = wgs84.latlon(place.lat, place.lon)
    t0 = ts.from_datetime(now - timedelta(minutes=30))
    times, kinds = sat.find_events(topos, t0, ts.from_datetime(until + timedelta(minutes=30)), altitude_degrees=10.0)
    out = []
    for rise, k in zip(times, kinds):
        if k != 0 or rise.utc_datetime() > until:
            continue
        secs = [rise.utc_datetime() + timedelta(seconds=s) for s in range(-5, 15 * 60)]
        t = ts.from_datetimes(secs)
        alt, az, _ = (sat - topos).at(t).altaz()
        sun = (eph["earth"] + topos).at(t).observe(eph["sun"]).apparent().altaz()[0].degrees
        lit = sat.at(t).is_sunlit(eph)
        ok = (alt.degrees >= 10) & (sun < -6) & lit & np.array([s >= now for s in secs])
        idx = np.nonzero(ok)[0]
        if len(idx):
            a = alt.degrees
            # a pass sampled every ~10 seconds sees, at worst, the lowest point within 11 s of the true peak
            floor = max(min(a[j] for j in idx if abs(j - i) <= 11) for i in idx)
            out.append({"first": secs[idx[0]], "last": secs[idx[-1]], "top": float(a[idx].max()), "floor": float(floor),
                        "from": {sky.compass(az.degrees[i]) for i in range(max(0, idx[0] - 2), idx[0] + 12)},
                        "to": {sky.compass(az.degrees[i]) for i in range(idx[-1] - 12, min(len(secs), idx[-1] + 3))}})
    return out


PASS_PLACES = [
    # (place, now): twilight passes (sun just past -6) and one 5.05 days after the orbit's epoch
    (sky.Place(40, -90, "America/Chicago"), datetime(2026, 11, 28, 12, 0, tzinfo=CHI)),
    (sky.Place(60, -150, "America/Anchorage"), datetime(2026, 11, 28, 12, 0, tzinfo=UTC)),   # a pass peaking at 10.4°
    (sky.Place(50, -30, "Atlantic/Azores"), datetime(2026, 11, 28, 12, 0, tzinfo=UTC)),      # one peaking at 40.4°
    (sky.Place(50, 150, "Asia/Magadan"), datetime(2026, 11, 28, 0, 0, tzinfo=UTC)),          # one seen for 10 seconds
]


@pytest.mark.parametrize("place,now", PASS_PLACES)
def test_iss_passes_match_an_independent_check(tle, place, now):
    from skyfield.api import EarthSatellite
    ts, _ = sky._sky()
    trust = EarthSatellite(tle[-2], tle[-1], "ISS", ts).epoch.utc_datetime() + timedelta(days=5)
    got = sky.iss_passes(now, place, tle, days=5)
    want = _visible_passes(tle, place, now, min(now + timedelta(days=5), trust))
    assert len(got) == len(want), (got, [(w["first"], w["top"]) for w in want])
    for g, w in zip(got, want):
        start = datetime.fromisoformat(g["start"])
        first_min = w["first"].replace(second=0, microsecond=0)
        assert first_min <= start <= w["first"] + timedelta(seconds=11), (g, w["first"])
        assert round(w["floor"]) <= g["max_altitude"] <= round(w["top"]), (g, w["floor"], w["top"])
        seconds = (w["last"] - w["first"]).total_seconds()
        assert max(1, round((seconds - 21) / 60)) <= g["minutes"] <= max(1, round(seconds / 60)), (g, seconds)
        assert g["from"] in w["from"] and g["to"] in w["to"], (g, w)
        if w["floor"] >= 40:
            assert g["brightness"] == "very bright", (g, w["floor"])
        elif w["top"] < 40:
            assert g["brightness"] == "bright", (g, w["top"])


def test_iss_pass_just_before_the_cutoff_is_kept(tle):
    """A pass that rises before the end of the look-ahead is listed even though it sets after it."""
    now = datetime(2026, 11, 28, 18, 30, tzinfo=CHI)
    passes = sky.iss_passes(now, KC, tle, days=3)
    assert len(passes) >= 3
    for p in passes:
        start = datetime.fromisoformat(p["start"])
        cut = (start + timedelta(minutes=1) - now) / timedelta(days=1)
        assert sky.iss_passes(now, KC, tle, days=cut)[-1]["start"] == p["start"]
        before = sky.iss_passes(now, KC, tle, days=(start - timedelta(minutes=5) - now) / timedelta(days=1))
        assert isinstance(before, list)
        assert [b["start"] for b in before] == [q["start"] for q in passes if q["start"] < p["start"]]
