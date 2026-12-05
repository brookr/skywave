"""Gear up: forecast at the times the kid is outside -> what to put on."""
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from hypothesis import given, settings, strategies as st

from skywave_center import gear

CHI = ZoneInfo("America/Chicago")
BUS = datetime(2026, 11, 30, 7, 30, tzinfo=CHI)
RECESS = datetime(2026, 11, 30, 12, 0, tzinfo=CHI)


def hour(start, temp, rain=0, sky="Sunny", wind="0 mph"):
    return {"start": start, "temp_f": temp, "wind": wind, "rain_chance": rain, "sky": sky}


def morning(temp, **kw):
    return [hour("2026-11-30T07:00:00-06:00", temp, **kw)]


# ---------- wind chill (NWS formula, values from the NWS wind chill chart) ----------

@pytest.mark.parametrize("temp,wind,expected", [
    (30, "10 mph", 21), (20, "15 mph", 6), (0, "20 mph", -22), (40, "5 mph", 36), (40, "30 mph", 28),
    (50, "10 mph", 46),
])
def test_wind_chill_matches_nws_chart(temp, wind, expected):
    assert gear.feels_like(temp, wind) == expected


@pytest.mark.parametrize("temp,wind", [(51, "20 mph"), (70, "30 mph"), (30, "2 mph"), (30, ""), (30, None), (30, "Calm")])
def test_no_wind_chill_when_warm_or_calm(temp, wind):
    assert gear.feels_like(temp, wind) == temp


def test_wind_range_uses_the_stronger_wind():
    assert gear.feels_like(30, "5 to 15 mph") == gear.feels_like(30, "15 mph")


# ---------- thresholds ----------

@pytest.mark.parametrize("temp,first_items", [
    (19, ["winter coat", "hat", "gloves", "snow pants"]),
    (20, ["winter coat", "hat", "gloves"]),
    (34, ["winter coat", "hat", "gloves"]),
    (35, ["warm jacket"]),
    (49, ["warm jacket"]),
    (50, ["hoodie"]),
    (61, ["hoodie"]),
    (62, ["t-shirt"]),
    (79, ["t-shirt"]),
])
def test_clothing_thresholds(temp, first_items):
    assert gear.gear_up(morning(temp, sky="Cloudy"), [BUS])["items"] == first_items


@pytest.mark.parametrize("runs,temp,items", [
    ("cold", 39, ["winter coat", "hat", "gloves"]),     # feels 34 to a kid who runs cold
    ("warm", 32, ["warm jacket"]),                      # feels 37 to a kid who runs warm
    ("normal", 39, ["warm jacket"]),
    ("something odd", 39, ["warm jacket"]),
])
def test_runs_cold_or_warm(runs, temp, items):
    assert gear.gear_up(morning(temp, sky="Cloudy"), [BUS], runs=runs)["items"] == items


def test_detail_reports_the_real_feels_like_not_the_shifted_one():
    g = gear.gear_up(morning(39, sky="Cloudy"), [BUS], runs="cold")
    assert g["detail"].startswith("Feels like 39°F at 7:30 AM.")


def test_coldest_time_wins():
    hours = [hour("2026-11-30T07:00:00-06:00", 30, sky="Cloudy"), hour("2026-11-30T12:00:00-06:00", 55, sky="Cloudy")]
    g = gear.gear_up(hours, [BUS, RECESS])
    assert g["items"][0] == "winter coat" and "7:30 AM" in g["detail"]


def test_rain_and_snow():
    assert gear.gear_up(morning(55, rain=40, sky="Showers"), [BUS])["items"] == ["hoodie", "raincoat"]
    assert gear.gear_up(morning(55, rain=39, sky="Showers"), [BUS])["items"] == ["hoodie"]
    snow = gear.gear_up(morning(28, rain=70, sky="Light Snow"), [BUS])
    assert snow["items"][-1] == "snow boots" and "raincoat" not in snow["items"]
    assert snow["icon"] == "snow" and "Snow likely around 7:30 AM." in snow["detail"]


def test_sun_hat_only_when_hot_and_sunny():
    assert gear.gear_up(morning(85, sky="Sunny"), [BUS])["items"] == ["t-shirt", "sun hat"]
    assert gear.gear_up(morning(85, sky="Cloudy"), [BUS])["items"] == ["t-shirt"]
    assert gear.gear_up(morning(79, sky="Sunny"), [BUS])["items"] == ["t-shirt"]


