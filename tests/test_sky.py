"""Sky math: moon, sun, planets, meteor showers, space station, calendar.

Where a test needs a real-world answer it uses published values (USNO / timeanddate) with a tolerance,
not numbers copied from this code's own output.
"""
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from hypothesis import given, settings, strategies as st

from skywave_center import feeds, sky

UTC = timezone.utc
CHI = ZoneInfo("America/Chicago")
KC = sky.Place(39.0997, -94.5786, "America/Chicago")
TROMSO = sky.Place(69.65, 18.96, "Europe/Oslo")        # polar night in December, midnight sun in June
HONOLULU = sky.Place(21.31, -157.86, "Pacific/Honolulu")   # no DST
ANCHORAGE = sky.Place(61.22, -149.90, "America/Anchorage")

days_2026 = st.dates(min_value=date(2026, 1, 1), max_value=date(2027, 12, 31))


# ---------- compass ----------

@pytest.mark.parametrize("az,expected", [
    (0, "N"), (22.4, "N"), (22.6, "NE"), (45, "NE"), (90, "E"), (135, "SE"), (180, "S"),
    (225, "SW"), (270, "W"), (315, "NW"), (337.4, "NW"), (337.6, "N"), (359.9, "N"), (360, "N"), (-45, "NW"), (720 + 90, "E"),
])
def test_compass_points(az, expected):
    assert sky.compass(az) == expected


# ---------- moon ----------

@pytest.mark.parametrize("when,full", [
    (datetime(2026, 11, 24, 14, 53, tzinfo=UTC), True),     # full moon, published 24 Nov 2026 14:53 UTC
    (datetime(2026, 3, 3, 11, 38, tzinfo=UTC), True),       # full moon (total lunar eclipse) 3 Mar 2026
    (datetime(2026, 12, 9, 0, 52, tzinfo=UTC), False),      # new moon 9 Dec 2026
])
def test_moon_illumination_at_published_full_and_new_moons(when, full):
    s = sky.moon_state(when)
    if full:
        assert s["illumination"] > 0.99
        assert abs(s["angle"] - 180) < 1
    else:
        assert s["illumination"] < 0.01


def test_moon_waxes_then_wanes():
    before = sky.moon_state(datetime(2026, 11, 20, tzinfo=UTC))
    after = sky.moon_state(datetime(2026, 11, 28, tzinfo=UTC))
    assert before["waxing"] and not after["waxing"]


@settings(max_examples=40, deadline=None)
@given(days_2026)
def test_moon_state_is_well_formed(d):
    s = sky.moon_state(datetime(d.year, d.month, d.day, 22, tzinfo=CHI))
    assert 0 <= s["illumination"] <= 1 and 0 <= s["angle"] < 360
    assert s["waxing"] == (s["angle"] < 180)


def test_phase_timeline_steps_through_all_eight_in_order():
    steps = sky.phase_timeline(datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 12, 31, tzinfo=UTC))
    times = [t for t, _ in steps]
    assert times == sorted(times)
    for (t0, a), (t1, b) in zip(steps, steps[1:]):
        assert sky.PHASES8.index(b) == (sky.PHASES8.index(a) + 1) % 8, (t0, a, b)
        assert timedelta(days=3) < t1 - t0 < timedelta(days=4.5)
    assert {n for _, n in steps} == set(sky.PHASES8)


@pytest.mark.parametrize("when,name", [
    (datetime(2026, 11, 24, 12, tzinfo=UTC), "Full moon"),
    (datetime(2026, 12, 9, 6, tzinfo=UTC), "New moon"),
    (datetime(2026, 11, 28, 12, tzinfo=UTC), "Waning gibbous"),
    (datetime(2026, 12, 5, 12, tzinfo=UTC), "Waning crescent"),
    (datetime(2026, 12, 13, 12, tzinfo=UTC), "Waxing crescent"),
    (datetime(2026, 12, 20, 12, tzinfo=UTC), "Waxing gibbous"),
])
def test_phase_name_on_known_dates(when, name):
    assert sky.phase_name(when) == name


