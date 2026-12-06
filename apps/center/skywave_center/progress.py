"""Levels, stars and the logbook, worked out from an event log kept on the device. See docs/progression.md.

Every catch, answer and "the screen saw it" goes into one append-only log (the events table in DATA_DIR/skywave.db,
store.py, readable by the Pi's user only). Stars, counts, milestones, records and news are worked out from it each time, never stored,
so a milestone changed in kit/logbook.yaml re-applies to everything already caught, and nothing can drift.

- A damaged entry is skipped; the rest still counts.
- Counts never go down: a catch is only ever added, and the same catch twice counts once (`key`).
- A "new explorer" (a sibling, or a second year) starts fresh. Earlier catches stay as house records.
- Demo mode keeps the log in memory, so a demo run never leaves anything behind.
"""
from __future__ import annotations

import json
import os
import secrets
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

import yaml

from . import store
from .config import DATA_DIR

KIT = Path(os.environ.get("SKYWAVE_KIT") or Path(__file__).resolve().parents[3] / "kit")   # the repo's kit/, or a copy
KINDS = {"saw", "catch", "try", "why", "predict", "plan", "honor", "mark", "seen", "explorer", "unlock", "ready"}


# ---------- the kit's levels and logbook, read from kit/ ----------

def load_kit(kit: Path = KIT) -> dict:
    missions = {}
    for p in sorted((kit / "missions").glob("*.yaml")):
        m = yaml.safe_load(p.read_text())
        missions[m["mission"]] = {"mission": m["mission"], "name": m["name"], "icon": m["icon"], "levels": m.get("levels") or [],
                                 "unlock": m.get("unlock")}
    book = yaml.safe_load((kit / "logbook.yaml").read_text())
    concepts = yaml.safe_load((kit / "concepts.yaml").read_text())["concepts"]
    return {"missions": missions, "logbook": book, "concepts": {c["id"]: c for c in concepts}}


# ---------- the log ----------

KEYED = {"catch", "try", "predict", "plan", "unlock", "ready"}         # kinds whose `key` other code relies on


def sane(ev) -> bool:
    """An event this version can use: a known kind, a real time, an id, and a key where one is needed.
    Anything else (half a line, a newer version's event, a hand-edited file) is skipped, never a crash."""
    if not (isinstance(ev, dict) and isinstance(ev.get("kind"), str) and ev["kind"] in KINDS
            and isinstance(ev.get("t"), str) and isinstance(ev.get("id"), str)):
        return False
    try:
        if datetime.fromisoformat(ev["t"]).tzinfo is None:
            return False
        if ev["kind"] == "plan" and datetime.fromisoformat(ev["key"]).tzinfo is None:
            return False
    except (ValueError, TypeError, KeyError):
        return False
    return ev["kind"] not in KEYED or isinstance(ev.get("key"), str)


def storable(ev) -> bool:
    """An event the log can keep: one this version can use, or one of a kind it doesn't know (a newer
    version's, after a downgrade) with an id and a real time. Those go into backups and restores whole, so
    nothing is lost on the way back to a newer version. A broken event of a known kind is still dropped."""
    if sane(ev):
        return True
    if not (isinstance(ev, dict) and isinstance(ev.get("id"), str) and isinstance(ev.get("kind"), str)
            and ev["kind"] not in KINDS and isinstance(ev.get("t"), str)):
        return False
    try:
        return datetime.fromisoformat(ev["t"]).tzinfo is not None
    except ValueError:
        return False


