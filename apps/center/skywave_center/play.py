"""What the touchscreen asks about levels, stars, the logbook and the grown-up screens.

progress.py does the working out; the mission modules know how to check their own tasks (m01_levels.py);
this module joins them up for the server. Everything a kid does here is added to the event log.
"""
from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import feeds, progress, setup
from .missions import MANIFESTS, m01_levels
from .missions.m01_sky import place

TASKS = {1: m01_levels.TASKS}
FORMS = {1: m01_levels.FORMS}
SAW = m01_levels.SAW
EXPORT_NAME = re.compile(r"^skywave-logbook-(\d{4}-\d{2}-\d{2})(?:-(\d+))?\.json$")


def export_order(f: Path) -> tuple[str, int]:
    """Newest last: by date, then by the number a second export the same day gets (-2, -3...)."""
    m = EXPORT_NAME.match(f.name)
    return m.group(1), int(m.group(2) or 1)

_state: dict = {"log": None, "kit": None, "online": set(), "cache": {}, "guard": None}
_lock = threading.Lock()


def log() -> progress.Log:
    with _lock:
        if _state["log"] is None:
            _state["log"] = progress.default_log(feeds.demo())
        return _state["log"]


def guard() -> setup.PinGuard:
    with _lock:
        if _state["guard"] is None:
            _state["guard"] = setup.PinGuard(None if feeds.demo() else progress.DATA_DIR / "pin-guard.json")
        return _state["guard"]


def wall() -> datetime:
    """Real time, for waits a person sits through (the PIN guard). The demo freezes the sky's clock, not this one."""
    return datetime.now(timezone.utc)


def kit() -> dict:
    with _lock:
        if _state["kit"] is None:
            _state["kit"] = progress.load_kit()
        return _state["kit"]


def reset() -> None:
    """Demo and tests: forget everything (the log is in memory in demo mode)."""
    with _lock:
        _state.update(log=None, online=set(), cache={}, guard=None)


def unlocked() -> list[int]:
    return sorted(m["mission"] for m in MANIFESTS)


_online_lock = threading.Lock()


def note_online(now: datetime, s) -> None:
    """The station's "days online": one catch per local day the app is running."""
    day = now.astimezone(place(s).zone).date().isoformat() if s.lat is not None else now.date().isoformat()
    if day in _state["online"]:
        return
    with _online_lock:                          # two screens asking at once write it once
        if day not in _state["online"] and day not in progress.catches(log().events(), "days-online"):
            log().add("catch", now, counter="days-online", key=day)
        _state["online"].add(day)              # only once it's in: a busy database means trying again next time


def state(s, now: datetime, light: bool = False) -> dict:
    return progress.full_state(kit(), TASKS, log().events(), s, now, unlocked(), light=light)


def reminder(events: list[dict], now: datetime, s) -> dict | None:
    """A planned space station pass that starts within 3 minutes."""
    for e in events:
        if e["kind"] != "plan":
            continue
        start = datetime.fromisoformat(e["key"])          # sane() made sure it parses
        if timedelta(0) <= start - now <= timedelta(minutes=3):
            return {"at": e["key"], "say": f"Space station in {max(1, round((start - now).total_seconds() / 60))} "
                                           f"minutes! Get to your window."}
    return None


def progress_screen(s, now: datetime) -> dict:
    """The whole picture for the screen. Worked out once a minute, or again as soon as something is logged."""
    events = log().events()
    key = (now.replace(second=0, microsecond=0).isoformat(), s.lat, s.lon, s.timezone, len(events),
           events[-1]["id"] if events else "")
    with _lock:
        hit = _state["cache"].get("progress")
    if hit and hit[0] == key:
        return hit[1]
    out = state(s, now) | {"news": progress.news(kit(), TASKS, events, s, now, unlocked()),
                           "reminder": reminder(progress.explorer_events(events), now, s), "angles": [a[0] for a in m01_levels.sky.ANGLES]}
    with _lock:
        _state["cache"]["progress"] = (key, out)
    return out


def _earned(before: dict, s, now) -> list[str]:
    """What this action just earned. The kid is right there, so it shows now (and only that is marked seen;
    anything else waiting stays in the news)."""
    after = progress.achievements(state(s, now, light=True))
    new = {k: v for k, v in after.items() if k not in before}
    hour = now.astimezone(place(s).zone).hour
    if new and 7 <= hour < 21:                      # at night it's shown, and told again in the morning report
        log().add("seen", now, ids=sorted(new))
    return list(new.values())


def log_form(s, now: datetime, body) -> tuple[int, dict]:
    if not isinstance(body, dict) or not isinstance(body.get("form"), str):
        return 400, {"error": "Send a form."}
    before = progress.achievements(state(s, now, light=True))
    events = progress.explorer_events(log().events())
    name = body["form"]
    if name == "why":
        levels = [lv for m in kit()["missions"].values() for lv in m["levels"]]
        out = m01_levels.why(events, log(), s, now, body, levels)
    else:
        fn = next((f[name] for f in FORMS.values() if name in f), None)
        if fn is None:
            return 404, {"error": "No such form."}
        out = fn(events, log(), s, now, body)
    return 200, out | {"earned": _earned(before, s, now)}


def saw(s, now: datetime, what) -> tuple[int, dict]:
    """The screen reports something it saw the kid do (the Sky Command tour)."""
    if what not in SAW:
        return 400, {"error": "Unknown."}
    before = progress.achievements(state(s, now, light=True))
    if not progress.saw(progress.explorer_events(log().events()), what):
        log().add("saw", now, what=what)
    return 200, {"ok": True, "earned": _earned(before, s, now)}