@settings(max_examples=40, deadline=None)
@given(days_2026, st.integers(0, 23))
def test_moon_row_is_five_consecutive_phases(d, hour):
    when = datetime(d.year, d.month, d.day, hour, tzinfo=CHI)
    row = sky.moon_row(when, KC)
    assert len(row) == 5 and [r["today"] for r in row] == [False, False, True, False, False]
    idx = [sky.PHASES8.index(r["name"]) for r in row]
    for a, b in zip(idx, idx[1:]):
        assert b == (a + 1) % 8, [r["name"] for r in row]
    dates = [r["date"] for r in row]
    today = when.astimezone(CHI).date().isoformat()
    assert dates[2] == today
    assert dates[0] <= dates[1] <= today <= dates[3] <= dates[4]
    assert dates[0] < today < dates[4]


# ---------- calendar ----------

@pytest.mark.parametrize("today", [date(2026, 11, 28), date(2026, 12, 31), date(2027, 1, 1), date(2026, 3, 8),
                                   date(2026, 11, 1), date(2026, 2, 28), date(2028, 2, 29), date(2026, 11, 29)])
def test_calendar_shape(today):
    cal = sky.calendar(datetime(today.year, today.month, today.day, 12, tzinfo=CHI), KC)
    days = [date.fromisoformat(d["date"]) for d in cal["days"]]
    assert len(days) == 35 and days[0].weekday() == 6
    assert all(b - a == timedelta(days=1) for a, b in zip(days, days[1:]))
    i = days.index(today)
    assert 7 <= i < 14
    assert all(d["past"] == (date.fromisoformat(d["date"]) < today) for d in cal["days"])
    assert sum(d["today"] for d in cal["days"]) == 1
    assert cal["start"] == days[0].isoformat() and cal["end"] == days[-1].isoformat()


def test_calendar_marks_quadrantids_across_new_year():
    cal = sky.calendar(datetime(2026, 12, 28, 12, tzinfo=CHI), KC)
    jan3 = next(d for d in cal["days"] if d["date"] == "2027-01-03")
    assert jan3["events"] == ["meteor"]


def test_calendar_merges_rockets_and_meteors_in_a_fixed_order():
    cal = sky.calendar(datetime(2026, 12, 10, 12, tzinfo=CHI), KC, {"2026-12-14": ["rocket", "rocket"]})
    assert next(d for d in cal["days"] if d["date"] == "2026-12-14")["events"] == ["meteor", "rocket"]


def test_calendar_uses_local_date_not_utc():
    late = datetime(2026, 11, 29, 3, 30, tzinfo=UTC)          # 9:30 PM on the 28th in Kansas City
    cal = sky.calendar(late, KC)
    assert next(d for d in cal["days"] if d["today"])["date"] == "2026-11-28"


# ---------- sun ----------

@pytest.mark.parametrize("day,rise,set_", [
    (date(2026, 6, 21), (5, 47), (20, 51)),      # Kansas City, published times, CDT
    (date(2026, 12, 21), (7, 33), (17, 1)),      # CST
])
def test_sunrise_sunset_kansas_city(day, rise, set_):
    t = sky.sun_times(datetime(day.year, day.month, day.day, 12, tzinfo=CHI), KC)
    r, s = datetime.fromisoformat(t["sunrise"]), datetime.fromisoformat(t["sunset"])
    assert r.date() == day and s.date() == day
    assert abs((r.hour * 60 + r.minute) - (rise[0] * 60 + rise[1])) <= 5
    assert abs((s.hour * 60 + s.minute) - (set_[0] * 60 + set_[1])) <= 5


