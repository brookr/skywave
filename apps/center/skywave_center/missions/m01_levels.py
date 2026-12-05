"""Mission 1's levels: how Command Center checks each task. The tasks' words are in kit/missions/01-sky-command.yaml.

Checked tasks ask about something only looking can tell you, and the answer is worked out from the real sky at the
moment the kid says they looked: which way they faced and how high they pointed at the moon or a planet, or where
the space station disappeared and whether it faded into Earth's shadow first. A sighting can be logged up to 18
hours later (last night, this morning), so nobody has to carry the screen outside.

So that guessing doesn't pay: two tries a night for each counter (counted by when the kid logs, not the time they
pick), no answer shown after a miss, both direction and height must be right, and next-chance hints only say the
part of the day.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from .. import feeds, sky
from ..progress import Task, catches, saw
from .m01_sky import _safe, place

LOOKBACK_MINUTES = 18 * 60
TRIES = 2                      # tries a night for the moon, and for planets
SAME_LOOK_HOURS = 6            # two moon logs this close together are one look, whatever night they fall in
DARK_ENOUGH = -3               # the sun this far below the horizon, or it's too bright to find a planet
SAW = {"apod", "calendar"}     # what the screen may report seeing on its own (the Sky Command tour)
PLANET_NAMES = [label for label, _ in sky.PLANETS]
WORDS = {"N": "north", "NE": "north-east", "E": "east", "SE": "south-east", "S": "south", "SW": "south-west",
         "W": "west", "NW": "north-west"}


def when_text(t: datetime, zone) -> str:
    local = t.astimezone(zone)
    return f"{local:%a} {local.hour % 12 or 12}:{local.minute:02d} {'AM' if local.hour < 12 else 'PM'}"


def time_text(t: datetime, zone) -> str:
    local = t.astimezone(zone)
    return f"{local.hour % 12 or 12}:{local.minute:02d} {'AM' if local.hour < 12 else 'PM'}"


def part_of_day(t: datetime, zone) -> str:
    """"Sun morning": enough to plan by, not a time to copy into the answer."""
    local = t.astimezone(zone)
    part = "morning" if local.hour < 12 else "afternoon" if local.hour < 17 else "evening"
    return f"{local:%a} {part}"


def night_of(t: datetime, zone) -> str:
    """A night belongs to the evening it started: a 6 AM moon on the 29th is the night of the 28th."""
    return (t.astimezone(zone) - timedelta(hours=12)).date().isoformat()


def tries(events, task: str, key: str) -> list[dict]:
    return [e for e in events if e["kind"] == "try" and e.get("task") == task and e.get("key") == key]


def looked_at(body: dict, now: datetime) -> datetime | None:
    m = body.get("minutes_ago", 0)
    if not isinstance(m, int) or isinstance(m, bool) or not 0 <= m <= LOOKBACK_MINUTES:
        return None
    return now - timedelta(minutes=m)


def angle_choice(body: dict) -> int | None:
    a = body.get("angle")
    return a if isinstance(a, int) and not isinstance(a, bool) and 0 <= a < len(sky.ANGLES) else None


def near(a: str, b: str) -> bool:
    """Compass points within one step of each other: NW counts for N or W."""
    i, j = sky.COMPASS.index(a), sky.COMPASS.index(b)
    return min((i - j) % 8, (j - i) % 8) <= 1


def _pointing(events, log, s, now, body, *, task, counter, body_name, key, already, same_look=None):
    """The shared check for "when did you look, which way did you face, how did you point": moon and planets."""
    p = place(s)
    t, angle, facing = looked_at(body, now), angle_choice(body), body.get("facing")
    if t is None or angle is None or facing not in sky.COMPASS:
        return {"ok": False, "say": "Pick when you looked, which way you faced, and how you pointed."}
    if key in catches(events, counter) or (same_look and same_look(t)):
        return {"ok": True, "counted": False, "say": already}
    tonight = f"{counter}:{night_of(now, p.zone)}"
    used = tries(events, task, tonight)
    if len(used) >= TRIES:
        return {"ok": False, "final": True, "say": "That's your two tries for tonight. Look again another night!"}
    where = sky.position(body_name, t, p)
    dark = body_name == "moon" or sky.position("sun", t, p)["altitude"] <= DARK_ENOUGH
    good = where["altitude"] >= 0 and dark and sky.angle_matches(angle, where["altitude"]) and near(facing, where["direction"])
    log.add("try", now, task=task, key=tonight, ok=good)
    if good:
        log.add("catch", now, counter=counter, key=key, task=task, at=t.isoformat(timespec="minutes"))
        seen = f"At {time_text(t, p.zone)} " + ("the moon" if body_name == "moon" else body_name)
        return {"ok": True, "counted": True,
                "say": f"Yes! {seen} was {sky.ANGLES[sky.angle_for(where['altitude'])][0]} "
                       f"(about {round(where['altitude'])} degrees), in the {WORDS[where['direction']]}."}
    if not dark:
        why = "The sky was still too bright then to find a planet. "
    elif where["altitude"] < 0:
        why = "At that time it was below the horizon. Check the time you looked. "
    else:
        why = "Not quite. "
    if len(used) + 1 >= TRIES:
        return {"ok": False, "final": True, "say": why + "That's your two tries for tonight. Look again another night!"}
    return {"ok": False, "say": why + "Look again, then try once more."}


# ---------- logging forms ----------

def moonspot(events, log, s, now, body):
    t = looked_at(body, now)
    if t is not None and not sky.moon_findable(t):
        return {"ok": False, "say": "It's too close to new moon to see the moon. Try again in a few days."}
    p = place(s)

    def same_look(t):                      # 11:55 AM and 12:05 PM are one look, though noon splits the nights
        return any(abs(datetime.fromisoformat(e["at"]) - t) < timedelta(hours=SAME_LOOK_HOURS)
                   for e in events if e["kind"] == "catch" and e.get("counter") == "moonspotting" and e.get("at"))
    key = night_of(t, p.zone) if t else ""
    return _pointing(events, log, s, now, body, task="m01-l2-moon", counter="moonspotting", body_name="moon",
                     key=key, same_look=same_look, already="That one's already in your logbook. Come back another night!")


def planet(events, log, s, now, body):
    name = body.get("planet")
    if name not in PLANET_NAMES:
        return {"ok": False, "say": "Pick which planet you found."}
    return _pointing(events, log, s, now, body, task="m01-l2-planet", counter="planets-seen", body_name=name,
                     key=name, already=f"{name} is already in your logbook. Can you find a different planet?")


def recent_passes(s, now: datetime) -> list[dict]:
    """Passes that started in the last 36 hours: the ones a kid can log."""
    tle = _safe(feeds.iss_tle, None)
    if not tle:
        return []
    passes = _safe(lambda: sky.iss_passes(now - timedelta(hours=36), place(s), tle, days=1.5), [])
    return [x for x in passes if datetime.fromisoformat(x["start"]) <= now]


def upcoming_passes(s, now: datetime) -> list[dict]:
    tle = _safe(feeds.iss_tle, None)
    return _safe(lambda: sky.iss_passes(now, place(s), tle), []) if tle else []


def same_pass(a, b, minutes: int = 10) -> bool:
    try:
        return abs(datetime.fromisoformat(a) - datetime.fromisoformat(b)) <= timedelta(minutes=minutes)
    except (TypeError, ValueError):                 # not a time (or one without a zone): not the same pass
        return False


def pass_label(x: dict, zone) -> str:
    return f"{when_text(datetime.fromisoformat(x['start']), zone)}, from the {WORDS[x['from']]}, {x['brightness']}"


def station(events, log, s, now, body):
    """Two questions only watching answers: which way it was going when it disappeared (the screen only shows
    where a pass starts), and whether it faded out mid-sky. Both must be right."""
    fades, gone = body.get("fades"), body.get("to")
    if not isinstance(fades, bool) or gone not in sky.COMPASS:
        return {"ok": False, "say": "Pick where it disappeared, and whether it faded out or reached the horizon."}
    x = next((x for x in recent_passes(s, now) if x["start"] == body.get("pass")), None)
    if x is None:
        return {"ok": False, "say": "Pick the pass you saw from the list."}
    # a pass's listed start can move a few minutes (fresh orbit data, or the 36-hour window sliding into it),
    # so anything within 10 minutes is the same pass
    if any(same_pass(k, x["start"]) for k in catches(events, "station-sightings")):
        return {"ok": True, "counted": False, "say": "That pass is already in your logbook."}
    if any(same_pass(e.get("key"), x["start"]) for e in events if e["kind"] == "try" and e.get("task") == "m01-l2-station"):
        return {"ok": False, "final": True, "say": "You already answered for that pass. Catch the next one!"}
    good = fades == x["fades"] and near(gone, x["to"])
    log.add("try", now, task="m01-l2-station", key=x["start"], ok=good)
    what = ("faded out in the " + WORDS[x["to"]] + " as it went into Earth's shadow" if x["fades"]
            else "stayed bright all the way to the horizon in the " + WORDS[x["to"]])
    if good:
        log.add("catch", now, counter="station-sightings", key=x["start"], task="m01-l2-station")
        return {"ok": True, "counted": True, "say": f"Logged! It {what}."}
    return {"ok": False, "final": True, "say": f"Not this time: it {what}. Watch the very end of the next one."}


def why(events, log, s, now, body, levels):
    task = next((t for lv in levels for t in lv["tasks"] if t["id"] == body.get("task") and t.get("why")), None)
    choice = body.get("choice")
    if task is None or not isinstance(choice, int) or isinstance(choice, bool) or not 0 <= choice < len(task["why"]["choices"]):
        return {"ok": False, "say": "Pick an answer."}
    # one answer a night: a wrong answer still teaches (it shows why), and the kid can answer again tomorrow
    night = night_of(now, place(s).zone)
    if any(e["kind"] == "why" and e.get("task") == task["id"] and e.get("key") == night for e in events):
        return {"ok": False, "final": True, "say": "You've answered tonight. Think it over, and try again tomorrow."}
    good = choice == task["why"]["answer"]
    log.add("why", now, task=task["id"], key=night, ok=good)
    because = " ".join(task["why"]["because"].split())
    return {"ok": good, "final": not good, "say": ("Yes! " if good else "Not quite. Tomorrow you can answer again. ") + because}


def predict_target(now: datetime, zone) -> tuple[date, date]:
    """The next full moon and the one after it, as local dates."""
    fulls = sky.full_moons(now, now + timedelta(days=75))
    return tuple(f.astimezone(zone).date() for f in fulls[:2])


def predict(events, log, s, now, body):
    p = place(s)
    try:
        guess = date.fromisoformat(str(body.get("date")))
    except ValueError:
        return {"ok": False, "say": "Pick a date."}
    _, target = predict_target(now, p.zone)
    key = target.isoformat()
    if any(e["kind"] == "predict" and e.get("key") == key for e in events):
        return {"ok": False, "final": True, "say": "You already predicted this one. Try again after the next full moon."}
    good = abs((guess - target).days) <= 1
    log.add("predict", now, task="m01-l3-full-moon", key=key, guess=guess.isoformat(), ok=good)
    nice = f"{target:%a} {target:%b} {target.day}"
    if good:
        return {"ok": True, "say": f"Spot on! The full moon after next is {nice}. You predicted the sky."}
    return {"ok": False, "final": True,
            "say": f"Not quite: it's {nice}. Next time, start from the next full moon and count about 29 and a half days."}


def plan(events, log, s, now, body):
    x = next((x for x in upcoming_passes(s, now) if x["start"] == body.get("pass")), None)
    if x is None or datetime.fromisoformat(x["start"]) <= now:
        return {"ok": False, "say": "Pick a pass that hasn't happened yet."}
    log.add("plan", now, task="m01-l3-plan-pass", key=x["start"])
    return {"ok": True, "say": f"Reminder set for {pass_label(x, place(s).zone)}. Command Center will chime 2 minutes before."}


def peak_now(s, now: datetime) -> dict | None:
    """A shower whose peak night is tonight, last night or tomorrow night."""
    today = now.astimezone(place(s).zone).date()
    return next((m for m in sky.meteor_showers(now, place(s)) if abs((date.fromisoformat(m["peak"]) - today).days) <= 1), None)


def launch_just_now(now: datetime) -> dict | None:
    """A rocket that lifted off in the last 3 hours."""
    for l in _safe(feeds.launches, []):
        try:
            t = datetime.fromisoformat(str(l["net"]).replace("Z", "+00:00"))
        except (TypeError, ValueError, KeyError):
            continue
        if timedelta(0) <= now - t <= timedelta(hours=3):
            return l
    return None


def meteors(events, log, s, now, body):
    n = body.get("count")
    if not isinstance(n, int) or isinstance(n, bool) or not 0 <= n <= 500:
        return {"ok": False, "say": "How many shooting stars did you count?"}
    shower = peak_now(s, now)
    if shower is None:
        nxt = next(iter(sky.meteor_showers(now, place(s))), None)
        later = f" Next peak: the {nxt['name']}, {date.fromisoformat(nxt['peak']):%b} {date.fromisoformat(nxt['peak']).day}." if nxt else ""
        return {"ok": False, "say": "Shooting star counts are for a shower's peak night." + later}
    log.add("honor", now, task="m01-l3-meteors", shower=shower["name"], count=n)
    return {"ok": True, "say": f"Logged {n} shooting stars for the {shower['name']}!"}


def rocket(events, log, s, now, body):
    l = launch_just_now(now)
    if l is None:
        return {"ok": False, "say": "Rocket logs open for 3 hours after liftoff."}
    log.add("honor", now, task="m01-l3-meteors", rocket=str(l.get("name", "")))
    return {"ok": True, "say": f"Logged: you watched {l.get('name', 'a launch')} live!"}


FORMS = {"moonspot": moonspot, "planet": planet, "station": station, "predict": predict, "plan": plan,
         "meteors": meteors, "rocket": rocket}


# ---------- next chances ----------

def moon_chance(s, now):
    p = place(s)
    t = sky.next_up("moon", now, p)
    if t is None:
        return "The moon isn't up while you're awake for the next 3 days. Check back soon."
    if t <= now + timedelta(minutes=15):
        return "The moon is up now. Go find it!"
    return f"Next chance: {part_of_day(t, p.zone)}."


def planet_chance(s, now):
    up = sky.planets_tonight(now, place(s))
    if not up:
        return "No bright planets in tonight's dark sky. Check again tomorrow."
    x = up[0]
    return f"Tonight: {x['name']}, look {WORDS[x['direction']]}, from {time_text(datetime.fromisoformat(x['from']), place(s).zone)}."


def station_chance(s, now):
    nxt = upcoming_passes(s, now)
    if not nxt:
        return "No passes you can see in the next 5 days (as far ahead as the orbit data goes). Check back."
    return f"Next pass: {pass_label(nxt[0], place(s).zone)}."


def meteor_chance(s, now):
    up = peak_now(s, now)
    if up:
        return f"Tonight is the {up['name']} peak ({up['rating']})."
    nxt = next(iter(sky.meteor_showers(now, place(s))), None)
    if nxt is None:
        return "No shower peaks in the next 60 days. Watch a rocket launch live instead."
    d = date.fromisoformat(nxt["peak"])
    return f"Next peak: the {nxt['name']}, {d:%a} {d:%b} {d.day} (moon: {nxt['rating']})."


# ---------- the tasks ----------

def why_answered(ev, s):
    return any(e["kind"] == "why" and e.get("task") == "m01-l2-moon" and e.get("ok") for e in ev)


def planned_and_seen(ev, s):
    """A pass the kid picked before it happened, then saw and logged (the same pass: within 10 minutes)."""
    seen = catches(ev, "station-sightings")
    for e in ev:
        if e["kind"] == "plan":                         # sane() made sure a plan's key is a real time
            at = datetime.fromisoformat(e["key"])
            if datetime.fromisoformat(e["t"]) < at and any(same_pass(k, e["key"]) for k in seen):
                return True
    return False


def pass_lists(ev, s, now):
    z = place(s).zone
    planned = {e.get("key") for e in ev if e["kind"] == "plan"}
    return {"recent": [{"start": x["start"], "label": pass_label(x, z)} for x in recent_passes(s, now)],
            "upcoming": [{"start": x["start"], "label": pass_label(x, z), "planned": x["start"] in planned}
                         for x in upcoming_passes(s, now)]}


TASKS = {
    "m01-l1-setup": Task(done=lambda ev, s: s.lat is not None),
    "m01-l1-alarm": Task(done=lambda ev, s: saw(ev, "alarm-saved") and saw(ev, "alarm-silenced"),
                         progress=lambda ev, s: (saw(ev, "alarm-saved") + saw(ev, "alarm-silenced"), 2), panel="alarmBtn"),
    "m01-l1-tour": Task(done=lambda ev, s: saw(ev, "apod") and saw(ev, "calendar"),
                        progress=lambda ev, s: (saw(ev, "apod") + saw(ev, "calendar"), 2), panel="apod",
                        extra=lambda ev, s, now: {"panel": "moonRow"} if saw(ev, "apod") else {}),
    # the counts these need (3 nights, 1 planet, 1 pass) are `counter` and `target` in the mission's YAML
    "m01-l2-moon": Task(done=why_answered, panel="moonRow", form="moonspot", chance=moon_chance),
    "m01-l2-planet": Task(panel="skyList", form="planet", chance=planet_chance),
    "m01-l2-station": Task(panel="skyList", form="station", chance=station_chance, extra=pass_lists),
    "m01-l3-full-moon": Task(done=lambda ev, s: any(e["kind"] == "predict" and e.get("ok") for e in ev), panel="moonRow",
                             form="predict",
                             extra=lambda ev, s, now: {"next_full": predict_target(now, place(s).zone)[0].isoformat()}),
    "m01-l3-plan-pass": Task(done=planned_and_seen, panel="skyList", form="plan", chance=station_chance, extra=pass_lists),
    "m01-l3-meteors": Task(done=lambda ev, s: any(e["kind"] == "honor" and e.get("task") == "m01-l3-meteors" for e in ev),
                           panel="skyList", form="meteors", chance=meteor_chance),
}