class Log:
    """The event log: append-only, oldest first. Kept in the SQLite database (store.py); `path=None` keeps it in
    memory (demo mode, tests). `legacy` is the JSON-lines file Mission 1 first logged to, imported once."""

    def __init__(self, path: Path | None, legacy: Path | None = None):
        self.path = path
        self._mem: list[dict] = []
        self._lock = threading.Lock()
        self._store = None if path is None else store.Store(path, legacy)
        self._cache: tuple[int, list[dict]] | None = None

    def events(self) -> list[dict]:
        """What this version can use, oldest first."""
        with self._lock:
            return list(self._read())

    def everything(self) -> list[dict]:
        """Every event kept, oldest first, including kinds this version doesn't know: for the USB backup."""
        with self._lock:
            if self._store is None:
                return list(self._mem)
            with self._store.lock:
                rows = self._store.db().execute("SELECT body FROM events ORDER BY seq").fetchall()
        out = []
        for (body,) in rows:
            try:
                ev = json.loads(body)
            except ValueError:
                continue
            if storable(ev):
                out.append(ev)
        return out

    def _read(self) -> list[dict]:
        """The events, with the lock held. Re-read only when the database has changed. A database that can't
        be read raises: an empty answer would look like a fresh logbook and re-announce every star."""
        if self._store is None:
            return [e for e in self._mem if sane(e)]
        stamp = self._store.changed()
        if self._cache and self._cache[0] == stamp:
            return self._cache[1]
        with self._store.lock:
            rows = self._store.db().execute("SELECT body FROM events ORDER BY seq").fetchall()
        out = []
        for (body,) in rows:
            try:
                ev = json.loads(body)
            except ValueError:
                continue                                      # a damaged row: skip it, never stop the screen
            if sane(ev):
                out.append(ev)
        self._cache = (stamp, out)
        return out

    def add(self, kind: str, now: datetime, **data) -> dict:
        assert kind in KINDS, kind
        ev = {"id": secrets.token_hex(8), "t": now.astimezone(timezone.utc).isoformat(timespec="seconds"), "kind": kind} | data
        with self._lock:
            if self._store is None:
                self._mem.append(ev)
                return ev
            with self._store.lock:
                self._store.db().execute("INSERT INTO events (id, body) VALUES (?, ?)", (ev["id"], store.dumps(ev)))
        return ev

    def merge_in(self, incoming: list[dict]) -> int:
        """A restore: every event from a backup this log doesn't have goes in, in one step, next to the events
        it was next to in the backup (store.placed), or ahead of everything when the backup shares nothing.
        Nothing already here moves, so a "new explorer" stays where it was even if the clock was wrong when it
        was tapped. Events this version can't use are kept for a newer one. Returns how many were new."""
        incoming = [e for e in incoming if storable(e)]
        with self._lock:
            if self._store is None:
                order = store.placed([e["id"] for e in self._mem], incoming)
                by_id = {e["id"]: e for e in self._mem}
                new = sum(1 for o in order if isinstance(o, dict))
                self._mem = [o if isinstance(o, dict) else by_id[o] for o in order]
                return new
            with self._store.lock:
                return store.merge(self._store.db(), incoming)

    def clear(self) -> None:
        """Empty the demo's in-memory log (a demo reset). A real logbook is never emptied."""
        with self._lock:
            self._mem = []


def default_log(demo: bool) -> Log:
    return Log(None) if demo else Log(DATA_DIR / "skywave.db", legacy=DATA_DIR / "logbook.jsonl")


def explorer_events(events: list[dict]) -> list[dict]:
    """This explorer's events: everything after the last "new explorer"."""
    last = max((i for i, e in enumerate(events) if e["kind"] == "explorer"), default=-1)
    return events[last + 1:]


# ---------- tasks, as the mission modules define them ----------

@dataclass
class Task:
    """How Command Center knows a task is done, what to show for it, and what form logs it.

    A task whose YAML names a `counter` and `target` is done once the logbook has that many catches; `done`
    adds anything else it needs (Moonspotting's why question). A task with neither is never done by itself."""
    done: Callable[[list[dict], object], bool] | None = None
    progress: Callable[[list[dict], object], tuple[int, int]] | None = None
    panel: str | None = None                                   # the part of the screen the spotlight points at
    form: str | None = None                                    # the logging form the screen opens
    chance: Callable[[object, datetime], str | None] | None = None   # "Next chance: Thu 7:42 PM, look NW"
    extra: Callable[[list[dict], object, datetime], dict] | None = None  # anything else the form needs


def saw(events: list[dict], what: str) -> bool:
    return any(e["kind"] == "saw" and e.get("what") == what for e in events)


def catches(events: list[dict], counter: str) -> set[str]:
    return {str(e.get("key")) for e in events if e["kind"] == "catch" and e.get("counter") == counter}


