"""The alarm: any time, any days, a glow and rising sound before it, silencing that only covers today."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from hypothesis import given, settings, strategies as st

from skywave_center import alarm
from skywave_center.config import Alarm

TZ = "America/Chicago"
CHI = ZoneInfo(TZ)
WEEKDAYS = ["mon", "tue", "wed", "thu", "fri"]


def at(y, mo, d, h, mi, s=0):
    return datetime(y, mo, d, h, mi, s, tzinfo=CHI)


# 30 Nov 2026 is a Monday
MON = (2026, 11, 30)


def test_next_alarm_later_today():
    a = Alarm(time="06:45", days=WEEKDAYS)
    assert alarm.next_alarm(a, at(*MON, 6, 0), TZ) == at(*MON, 6, 45)


def test_next_alarm_skips_to_tomorrow_once_passed():
    a = Alarm(time="06:45", days=WEEKDAYS)
    assert alarm.next_alarm(a, at(*MON, 6, 45), TZ) == at(2026, 12, 1, 6, 45)


def test_next_alarm_skips_the_weekend():
    a = Alarm(time="06:45", days=WEEKDAYS)
    assert alarm.next_alarm(a, at(2026, 12, 4, 7, 0), TZ) == at(2026, 12, 7, 6, 45)   # Fri after -> Mon


def test_next_alarm_one_day_a_week_same_weekday_next_week():
    a = Alarm(time="06:45", days=["mon"])
    assert alarm.next_alarm(a, at(*MON, 7, 0), TZ) == at(2026, 12, 7, 6, 45)


@pytest.mark.parametrize("a", [Alarm(enabled=False), Alarm(days=[])])
def test_no_next_alarm_when_off(a):
    assert alarm.next_alarm(a, at(*MON, 6, 0), TZ) is None
    assert alarm.state(a, at(*MON, 6, 55), TZ)["mode"] == "night"


def test_next_alarm_takes_utc_input():
    a = Alarm(time="06:45", days=WEEKDAYS)
    assert alarm.next_alarm(a, datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc), TZ) == at(*MON, 6, 45)


@pytest.mark.parametrize("minute,mode,progress", [
    (34, "night", 0.0), (35, "glow", 0.0), (40, "glow", 0.5), (44, "glow", 0.9),
    (45, "ring", 1.0), (60, "ring", 1.0),
])
def test_glow_then_ring(minute, mode, progress):
    a = Alarm(time="06:45", days=["mon"], glow_minutes=10)
    s = alarm.state(a, at(*MON, 6, 0) + timedelta(minutes=minute), TZ)
    assert (s["mode"], s["progress"]) == (mode, progress)


def test_ring_stops_after_ring_minutes():
    a = Alarm(time="06:45", days=["mon"])
    assert alarm.state(a, at(*MON, 7, 14), TZ)["mode"] == "ring"
    assert alarm.state(a, at(*MON, 7, 15), TZ)["mode"] == "night"
    assert alarm.state(a, at(*MON, 7, 0), TZ, ring_minutes=10)["mode"] == "night"


def test_glow_can_be_longer_or_off():
    a = Alarm(time="06:45", days=["mon"], glow_minutes=30)
    assert alarm.state(a, at(*MON, 6, 20), TZ)["mode"] == "glow"
    off = Alarm(time="06:45", days=["mon"], glow_minutes=0)
    assert alarm.state(off, at(*MON, 6, 44), TZ)["mode"] == "night"
    assert alarm.state(off, at(*MON, 6, 45), TZ)["mode"] == "ring"


def test_silence_covers_today_only():
    a = Alarm(time="06:45", days=WEEKDAYS)
    assert alarm.state(a, at(*MON, 6, 50), TZ, silenced="2026-11-30")["mode"] == "night"
    assert alarm.state(a, at(*MON, 6, 40), TZ, silenced="2026-11-30")["mode"] == "night"
    assert alarm.state(a, at(2026, 12, 1, 6, 50), TZ, silenced="2026-11-30")["mode"] == "ring"


def test_state_reports_next_alarm_and_time():
    a = Alarm(time="06:45", days=WEEKDAYS)
    s = alarm.state(a, at(*MON, 5, 0), TZ)
    assert s["alarm"] == "06:45" and s["next"] == at(*MON, 6, 45).isoformat() and s["glow_minutes"] == 10


# ---------- around midnight ----------

def test_glow_starts_the_evening_before_a_just_after_midnight_alarm():
    """Alarm at 00:05 on Monday with a 10-minute glow: the glow starts Sunday 23:55."""
    a = Alarm(time="00:05", days=["mon"], glow_minutes=10)
    s = alarm.state(a, at(2026, 11, 29, 23, 58), TZ)
    assert s["mode"] == "glow" and s["progress"] == 0.3


def test_ring_continues_past_midnight_for_a_late_alarm():
    """Alarm at 23:50 on Sunday rings for 30 minutes, so 00:05 Monday is still ringing."""
    a = Alarm(time="23:50", days=["sun"])
    assert alarm.state(a, at(2026, 11, 30, 0, 5), TZ)["mode"] == "ring"


def test_silencing_a_ring_that_crosses_midnight():
    a = Alarm(time="23:50", days=["sun"])
    assert alarm.state(a, at(2026, 11, 30, 0, 5), TZ, silenced="2026-11-29")["mode"] == "night"


# ---------- daylight saving ----------

def test_alarm_on_the_spring_forward_morning():
    """8 Mar 2026: clocks jump 2:00 -> 3:00. An alarm at 06:45 still rings at 06:45 CDT."""
    a = Alarm(time="06:45", days=["sun"])
    assert alarm.next_alarm(a, at(2026, 3, 8, 0, 0), TZ).utcoffset() == timedelta(hours=-5)
    assert alarm.state(a, at(2026, 3, 8, 6, 40), TZ)["mode"] == "glow"


def test_alarm_in_the_skipped_hour_still_rings():
    """An alarm set for 02:30 on the morning 2:00-3:00 doesn't exist must still go off, not vanish."""
    a = Alarm(time="02:30", days=["sun"])
    start = datetime(2026, 3, 8, 7, 0, tzinfo=timezone.utc)                  # 01:00 CST
    modes = {m: alarm.state(a, start + timedelta(minutes=m), TZ)["mode"] for m in range(0, 120)}
    first_ring = min(m for m, x in modes.items() if x == "ring")
    assert (start + timedelta(minutes=first_ring)).astimezone(CHI).strftime("%H:%M %Z") == "03:30 CDT"
    assert alarm.next_alarm(a, start, TZ).strftime("%H:%M %Z") == "03:30 CDT"