def test_sun_times_is_the_local_day_even_late_at_night():
    late = datetime(2026, 11, 29, 5, 0, tzinfo=UTC)            # 11 PM on the 28th in Kansas City
    t = sky.sun_times(late, KC)
    assert t["sunrise"].startswith("2026-11-28") and t["sunset"].startswith("2026-11-28")


def test_polar_night_and_midnight_sun_do_not_crash():
    assert sky.sun_times(datetime(2026, 12, 21, 12, tzinfo=UTC), TROMSO) == {}
    assert sky.sun_times(datetime(2026, 6, 21, 12, tzinfo=UTC), TROMSO) == {}
    assert sky.planets_tonight(datetime(2026, 6, 21, 12, tzinfo=UTC), TROMSO) == []


@pytest.mark.parametrize("day", [date(2026, 3, 8), date(2026, 11, 1)])   # US DST switch days
def test_sun_times_on_dst_change_days(day):
    t = sky.sun_times(datetime(day.year, day.month, day.day, 12, tzinfo=CHI), KC)
    assert set(t) == {"sunrise", "sunset"}
    assert t["sunrise"] < t["sunset"]


# ---------- planets ----------

def test_planets_tonight_are_above_ten_degrees_after_dark():
    out = sky.planets_tonight(datetime(2026, 11, 28, 18, 30, tzinfo=CHI), KC)
    names = [p["name"] for p in out]
    assert "Saturn" in names
    for p in out:
        assert p["altitude"] > 10 and p["direction"] in sky.COMPASS
        assert p["from"] <= p["to"]
        assert datetime.fromisoformat(p["from"]).hour >= 17


@pytest.mark.parametrize("place", [KC, HONOLULU, ANCHORAGE])
def test_planets_tonight_anywhere_in_the_us(place):
    out = sky.planets_tonight(datetime(2026, 11, 28, 23, tzinfo=UTC), place)
    for p in out:
        assert {"name", "from", "to", "direction", "altitude"} <= set(p)


# ---------- meteor showers ----------

def test_meteor_showers_wrap_into_next_year():
    out = sky.meteor_showers(datetime(2026, 12, 28, 12, tzinfo=CHI), KC, days_ahead=10)
    assert [m["name"] for m in out] == ["Quadrantids"]
    assert out[0]["peak"] == "2027-01-03"


def test_meteor_shower_on_peak_day_counts():
    out = sky.meteor_showers(datetime(2026, 12, 14, 22, tzinfo=CHI), KC, days_ahead=0)
    assert [m["name"] for m in out] == ["Geminids"]


def test_meteor_showers_are_sorted_and_rated():
    out = sky.meteor_showers(datetime(2026, 11, 28, 12, tzinfo=CHI), KC)
    assert [m["peak"] for m in out] == sorted(m["peak"] for m in out)
    for m in out:
        expected = "great" if m["moon"] < 0.3 else "good" if m["moon"] < 0.6 else "washed out by the moon"
        assert m["rating"] == expected


def test_meteor_showers_use_local_date():
    # 11 PM on 11 Dec in Kansas City is already the 12th in UTC; the Geminids (14th) are still 3 days away locally
    out = sky.meteor_showers(datetime(2026, 12, 12, 5, tzinfo=UTC), KC, days_ahead=2)
    assert out == []


# ---------- space station ----------

@pytest.fixture(scope="module")
def tle():
    return feeds.iss_tle()