def device(now: datetime, what: str) -> None:
    """Something the server saw itself: the alarm saved, the alarm silenced."""
    if not progress.saw(progress.explorer_events(log().events()), what):
        log().add("saw", now, what=what)


def news_seen(now: datetime, body) -> tuple[int, dict]:
    """The screen showed these news items."""
    ids = body.get("ids") if isinstance(body, dict) else None
    if not (isinstance(ids, list) and 0 < len(ids) <= 50 and all(isinstance(i, str) and len(i) < 100 for i in ids)):
        return 400, {"error": "Say which news was shown."}
    log().add("seen", now, ids=ids)
    return 200, {"ok": True}


# ---------- grown-ups ----------

def usb_root() -> Path:
    return Path(os.environ.get("SKYWAVE_USB") or f"/media/{os.environ.get('USER', 'pi')}")


def sticks(write: bool = True) -> list[Path]:
    """Mounted USB sticks Command Center can write to (or, for a restore, read from: a locked stick is fine)."""
    root = usb_root()
    try:
        return sorted(p for p in root.iterdir() if p.is_dir() and os.access(p, os.W_OK if write else os.R_OK))
    except OSError:
        return []


def summary(s, now: datetime) -> dict:
    """One screen for a grown-up: what was done and learned, with how each task was checked."""
    st = state(s, now, light=True)
    concepts = kit()["concepts"]
    met = []
    for m in st["missions"]:
        src = kit()["missions"][m["mission"]]["levels"]
        for lv, data in zip(src, m["levels"]):
            if data["star"]:
                met += [concepts[c]["name"] for c in lv.get("introduce", []) if c in concepts]
    events = log().events()
    return {"missions": st["missions"], "ideas": met, "logbook": st["logbook"], "rank": st["rank"],
            "explorers": 1 + sum(e["kind"] == "explorer" for e in events), "sticks": [p.name for p in sticks()]}


def grownup(s, now: datetime, body) -> tuple[int, dict]:
    if not isinstance(body, dict):
        return 400, {"error": "Send JSON."}
    if not s.pin:                                           # set up before PINs existed, or the PIN was lost
        return 409, {"error": "There's no grown-up PIN yet. Choose one in setup.", "setup": True}
    if not guard().check(s.pin, body.get("pin"), wall()):
        return 403, {"error": guard().refused(wall())}
    do = body.get("do")
    if do == "summary":
        return 200, summary(s, now)
    if do == "settings":
        return 200, setup.form(s)
    if do == "mark":
        ids = {t["id"] for m in kit()["missions"].values() for lv in m["levels"] for t in lv["tasks"]}
        if body.get("task") not in ids:
            return 400, {"error": "No such task."}
        log().add("mark", now, task=body["task"])
        return 200, {"ok": True, "say": "Marked done."}
    if do == "new-explorer":
        log().add("explorer", now)
        return 200, {"ok": True, "say": "A new explorer starts fresh. Earlier catches stay as house records."}
    if do == "export":
        return export(now, s)
    if do == "restore":
        return restore(now, body.get("file"))
    return 400, {"error": "Unknown."}


def export(now: datetime, s) -> tuple[int, dict]:
    found = sticks()
    if not found:
        return 400, {"error": "Plug in a USB stick, then try again."}
    day = now.astimezone(place(s).zone).date().isoformat()          # the family's date, not the UTC one
    stick = found[0]
    name, n = f"skywave-logbook-{day}.json", 1
    while os.path.lexists(stick / name):                         # a link counts as taken, even a broken one
        n += 1
        name = f"skywave-logbook-{day}-{n}.json"
    data = json.dumps({"skywave_logbook": 1, "exported": now.isoformat(timespec="seconds"), "events": log().everything()})
    try:
        # a new file only (never over another, never through a link), and on the stick before we say so
        fd = os.open(stick / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o644)
        with os.fdopen(fd, "w") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
    except OSError:
        return 400, {"error": f"Couldn't write to {stick.name}. Is it full or locked?"}
    return 200, {"ok": True, "say": f"Saved {name} to {stick.name}. You can unplug it now."}


def read_backup(f: Path) -> list[dict] | None:
    try:
        data = json.loads(f.read_text())
        events = data["events"] if data.get("skywave_logbook") == 1 and isinstance(data.get("events"), list) else None
    except (OSError, ValueError, AttributeError, KeyError):
        return None
    return [e for e in events if progress.storable(e)] if events is not None else None


def restore(now: datetime, confirm=None) -> tuple[int, dict]:
    """Two steps: first say which backup would be used (the newest that reads), then use it when the grown-up
    confirms that same file. Restoring adds what's missing; it never removes anything."""
    found = sorted((f for st in sticks(write=False) for f in st.iterdir() if f.is_file() and EXPORT_NAME.match(f.name)), key=export_order)
    if not found:
        return 400, {"error": "No Skywave logbook on the USB stick."}
    for f in reversed(found):                       # a cut-short newest backup: fall back to the one before
        incoming = read_backup(f)
        if incoming is not None:
            break
    else:
        return 400, {"error": f"{found[-1].name} isn't a Skywave logbook."}
    if confirm != f.name:
        return 200, {"ok": True, "confirm": f.name,
                     "say": f"Restore from {f.name}? It adds anything missing; nothing is removed. Tap again to restore."}
    added = log().merge_in(incoming)
    return 200, {"ok": True, "say": f"Restored from {f.name}: {added} new entries."}