def test_alarm_in_the_repeated_hour_rings_once():
    """1 Nov 2026: 1:00-2:00 happens twice. An alarm at 01:30 rings the first time and not again an hour later."""
    a = Alarm(time="01:30", days=["sun"], glow_minutes=10)
    start = datetime(2026, 11, 1, 5, 0, tzinfo=timezone.utc)          # 00:00 CDT
    modes = [alarm.state(a, start + timedelta(minutes=m), TZ, ring_minutes=5)["mode"] for m in range(0, 240)]
    rings = sum(1 for x, y in zip(["night"] + modes, modes) if y == "ring" and x != "ring")
    assert rings == 1


@settings(max_examples=300, deadline=None)
@given(st.integers(0, 23), st.integers(0, 59), st.integers(0, 60),
       st.datetimes(min_value=datetime(2026, 1, 1), max_value=datetime(2027, 12, 31)))
def test_state_is_always_well_formed(hh, mm, glow, naive_now):
    a = Alarm(time=f"{hh:02d}:{mm:02d}", days=["mon", "wed", "sat"], glow_minutes=glow)
    s = alarm.state(a, naive_now.replace(tzinfo=timezone.utc), TZ)
    assert s["mode"] in ("night", "glow", "ring")
    assert 0.0 <= s["progress"] <= 1.0
    if s["mode"] == "ring":
        assert s["progress"] == 1.0
    if s["next"]:
        assert datetime.fromisoformat(s["next"]) > naive_now.replace(tzinfo=timezone.utc)


@settings(max_examples=150, deadline=None)
@given(st.integers(0, 23), st.integers(0, 59), st.integers(1, 30),
       st.dates(min_value=datetime(2026, 1, 1).date(), max_value=datetime(2027, 12, 31).date()))
def test_glow_progress_rises_then_rings(hh, mm, glow, d):
    """Every real minute of the glow, the light only gets brighter, and the ring follows. DST days included."""
    a = Alarm(time=f"{hh:02d}:{mm:02d}", days=alarm.DAYS, glow_minutes=glow)
    ring_at = alarm.occurrence(a, d, TZ)                         # the real moment, in UTC
    seq = [alarm.state(a, ring_at - timedelta(minutes=glow - i), TZ) for i in range(glow + 1)]
    progress = [s["progress"] for s in seq[:-1]]
    assert all(s["mode"] == "glow" for s in seq[:-1]), [s["mode"] for s in seq]
    assert progress == sorted(progress) and progress[0] == 0.0
    assert seq[-1]["mode"] == "ring"


@pytest.mark.parametrize("d", [datetime(2026, 3, 8).date(), datetime(2026, 11, 1).date()])
def test_glow_is_ten_real_minutes_on_dst_days(d):
    """03:05 the morning clocks spring forward: the glow still starts 10 real minutes before, at 01:55 CST."""
    a = Alarm(time="03:05", days=alarm.DAYS, glow_minutes=10)
    t = alarm.occurrence(a, d, TZ)
    assert alarm.state(a, t - timedelta(minutes=10, seconds=1), TZ)["mode"] == "night"
    assert alarm.state(a, t - timedelta(minutes=10), TZ)["mode"] == "glow"


# ---------- several alarms (up to five, each on or off) ----------

def test_with_no_alarms_its_always_night():
    out = alarm.combined([], at(*MON, 7, 0), TZ)
    assert out["mode"] == "night" and out["next"] is None and out["alarm"] is None and out["slots"] == []