def test_iss_passes_obey_the_visibility_rules(tle):
    from skyfield.api import EarthSatellite, wgs84
    now = datetime(2026, 11, 28, 18, 30, tzinfo=CHI)
    passes = sky.iss_passes(now, KC, tle, days=3)
    assert passes
    ts, eph = sky._sky()
    sat = EarthSatellite(tle[-2], tle[-1], "ISS", ts)
    topos = wgs84.latlon(KC.lat, KC.lon)
    for p in passes:
        start = datetime.fromisoformat(p["start"])
        assert start.utcoffset() == timedelta(hours=-6)
        assert now <= start <= now + timedelta(days=3)
        assert p["max_altitude"] >= 10 and p["from"] in sky.COMPASS and p["to"] in sky.COMPASS
        assert p["brightness"] == ("very bright" if p["max_altitude"] >= 40 else "bright")
        # an independent check of all three rules, one minute in (start is rounded down to the minute)
        if p["minutes"] >= 2:
            t = ts.from_datetime(start + timedelta(minutes=1))
            sun_alt = (eph["earth"] + topos).at(t).observe(eph["sun"]).apparent().altaz()[0].degrees
            assert sun_alt < -6
            assert (sat - topos).at(t).altaz()[0].degrees >= 10
            assert sat.at(t).is_sunlit(eph)


def test_iss_passes_hide_when_orbit_is_too_old_either_way(tle):
    from skyfield.api import EarthSatellite
    ts, _ = sky._sky()
    epoch = EarthSatellite(tle[-2], tle[-1], "ISS", ts).epoch.utc_datetime()
    assert sky.iss_passes(epoch + timedelta(days=6), KC, tle) == []
    assert sky.iss_passes(epoch - timedelta(days=6), KC, tle) == []
    assert isinstance(sky.iss_passes(epoch + timedelta(days=4), KC, tle), list)


def test_iss_passes_accept_two_line_tle(tle):
    now = datetime(2026, 11, 28, 18, 30, tzinfo=CHI)
    assert sky.iss_passes(now, KC, tle[-2:]) == sky.iss_passes(now, KC, tle)


def test_iss_pass_already_overhead_is_still_shown(tle):
    """Refreshing the screen in the middle of a pass mustn't make that pass vanish."""
    now = datetime(2026, 11, 28, 18, 30, tzinfo=CHI)
    for p in sky.iss_passes(now, KC, tle, days=3):
        start = datetime.fromisoformat(p["start"])
        if p["minutes"] < 2:
            continue
        mid = start + timedelta(minutes=1)
        first = sky.iss_passes(mid, KC, tle, days=3)[0]
        assert mid <= datetime.fromisoformat(first["start"]) <= start + timedelta(minutes=p["minutes"]), (p, first)


def test_demo_evening_pass_that_enters_shadow_before_peak_is_shown(tle):
    """28 Nov 2026, 18:40 CST: the station is lit for its first few minutes, then enters Earth's shadow."""
    passes = sky.iss_passes(datetime(2026, 11, 28, 18, 30, tzinfo=CHI), KC, tle, days=1)
    assert passes and passes[0]["start"].startswith("2026-11-28T18:4")


def test_iss_predictions_stop_where_the_orbit_gets_too_old(tle):
    from skyfield.api import EarthSatellite
    ts, _ = sky._sky()
    epoch = EarthSatellite(tle[-2], tle[-1], "ISS", ts).epoch.utc_datetime()
    for p in sky.iss_passes(epoch + timedelta(days=4), KC, tle, days=3):
        assert datetime.fromisoformat(p["start"]) <= epoch + timedelta(days=5)


def test_planets_tonight_only_lists_what_is_still_to_come():
    early = sky.planets_tonight(datetime(2026, 11, 28, 17, 0, tzinfo=CHI), KC)
    late = sky.planets_tonight(datetime(2026, 11, 28, 23, 0, tzinfo=CHI), KC)
    assert {p["name"] for p in late} <= {p["name"] for p in early}
    for p in late:
        assert datetime.fromisoformat(p["from"]) >= datetime(2026, 11, 28, 23, 0, tzinfo=CHI)
    gone = {p["name"] for p in early if datetime.fromisoformat(p["to"]) < datetime(2026, 11, 28, 22, 40, tzinfo=CHI)}
    assert not gone & {p["name"] for p in late}


def _sun_alt(when, place):
    from skyfield.api import wgs84
    ts, eph = sky._sky()
    return (eph["earth"] + wgs84.latlon(place.lat, place.lon)).at(ts.from_datetime(when)).observe(eph["sun"]).apparent().altaz()[0].degrees