def marked(events: list[dict], task: str) -> bool:
    return any(e["kind"] == "mark" and e.get("task") == task for e in events)


def stars_needed(level: dict) -> int:
    """Level 1: every task (all on build day). Levels 2 and 3: any two, so the sky can't block a kid."""
    return len(level["tasks"]) if level["level"] == 1 else min(2, len(level["tasks"]))


def mission_state(m: dict, tasks: dict[str, Task], events: list[dict], s, now: datetime, unlocked: bool = True,
                  light: bool = False, book: dict | None = None) -> dict:
    """One mission's levels. `light` skips the hints (next chances, forms), which need sky sums: for news."""
    levels, open_ = [], unlocked
    for lv in m["levels"]:
        rows = []
        for t in lv["tasks"]:
            impl = tasks.get(t["id"])
            checks = []
            if t.get("counter"):
                caught = count(events, t["counter"], book)
                checks.append(caught >= t["target"])
            if impl and impl.done:
                checks.append(impl.done(events, s))
            earned = bool(checks) and all(checks)
            done = earned or marked(events, t["id"])
            row = {"id": t["id"], "text": t["text"].strip(), "evidence": t["evidence"], "needs": t.get("needs"),
                   "done": done, "marked": done and not earned,
                   "alt": t.get("alt"), "panel": impl.panel if impl else None, "form": impl.form if impl else None,
                   "counter": t.get("counter")}
            if impl and impl.progress:
                have, need = impl.progress(events, s)
                row["progress"] = [min(have, need), need]
            elif t.get("counter"):
                row["progress"] = [min(caught, t["target"]), t["target"]]
            if open_ and not done and impl and impl.chance and not light:
                try:
                    row["chance"] = impl.chance(s, now)
                except Exception:                                  # a feed or sky sum failed: no hint, not a crash
                    row["chance"] = None
            if t.get("why"):
                row["why"] = {"question": t["why"]["question"], "choices": t["why"]["choices"],
                              "answered": any(e["kind"] == "why" and e.get("task") == t["id"] and e.get("ok") for e in events)}
            if open_ and impl and impl.extra and not light:
                try:
                    row |= impl.extra(events, s, now)
                except Exception:
                    pass
            rows.append(row)
        need = stars_needed(lv)
        star = open_ and sum(r["done"] for r in rows) >= need
        levels.append({"level": lv["level"], "name": lv["name"], "open": open_, "star": star, "need": need, "tasks": rows})
        open_ = star
    return {"mission": m["mission"], "name": m["name"], "icon": m["icon"],
            "stars": sum(l["star"] for l in levels), "levels": levels}


RANKS = [("Cadet", 1, 3), ("Operator", 4, 6), ("Ranger", 7, 9), ("Commander", 10, 12)]


def rank(unlocked: list[int], level1_done: set[int]) -> dict:
    """The rank comes with the first box of each group, as the kid page says. Level 1 on all three of a group's
    missions puts a star on it."""
    top = max(unlocked, default=1)
    name, lo, hi = next(r for r in RANKS if r[1] <= top <= r[2])
    return {"name": name, "star": all(n in level1_done for n in range(lo, hi + 1))}


# ---------- the logbook ----------

def distinct(keys: set[str], within_minutes: int | None) -> int:
    """How many different catches: with `within_minutes`, keys that are times this close count once."""
    if not within_minutes:
        return len(keys)
    times = []
    for k in keys:
        try:
            times.append(datetime.fromisoformat(k))
        except ValueError:
            continue                                  # not a time: can't be one of these catches
    times = sorted(t for t in times if t.tzinfo)
    n, last = 0, None
    for t in times:
        if last is None or t - last > timedelta(minutes=within_minutes):
            n += 1
        last = t
    return n


def count(events: list[dict], counter: str, book: dict | None = None) -> int:
    c = next((c for c in (book or {}).get("yours", []) + (book or {}).get("station", []) if c["id"] == counter), {})
    return distinct(catches(events, counter), c.get("same_within_minutes"))