def test_the_next_alarm_is_the_soonest_of_them_all():
    school = Alarm(id=1, time="06:45", days=WEEKDAYS)
    weekend = Alarm(id=2, time="09:00", days=["sat", "sun"])
    late = Alarm(id=4, time="05:00", days=["tue"], enabled=False)
    out = alarm.combined([weekend, school, late], at(*MON, 0, 30), TZ)
    assert out["mode"] == "night" and out["id"] == 1 and out["alarm"] == "06:45"
    assert out["next"] == at(*MON, 6, 45).isoformat()
    assert out["slots"] == [{"id": 2, "next": at(2026, 12, 5, 9, 0).isoformat()}, {"id": 1, "next": at(*MON, 6, 45).isoformat()},
                            {"id": 4, "next": None}]


def test_a_ringing_alarm_beats_a_glowing_one_and_each_brings_its_sound():
    first = Alarm(id=1, time="06:45", days=WEEKDAYS, sound="beeper")
    second = Alarm(id=2, time="06:50", days=WEEKDAYS, glow_minutes=10, sound="birds")
    out = alarm.combined([second, first], at(*MON, 6, 46), TZ)
    assert out["mode"] == "ring" and out["id"] == 1 and out["sound"] == "beeper"
    out = alarm.combined([second, first], at(*MON, 6, 46), TZ, silenced={1: "2026-11-30"})
    assert out["mode"] == "glow" and out["id"] == 2 and out["sound"] == "birds" and out["date"] == "2026-11-30"


def test_two_glowing_the_sooner_shows():
    a = Alarm(id=1, time="06:50", days=WEEKDAYS, glow_minutes=30)
    b = Alarm(id=2, time="06:40", days=WEEKDAYS, glow_minutes=10)
    assert alarm.combined([a, b], at(*MON, 6, 35), TZ)["id"] == 2


def test_an_alarm_that_never_rings_again_doesnt_hide_the_next():
    off = Alarm(id=1, time="06:00", days=[])
    on = Alarm(id=2, time="07:00", days=WEEKDAYS)
    out = alarm.combined([off, on], at(*MON, 5, 0), TZ)
    assert out["id"] == 2 and out["next"] == at(*MON, 7, 0).isoformat()


def test_with_no_alarms_the_whole_answer():
    assert alarm.combined([], at(*MON, 7, 0), TZ) == {"alarm": None, "next": None, "glow_minutes": 0, "sound": "chimes",
                                                     "date": None, "id": None, "mode": "night", "progress": 0.0, "slots": [],
                                                     "wakes": None}


def test_the_soonest_next_is_by_the_clock_not_by_how_it_reads():
    """The night the clocks go back: each alarm rings the first time its hour comes round, and the soonest shows."""
    first = Alarm(id=1, time="01:30", days=["sun"])
    second = Alarm(id=2, time="01:15", days=["sun"])
    sat = at(2026, 10, 31, 23, 0)
    sat_ = alarm.combined([second], sat, TZ)["next"]
    assert sat_ == "2026-11-01T01:15:00-05:00"                         # 1:15 the first time, as alarms do
    a = alarm.combined([first, second], sat, TZ)
    assert a["next"] == "2026-11-01T01:15:00-05:00" and a["id"] == 2


def test_a_ring_lasts_thirty_minutes_by_default():
    a = Alarm(id=1, time="06:45", days=WEEKDAYS)
    assert alarm.combined([a], at(*MON, 7, 14, 59), TZ)["mode"] == "ring"
    assert alarm.combined([a], at(*MON, 7, 15), TZ)["mode"] == "night"


def test_while_one_rings_the_next_is_the_soonest_still_to_come():
    """The home screen's ALARM button: during a ring it shows what's coming next, not next week's same alarm."""
    ringing = Alarm(id=1, time="06:45", days=["mon"])
    later = Alarm(id=2, time="08:00", days=WEEKDAYS)
    out = alarm.combined([ringing, later], at(*MON, 6, 50), TZ)
    assert out["mode"] == "ring" and out["id"] == 1 and out["next"] == at(*MON, 8, 0).isoformat()


def test_wakes_is_when_the_first_glow_starts():
    """A 7:00 alarm with a 5-minute glow and a 7:10 one with a 30-minute glow: the second starts glowing first."""
    a = Alarm(id=1, time="07:00", days=WEEKDAYS, glow_minutes=5)
    b = Alarm(id=2, time="07:10", days=WEEKDAYS, glow_minutes=30)
    out = alarm.combined([a, b], at(*MON, 3, 0), TZ)
    assert out["mode"] == "night" and out["wakes"] == at(*MON, 6, 40).isoformat() and out["id"] == 1
    no_glow = Alarm(id=3, time="06:00", days=WEEKDAYS, glow_minutes=0)
    assert alarm.combined([no_glow], at(*MON, 3, 0), TZ)["wakes"] == at(*MON, 6, 0).isoformat()   # straight to the ring
    assert alarm.combined([Alarm(enabled=False)], at(*MON, 3, 0), TZ)["wakes"] is None