@pytest.mark.parametrize("place,when", [
    (sky.Place(71.29, -156.79, "America/Anchorage"), datetime(2026, 6, 21, 22, tzinfo=ZoneInfo("America/Anchorage"))),   # midnight sun
    (sky.Place(64.84, -147.72, "America/Anchorage"), datetime(2026, 6, 20, 22, tzinfo=ZoneInfo("America/Anchorage"))),   # Fairbanks
    (sky.Place(64.15, -21.94, "Atlantic/Reykjavik"), datetime(2026, 6, 1, 21, tzinfo=ZoneInfo("Atlantic/Reykjavik"))),    # white night
    (KC, datetime(2026, 11, 28, 18, 30, tzinfo=CHI)),
    (TROMSO, datetime(2026, 12, 21, 13, tzinfo=ZoneInfo("Europe/Oslo"))),                                              # polar night
])
def test_planets_are_only_listed_while_the_sky_is_dark(place, when):
    for p in sky.planets_tonight(when, place):
        for t in (p["from"], p["to"]):
            assert _sun_alt(datetime.fromisoformat(t), place) < -6, (p, t)


def test_no_planets_in_far_north_summer():
    fairbanks = sky.Place(64.84, -147.72, "America/Anchorage")
    assert sky.planets_tonight(datetime(2026, 6, 20, 22, tzinfo=ZoneInfo("America/Anchorage")), fairbanks) == []
    assert sky.dark_times(datetime(2026, 6, 1, 21, tzinfo=ZoneInfo("Atlantic/Reykjavik")),
                          sky.Place(64.15, -21.94, "Atlantic/Reykjavik")) == []


def test_polar_night_is_dark_by_mid_afternoon():
    """Tromsø in midwinter: the sun never rises, and midday is only twilight (about -3 degrees), so dark from ~14:00."""
    times = sky.dark_times(datetime(2026, 12, 21, 12, tzinfo=ZoneInfo("Europe/Oslo")), TROMSO)
    assert times and 13 <= times[0].hour <= 15


def test_meteor_peak_last_night_still_shows():
    out = sky.meteor_showers(datetime(2026, 8, 13, 1, 0, tzinfo=CHI), KC, days_ahead=0)
    assert [m["name"] for m in out] == ["Perseids"]


def test_calendar_accepts_new_event_kinds():
    cal = sky.calendar(datetime(2026, 12, 10, 12, tzinfo=CHI), KC, {"2026-12-14": ["eclipse", "rocket"]})
    assert next(d for d in cal["days"] if d["date"] == "2026-12-14")["events"] == ["meteor", "rocket", "eclipse"]


def test_iss_brightness_matches_the_height_shown(tle):
    """Very bright from 40 degrees, judged by the same rounded height the screen shows."""
    for p in sky.iss_passes(datetime(2026, 11, 28, 0, 0, tzinfo=UTC), sky.Place(35, -90, "America/Chicago"), tle, days=5):
        assert p["brightness"] == ("very bright" if p["max_altitude"] >= 40 else "bright"), p


def test_iss_looks_three_days_ahead(tle):
    now = datetime(2026, 11, 28, 18, 30, tzinfo=CHI)
    passes = sky.iss_passes(now, KC, tle)
    assert all(datetime.fromisoformat(p["start"]) <= now + timedelta(days=3) for p in passes)
    assert any(datetime.fromisoformat(p["start"]) > now + timedelta(days=2) for p in passes)


def test_meteor_showers_look_60_days_ahead():
    out = sky.meteor_showers(datetime(2026, 11, 4, 12, tzinfo=CHI), KC)       # Ursids on Dec 22 is 48 days out; Quadrantids 60
    assert [m["name"] for m in out] == ["Leonids", "Geminids", "Ursids", "Quadrantids"]
    assert "Quadrantids" not in [m["name"] for m in sky.meteor_showers(datetime(2026, 11, 3, 12, tzinfo=CHI), KC)]