def test_time_formatting_drops_zero_minutes():
    g = gear.gear_up([hour("2026-11-30T12:00:00-06:00", 30)], [RECESS])
    assert "at 12 PM." in g["detail"]


def test_no_forecast_for_those_times():
    later = [hour("2026-11-30T08:00:00-06:00", 30)]
    assert gear.gear_up(later, [BUS])["items"] == []
    assert gear.gear_up([], [BUS])["headline"] == "No forecast yet"
    assert gear.gear_up(morning(30), [])["items"] == []


def test_forecast_hour_lookup_picks_the_hour_in_progress():
    hours = [hour(f"2026-11-30T{h:02d}:00:00-06:00", h) for h in range(5, 10)]
    assert gear._at(hours, BUS)["temp_f"] == 7
    assert gear._at(hours, datetime(2026, 11, 30, 4, 59, tzinfo=CHI)) is None


def test_forecast_hour_lookup_handles_unsorted_hours():
    hours = [hour("2026-11-30T09:00:00-06:00", 9), hour("2026-11-30T07:00:00-06:00", 7), hour("2026-11-30T08:00:00-06:00", 8)]
    assert gear._at(hours, BUS)["temp_f"] == 7


def test_headline_and_chip():
    g = gear.gear_up(morning(19, sky="Cloudy"), [BUS])
    assert g["headline"] == "Gear up: winter coat, hat, gloves and snow pants"
    assert g["chip"] == "WINTER COAT TODAY"
    assert gear.gear_up(morning(45, sky="Cloudy"), [BUS])["headline"] == "Gear up: warm jacket"


@settings(max_examples=300, deadline=None)
@given(st.integers(-30, 110), st.integers(0, 100), st.integers(0, 60),
       st.sampled_from(["Sunny", "Cloudy", "Rain", "Light Snow", "Chance Showers And Thunderstorms", ""]),
       st.sampled_from(["normal", "cold", "warm"]))
def test_gear_up_always_gives_one_main_layer(temp, rain, wind, sky, runs):
    g = gear.gear_up(morning(temp, rain=rain, sky=sky, wind=f"{wind} mph"), [BUS], runs=runs)
    mains = {"winter coat", "warm jacket", "hoodie", "t-shirt"}
    assert g["items"][0] in mains and sum(i in mains for i in g["items"]) == 1
    assert g["headline"].startswith("Gear up: ") and g["chip"].endswith(" TODAY")
    assert g["icon"] in ("snow", "rain", "coat", "jacket", "tshirt")
    assert len(set(g["items"])) == len(g["items"])


@settings(max_examples=100, deadline=None)
@given(st.integers(-20, 100), st.integers(-20, 100))
def test_colder_never_means_fewer_layers(t1, t2):
    order = ["t-shirt", "hoodie", "warm jacket", "winter coat"]
    cold, warm = sorted([t1, t2])
    a = gear.gear_up(morning(cold, sky="Cloudy"), [BUS])["items"][0]
    b = gear.gear_up(morning(warm, sky="Cloudy"), [BUS])["items"][0]
    assert order.index(a) >= order.index(b)


def test_old_forecast_is_not_used_for_a_later_day():
    old = [hour("2026-11-30T07:00:00-06:00", 55)]
    later = datetime(2026, 12, 3, 7, 30, tzinfo=CHI)
    assert gear.gear_up(old, [later])["items"] == []


def test_forecast_end_time_is_respected():
    h = [dict(hour("2026-11-30T06:00:00-06:00", 30), end="2026-11-30T08:00:00-06:00")]
    assert gear.gear_up(h, [BUS])["items"][0] == "winter coat"


def test_hoodie_weather_gets_the_jacket_icon_not_the_tshirt():
    assert gear.gear_up(morning(55, sky="Cloudy"), [BUS])["icon"] == "jacket"
    assert gear.gear_up(morning(70, sky="Cloudy"), [BUS])["icon"] == "tshirt"


def test_chip_names_the_day():
    assert gear.gear_up(morning(55, sky="Cloudy"), [BUS], day="tomorrow")["chip"] == "HOODIE TOMORROW"


def test_no_wind_chill_at_exactly_3_mph():
    """NWS: wind chill applies only with wind ABOVE 3 mph."""
    assert gear.feels_like(30, "3 mph") == 30
    assert gear.feels_like(30, "4 mph") < 30


@pytest.mark.parametrize("temp,hat", [(79, False), (80, True)])
def test_sun_hat_from_80_degrees(temp, hat):
    assert ("sun hat" in gear.gear_up(morning(temp, sky="Sunny"), [BUS])["items"]) == hat
