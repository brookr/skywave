"""Gear up: turns the hourly forecast at the times the kid is outside into what to put on.

Thresholds are in feels-like °F. "runs cold" shifts them 5 degrees warmer, "runs warm" 5 colder.
Layers: under 20 snow pants too, under 35 winter coat, hat and gloves, under 50 warm jacket, under 62 hoodie,
else t-shirt. 40% chance of rain or more adds a raincoat (snow boots if it's snow). 80°F or more and
sunny adds a sun hat.
Mission 3's backyard sensor, when built, replaces the forecast temperature for the next hour.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta


def feels_like(temp_f: float, wind: str) -> float:
    m = re.findall(r"\d+", wind or "")
    mph = max(map(int, m)) if m else 0
    if temp_f <= 50 and mph > 3:            # NWS: the formula holds at or below 50°F with wind above 3 mph
        return round(35.74 + 0.6215 * temp_f - 35.75 * mph ** 0.16 + 0.4275 * temp_f * mph ** 0.16)
    return temp_f


def _at(hours: list[dict], when: datetime) -> dict | None:
    """The forecast hour that covers this moment, or None if the forecast doesn't reach it (old or not yet out)."""
    best, best_t = None, None
    for h in hours:
        try:
            t = datetime.fromisoformat(h["start"])
            end = datetime.fromisoformat(h["end"]) if h.get("end") else t + timedelta(hours=1)
        except (KeyError, TypeError, ValueError):
            continue                                    # one malformed hour never hides the others
        if t <= when < end and (best_t is None or t > best_t):
            best, best_t = h, t
    return best


def gear_up(hours: list[dict], outside: list[datetime], runs: str = "normal", day: str = "today") -> dict:
    shift = {"cold": 5, "warm": -5}.get(runs, 0)
    picks = [(t, h) for t in outside if (h := _at(hours, t))]
    if not picks:
        return {"items": [], "headline": "No forecast yet", "detail": ""}
    feels = [(t, feels_like(h["temp_f"], h["wind"]) - shift, h) for t, h in picks]
    coldest_t, coldest, _ = min(feels, key=lambda x: x[1])
    warmest = max(f for _, f, _ in feels)
    items = []
    if coldest < 20:
        items += ["winter coat", "hat", "gloves", "snow pants"]
    elif coldest < 35:
        items += ["winter coat", "hat", "gloves"]
    elif coldest < 50:
        items += ["warm jacket"]
    elif coldest < 62:
        items += ["hoodie"]
    else:
        items += ["t-shirt"]
    wet = [(t, h) for t, h in picks if h["rain_chance"] >= 40]
    snowy = [w for w in wet if "snow" in w[1]["sky"].lower()]
    if snowy:
        items += ["snow boots"]
    elif wet:
        items += ["raincoat"]
    if warmest >= 80 and any("sunny" in h["sky"].lower() for _, h in picks):
        items += ["sun hat"]
    first = coldest_t.strftime("%-I:%M %p").replace(":00", "")
    detail = f"Feels like {round(coldest + shift)}°F at {first}."
    if wet:
        when = wet[0][0].strftime("%-I:%M %p").replace(":00", "")
        detail += f" {'Snow' if snowy else 'Rain'} likely around {when}."
    icon = "snow" if snowy else "rain" if wet else "coat" if coldest < 35 else "jacket" if coldest < 62 else "tshirt"
    return {"items": items, "icon": icon, "headline": "Gear up: " + _join(items), "detail": detail, "chip": f"{items[0]} {day}".upper()}


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]