def test_dark_times_every_20_minutes():
    t = sky.dark_times(datetime(2026, 11, 28, 18, 30, tzinfo=CHI), KC)
    assert all(b - a == timedelta(minutes=20) for a, b in zip(t, t[1:]))


@pytest.mark.parametrize("hour", [1, 4])
def test_after_midnight_tonight_is_the_night_we_are_in(hour):
    when = datetime(2026, 11, 29, hour, 0, tzinfo=CHI)
    for p in sky.planets_tonight(when, KC):
        assert datetime.fromisoformat(p["from"]) >= when
        assert datetime.fromisoformat(p["to"]).date() == when.date() and datetime.fromisoformat(p["to"]).hour < 8
    times = sky.dark_times(when, KC)
    assert times and times[0] == when and all(t.hour < 8 for t in times)


# ---------- pointing at things (Mission 1 levels) ----------
# Answer key: JPL Horizons, observer at downtown Kansas City (39.0997 N, 94.5786 W), apparent and refracted,
# fetched 29 Nov 2026. Moon 2026-11-28 13:30 UTC: azimuth 263.88, altitude 42.40. Saturn 2026-11-29 00:30 UTC:
# azimuth 139.80, altitude 44.18.

@pytest.mark.parametrize("body,utc,alt,direction", [
    ("moon", "2026-11-28T13:30:00+00:00", 42.40, "W"),
    ("Saturn", "2026-11-29T00:30:00+00:00", 44.18, "SE"),
])
def test_position_matches_jpl_horizons(body, utc, alt, direction):
    got = sky.position(body, datetime.fromisoformat(utc), KC)
    assert got["altitude"] == pytest.approx(alt, abs=0.25) and got["direction"] == direction


@pytest.mark.parametrize("alt,i", [(0, 0), (9.9, 0), (10, 1), (29.9, 1), (30, 2), (54.9, 2), (55, 3), (79.9, 3), (80, 4), (90, 4)])
def test_angle_for(alt, i):
    assert sky.angle_for(alt) == i


@given(st.floats(0, 90), st.integers(0, 4))
def test_angle_matches_its_own_picture_and_near_neighbours(alt, choice):
    _, lo, hi = sky.ANGLES[choice]
    assert sky.angle_matches(choice, alt) == (lo - sky.ANGLE_SLACK <= alt <= hi + sky.ANGLE_SLACK)
    assert sky.angle_matches(sky.angle_for(alt), alt)                 # the best picture always counts


@pytest.mark.parametrize("choice,alt", [(-1, 20), (5, 20), (0, -0.5), (2, -40)])
def test_angle_never_matches_below_the_horizon_or_off_the_list(choice, alt):
    assert not sky.angle_matches(choice, alt)


def test_moon_findable_except_near_new_moon():
    assert not sky.moon_findable(datetime(2026, 12, 9, 1, tzinfo=timezone.utc))       # new moon 9 Dec 00:52 UTC
    assert sky.moon_findable(datetime(2026, 12, 12, 1, tzinfo=timezone.utc))
    assert sky.moon_findable(datetime(2026, 11, 28, 13, tzinfo=timezone.utc))


def test_next_up_waits_for_a_kid_to_be_awake_and_planets_for_dark():
    t = sky.next_up("moon", datetime(2026, 11, 29, 0, 30, tzinfo=timezone.utc), KC)
    local = t.astimezone(KC.zone)
    assert 6 <= local.hour < 21 and sky.position("moon", t, KC)["altitude"] >= 10
    sat = sky.next_up("Saturn", datetime(2026, 11, 28, 18, tzinfo=timezone.utc), KC)        # noon in KC
    assert sat.astimezone(KC.zone).hour >= 17                                                # waits for dark
    assert sky.next_up("moon", datetime(2026, 12, 8, 12, tzinfo=timezone.utc), KC, hours=24) is None   # new moon


