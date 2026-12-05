"""The alarm: any wake-up time the family picks, like any alarm clock.

Ten minutes before (glow_minutes), the screen starts a sunrise glow and the chosen sound (chimes, birdsong, a
beeper or Morse code), very quietly and now and then, coming louder and more often as the glow brightens.
At the set time the sound plays until it is silenced, or for 30 minutes (ring_minutes) if nobody is
there to silence it. It does not follow the real sunrise.

Each alarm is a real moment in time ("Monday's 06:45"), worked out in UTC, so it behaves around midnight
and on daylight-saving days: a glow can start the evening before a 00:05 alarm, a ring that starts at 23:50
keeps going past midnight, an alarm in the hour skipped in spring rings at the same moment an hour later
on the clock, and an alarm in the hour repeated in autumn rings once, the first time.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def occurrence(alarm, day: date, tz: str) -> datetime | None:
    """The moment (UTC) of the alarm set for this local date, or None if it's off that day."""
    if not alarm.enabled or DAYS[day.weekday()] not in alarm.days:
        return None
    hh, mm = map(int, alarm.time.split(":"))
    # fold=0: an ambiguous autumn time means the first one; a skipped spring time lands an hour later.
    return datetime(day.year, day.month, day.day, hh, mm, tzinfo=ZoneInfo(tz)).astimezone(timezone.utc)


def next_alarm(alarm, now: datetime, tz: str, silenced: str | None = None) -> datetime | None:
    if not alarm.enabled or not alarm.days:
        return None
    zone, now_u = ZoneInfo(tz), now.astimezone(timezone.utc)
    today = now.astimezone(zone).date()
    for i in range(9):
        day = today + timedelta(days=i)
        t = occurrence(alarm, day, tz)
        if t and t > now_u and silenced != day.isoformat():
            return t.astimezone(zone)
    return None


def state(alarm, now: datetime, tz: str, ring_minutes: int = 30, silenced: str | None = None) -> dict:
    """night, glow (with progress 0 to 1), or ring. The screen asks every few seconds.

    `silenced` is the local date of the alarm that was silenced; `date` in the answer says which alarm
    a glow or ring belongs to, so silencing a 23:50 alarm at 00:05 silences the right one.
    """
    zone, now_u = ZoneInfo(tz), now.astimezone(timezone.utc)
    nxt = next_alarm(alarm, now, tz, silenced)
    out = {"alarm": alarm.time, "next": nxt.isoformat() if nxt else None, "glow_minutes": alarm.glow_minutes,
           "sound": alarm.sound, "date": None}
    today = now_u.astimezone(zone).date()
    for day in (today - timedelta(days=1), today, today + timedelta(days=1)):
        t = occurrence(alarm, day, tz)
        if t is None or silenced == day.isoformat():
            continue
        glow_start = t - timedelta(minutes=alarm.glow_minutes)
        if glow_start <= now_u < t:
            return out | {"mode": "glow", "progress": round((now_u - glow_start) / (t - glow_start), 3), "date": day.isoformat()}
        if t <= now_u < t + timedelta(minutes=ring_minutes):
            return out | {"mode": "ring", "progress": 1.0, "date": day.isoformat()}
    return out | {"mode": "night", "progress": 0.0}


RANK = {"ring": 0, "glow": 1, "night": 2}


def combined(alarms: list, now: datetime, tz: str, ring_minutes: int = 30, silenced: dict | None = None) -> dict:
    """All the alarms at once (up to five, each on or off). The screen shows one: a ringing alarm before a
    glowing one, the earliest first; at night, the next one to ring. `silenced` maps an alarm's id to the local
    date it was silenced on. `slots` gives each alarm's next ring, for the alarm screen's bar; `wakes` is when the
    next glow (or ring, with no glow) starts, so the screen can look again right then instead of every few seconds."""
    silenced = silenced or {}
    states = [(a, state(a, now, tz, ring_minutes, silenced.get(a.id))) for a in alarms]
    slots = [{"id": a.id, "next": st["next"]} for a, st in states]
    starts = [datetime.fromisoformat(st["next"]) - timedelta(minutes=a.glow_minutes) for a, st in states if st["next"]]
    wakes = min(starts).isoformat() if starts else None    # when the screen next has something to do: a glow, or a ring
    if not states:
        return {"alarm": None, "next": None, "glow_minutes": 0, "sound": "chimes", "date": None, "id": None,
                "mode": "night", "progress": 0.0, "slots": [], "wakes": None}

    def when(pair):
        a, st = pair
        if st["mode"] == "night":           # the next one to ring; one that never rings again goes last
            return (2, datetime.fromisoformat(st["next"]) if st["next"] else datetime.max.replace(tzinfo=timezone.utc))
        return (RANK[st["mode"]], occurrence(a, date.fromisoformat(st["date"]), tz))
    a, st = min(states, key=when)
    return st | {"id": a.id, "slots": slots, "wakes": wakes, "next": min((s["next"] for s in slots if s["next"]), key=datetime.fromisoformat, default=None)}