def counter_state(c: dict, events: list[dict]) -> dict:
    n = distinct(catches(events, c["id"]), c.get("same_within_minutes"))
    out = {"id": c["id"], "name": c["name"], "counts": c["counts"], "count": n}
    if "milestones" in c:
        ms = c["milestones"]
        reached = [m for m in ms if n >= m]
        nxt = next((m for m in ms if n < m), None)
        out |= {"milestones": ms, "reached": reached, "next": nxt,
                "ring": 1.0 if nxt is None else round(n / nxt, 3)}      # how far to the next milestone
    return out


def logbook(book: dict, events: list[dict], mine: list[dict], unlocked: list[int]) -> dict:
    """The kid's counters come from this explorer's catches; the station's own totals from all of them."""
    def live(rows):
        return [r for r in rows if r.get("status") == "built" and r["mission"] in unlocked]
    yours = [counter_state(c, mine) for c in live(book.get("yours", []))]
    station = [counter_state(c, events) for c in live(book.get("station", []))]
    records = []
    for r in live(book.get("records", [])):
        best = max((e for e in events if e["kind"] == "catch" and e.get("record") == r["id"]),
                   key=lambda e: e.get("value", 0), default=None)
        records.append({"id": r["id"], "name": r["name"], "value": best and best.get("value"), "label": best and best.get("label")})
    firsts = [{"id": f["id"], "name": f["name"], "got": any(e["kind"] == "catch" and e.get("first") == f["id"] for e in events)}
              for f in live(book.get("firsts", []))]
    # the screen shows three rings at a time: the counters closest to their next milestone, so it never nags
    rings = sorted((c for c in yours if c.get("next")), key=lambda c: -c["ring"])[:3]
    return {"yours": yours, "rings": [c["id"] for c in rings], "station": station, "records": records, "firsts": firsts}


def full_state(kit: dict, tasks: dict[int, dict[str, Task]], events: list[dict], s, now: datetime,
               unlocked: list[int], light: bool = False) -> dict:
    mine = explorer_events(events)
    missions = [mission_state(kit["missions"][n], tasks.get(n, {}), mine, s, now, light=light, book=kit["logbook"])
                for n in sorted(unlocked) if n in kit["missions"] and kit["missions"][n]["levels"]]
    book = logbook(kit["logbook"], events, mine, unlocked)
    level1 = {m["mission"] for m in missions if m["levels"][0]["star"]}
    return {"missions": missions, "logbook": book, "rank": rank(unlocked, level1),
            "explorer": sum(e["kind"] == "explorer" for e in events)}


# ---------- what's new ----------

def achievements(state: dict) -> dict[str, str]:
    """Everything earned, as id -> words for the screen. A new explorer's stars and milestones get ids of their
    own (e2:...), so a sibling hears about their first star even though the house already saw one."""
    out, me = {}, f"e{state.get('explorer', 0)}"
    for m in state["missions"]:
        for lv in m["levels"]:
            if lv["star"]:
                out[f"{me}:star:{m['mission']}:{lv['level']}"] = f"Star earned: {m['name']}, level {lv['level']} ({lv['name']})"
    for c in state["logbook"]["yours"]:
        for ms in c.get("reached", []):
            out[f"{me}:milestone:{c['id']}:{ms}"] = f"{c['name']}: " + ("your first!" if ms == 1 else f"{ms}!")
    for f in state["logbook"]["firsts"]:
        if f["got"]:
            out[f"first:{f['id']}"] = f["name"] + "!"
    for c in state["logbook"]["station"]:                   # round numbers for the station: 10, 100, 1,000...
        n = 10
        while c["count"] >= n:
            out[f"station:{c['id']}:{n}"] = f"Your station: {n:,} {c['name'].lower()}"
            n *= 10
    return out


def seen_ids(events: list[dict]) -> set[str]:
    """News the kid has been shown: each "seen" names exactly what was on screen."""
    return {i for e in events if e["kind"] == "seen" and isinstance(e.get("ids"), list) for i in e["ids"] if isinstance(i, str)}


def news(kit, tasks, events, s, now, unlocked) -> list[dict]:
    """Everything earned that the kid hasn't been shown yet."""
    have = achievements(full_state(kit, tasks, events, s, now, unlocked, light=True))
    shown = seen_ids(events)
    return [{"id": k, "say": v} for k, v in have.items() if k not in shown]