def test_full_moons():
    got = sky.full_moons(datetime(2026, 11, 28, tzinfo=timezone.utc), datetime(2027, 2, 1, tzinfo=timezone.utc))
    assert [f.date().isoformat() for f in got] == ["2026-12-24", "2027-01-22"]


def test_passes_say_whether_they_fade_and_where_they_end():
    tle = feeds.iss_tle()
    now = datetime.fromisoformat("2026-11-27T17:00:00-06:00")
    first = sky.iss_passes(now, KC, tle, days=0.2)[0]
    assert (first["start"], first["from"], first["to"], first["fades"]) == ("2026-11-27T17:51-06:00", "NW", "NE", True)


def test_an_early_evening_pass_stays_lit_to_the_horizon():
    """Right after sunset the station is still in sunlight the whole way across: it doesn't fade out."""
    now = datetime.fromisoformat("2026-12-01T17:00:00-06:00")
    x = next(p for p in sky.iss_passes(now, KC, feeds.iss_tle(), days=0.2) if p["start"] == "2026-12-01T17:52-06:00")
    assert (x["from"], x["to"], x["fades"]) == ("NW", "SE", False)


# ---------- the best nights for stars ----------

def test_evening_moonlight_counts_only_while_the_moon_is_up():
    from datetime import date
    light = sky.evening_moonlight([date(2026, 11, 24), date(2026, 11, 29), date(2026, 12, 1), date(2026, 12, 9)], KC)
    assert light[date(2026, 11, 24)] > 0.95                 # full moon, up all evening
    assert 0 < light[date(2026, 11, 29)] < sky.DARK_NIGHT    # 62% lit, but it rises around 10 PM
    assert light[date(2026, 12, 1)] == 0                    # a half moon that rises after 1 AM: a dark evening
    assert light[date(2026, 12, 9)] == 0                    # new moon
    assert sky.evening_moonlight([], KC) == {}


def test_moonrise_agrees_with_the_moonlight():
    """Cross-check with skyfield's own rise and set search, a separate path from the altitude samples."""
    from skyfield import almanac
    from skyfield.api import wgs84
    ts, eph = sky._sky()
    f = almanac.risings_and_settings(eph, eph["moon"], wgs84.latlon(KC.lat, KC.lon))
    t, up = almanac.find_discrete(ts.from_datetime(datetime(2026, 11, 29, 12, tzinfo=CHI)), ts.from_datetime(datetime(2026, 11, 30, 2, tzinfo=CHI)), f)
    rise = [x.utc_datetime().astimezone(CHI) for x, u in zip(t, up) if u][0]
    assert 21 <= rise.hour <= 22                            # so only the last few evening samples have the moon up


def test_a_sky_that_never_gets_dark_has_no_moonlight_reading():
    from datetime import date
    north = sky.Place(64.8, -147.7, "America/Anchorage")    # Fairbanks in June: twilight all night
    assert sky.evening_moonlight([date(2026, 6, 21)], north)[date(2026, 6, 21)] is None
    cal = sky.calendar(datetime(2026, 6, 21, 12, tzinfo=ZoneInfo("America/Anchorage")), north)
    assert not any(d["dark"] for d in cal["days"] if d["moonlight"] is None)


def test_calendar_darkness_is_the_evenings_moonlight():
    cal = sky.calendar(datetime(2026, 11, 28, 12, tzinfo=CHI), KC)
    by = {d["date"]: d for d in cal["days"]}
    assert by["2026-11-29"]["dark"] and by["2026-11-29"]["illumination"] > 0.6
    assert not by["2026-11-28"]["dark"] and by["2026-11-28"]["moonlight"] > sky.DARK_NIGHT
    assert all(d["dark"] == (d["moonlight"] is not None and d["moonlight"] < sky.DARK_NIGHT) for d in cal["days"])
