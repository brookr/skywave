"""Skywave's own sync rules, run by `opencrate check` after the shared Open Crate rules (kit/crate.yaml `checks:`).

The shared rules (parts, features, missions, guide steps, bench tests, plain text) live in the Open Crate format:
https://github.com/opencrates/format. These are the ones only Skywave needs: the Command Center app's mission
MANIFESTs, levels and the ideas they introduce, the logbook, mission icons, and the kiosk's sound flag.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import yaml
from opencrate.check import pytest_bench

MISSIONS = 12
KIOSK_FLAG = "--autoplay-policy=no-user-gesture-required"


def manifests(root: Path) -> list[dict]:
    """Read MANIFEST dicts from the app's mission modules without importing the app."""
    out = []
    for f in sorted((root / "apps/center/skywave_center/missions").glob("m*.py")):
        for node in ast.parse(f.read_text()).body:
            target = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
            if any(getattr(t, "id", "") == "MANIFEST" for t in target) and node.value is not None:
                out.append(ast.literal_eval(node.value) | {"_file": f.name, "_module": f.stem})
    return out


def registered_modules(root: Path) -> set[str]:
    """Modules whose MANIFEST is in the MANIFESTS list the running app actually uses."""
    init = root / "apps/center/skywave_center/missions/__init__.py"
    tree = ast.parse(init.read_text())
    alias = {}                                          # name used in __init__.py -> module file stem
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.level == 1 and not node.module:
            for a in node.names:
                alias[a.asname or a.name] = a.name
    names = set()
    for node in tree.body:
        target = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
        if any(getattr(t, "id", "") == "MANIFESTS" for t in target) and node.value is not None:
            for el in getattr(node.value, "elts", []):
                if isinstance(el, ast.Attribute) and el.attr == "MANIFEST" and isinstance(el.value, ast.Name):
                    names.add(alias.get(el.value.id, el.value.id))
    return names


def check(kit, err, warn) -> dict:
    root = kit.root
    missions = kit.units
    fmap = {f["id"]: f for f in kit.features if "id" in f}
    tests = pytest_bench(root)

    # unlock codes: Command Center's number pad takes digits only; each mission's code is its own, the same for every kid
    seen_codes: dict[str, int] = {}
    for m in missions:
        n, u = m.get("mission"), m.get("unlock")
        if n == 1:
            if u is not None:
                err("mission 1 has an unlock block; Command Center's setup screen starts mission 1, so it has no code")
            continue
        if u is not None and not isinstance(u, dict):
            err(f"mission {n}: unlock should be a block with a code and why")
            continue
        code = (u or {}).get("code")
        if not isinstance(code, str) or not re.fullmatch(r"\d{3,6}", code):
            err(f"mission {n}: unlock.code should be a string of 3 to 6 digits (the number pad has no letters)")
            continue
        if code in seen_codes:
            err(f"mission {n}: unlock code {code} is already mission {seen_codes[code]}'s; each mission needs its own")
        seen_codes[code] = n
        if (u or {}).get("hardware") not in (None, "rtlsdr"):
            err(f"mission {n}: unlock.hardware {u['hardware']!r} isn't one Command Center can look for (rtlsdr)")
        if not str((u or {}).get("why", "")).strip():
            err(f"mission {n}: unlock.why should say where the code's number comes from")

    # app manifests <-> features, and the app really loads each module
    claimed: dict[str, str] = {}
    registered = registered_modules(root)
    for man in manifests(root):
        if man["_module"] not in registered:
            err(f"{man['_file']}: has a MANIFEST but missions/__init__.py doesn't list it in MANIFESTS, so the app never loads it")
        for fid in man["features"]:
            if fid in claimed:
                err(f"{man['_file']}: claims {fid}, which {claimed[fid]} already claims")
            claimed[fid] = man["_file"]
            if fid not in fmap:
                err(f"{man['_file']}: claims feature {fid}, which features.yaml doesn't have")
            elif fmap[fid]["status"] == "planned":
                err(f"{man['_file']}: delivers {fid}, but features.yaml still says planned; mark it built")
            elif fmap[fid]["mission"] != man["mission"]:
                err(f"{man['_file']}: claims {fid}, which belongs to mission {fmap[fid]['mission']}")
    for fid, f in fmap.items():
        if f["status"] != "planned" and fid not in claimed:
            err(f"features.yaml: {fid} is marked {f['status']} but no app mission module claims it")

    # levels: three per written guide, ideas in order, tasks checked by code the app really has
    concepts_file = root / "kit" / "concepts.yaml"
    concepts = {c["id"] for c in (yaml.safe_load(concepts_file.read_text()) or {}).get("concepts", [])} if concepts_file.exists() else set()
    claimed_tasks: dict[str, str] = {}
    for man in manifests(root):
        for tid in man.get("tasks", []):
            claimed_tasks[tid] = man["_file"]
    introduced: dict[str, tuple[int, int]] = {}              # idea -> (mission, level) where it's introduced
    book_path = root / "kit" / "logbook.yaml"
    kid_counters = {c.get("id"): c for c in ((yaml.safe_load(book_path.read_text()) or {}).get("yours") or [])} if book_path.exists() else {}
    task_ids: set[str] = set()
    for m in sorted(missions, key=lambda m: m.get("mission", 0)):
        n, where = m["mission"], m["_file"]
        guide = m.get("guide") or {}
        levels = m.get("levels") or []
        written = guide.get("status") in ("draft", "ready")
        if written and [lv.get("level") for lv in levels] != [1, 2, 3]:
            err(f"{where}: a written guide needs levels 1, 2 and 3")
        step_ids = [st.get("id") for st in guide.get("steps") or []]
        for lv in levels:
            k = lv.get("level")
            tag = f"{where} level {k}"
            tasks = lv.get("tasks") or []
            if not lv.get("name") or not lv.get("summary"):
                err(f"{tag}: needs a name and a one-line summary (the kid page shows them)")
            if k == 1:
                if (lv.get("steps") or []) != step_ids:
                    err(f"{tag}: should list every build step, in order ({', '.join(step_ids)})")
                if not 2 <= len(tasks) <= 3:
                    err(f"{tag}: needs 2 or 3 tasks")
                for t in tasks:
                    if t.get("evidence") != "device":
                        err(f"{tag} {t.get('id')}: level 1 is finished on build day, so Command Center must check it (evidence: device)")
            elif len(tasks) != 3:
                err(f"{tag}: needs 3 tasks (any 2 light the star, so the sky can't block a kid)")
            if k == 2 and not any(t.get("why") for t in tasks):
                err(f"{tag}: level 2 asks why: one task needs a why question")
            # ideas: introduced once; relied on only after an earlier core level introduced them
            for c in lv.get("introduce", []):
                if c not in concepts:
                    err(f"{tag}: introduces {c}, which kit/concepts.yaml doesn't have")
                elif c in introduced:
                    err(f"{tag}: introduces {c}, already introduced in mission {introduced[c][0]} level {introduced[c][1]}; use revisit")
            for c in lv.get("rely_on", []) + lv.get("revisit", []):
                if c not in concepts:
                    err(f"{tag}: names idea {c}, which kit/concepts.yaml doesn't have")
                    continue
                at = introduced.get(c)
                if at is None:
                    err(f"{tag}: {'relies on' if c in lv.get('rely_on', []) else 'revisits'} {c} before any earlier level introduces it")
                elif c in lv.get("rely_on", []) and at[1] == 3 and (at[0], at[1]) != (n, k):
                    err(f"{tag}: relies on {c}, which is only introduced in mission {at[0]}'s optional level 3")
            for c in lv.get("introduce", []):
                introduced.setdefault(c, (n, k))
            for t in tasks:
                tid = t.get("id", "?")
                if tid in task_ids:
                    err(f"{tag}: task id {tid} is used twice")
                task_ids.add(tid)
                if not str(tid).startswith(f"m{n:02d}-l{k}-"):
                    err(f"{tag}: task id {tid} should start with m{n:02d}-l{k}-")
                if t.get("evidence") not in ("device", "checked", "predict", "honor"):
                    err(f"{tag} {tid}: evidence should be device, checked, predict or honor")
                if t.get("needs") not in (None, "sky", "event"):
                    err(f"{tag} {tid}: needs should be sky or event")
                if not t.get("text"):
                    err(f"{tag} {tid}: missing text")
                if "counter" in t or "target" in t:
                    ctr = t.get("counter")
                    if not isinstance(ctr, str) or ctr not in kid_counters:
                        err(f"{tag} {tid}: counts {ctr}, which isn't one of the kid's counters in kit/logbook.yaml")
                    elif kid_counters[ctr].get("mission", 99) > n:
                        err(f"{tag} {tid}: counts {ctr}, which doesn't start until mission {kid_counters[ctr]['mission']}")
                    elif kid_counters[ctr].get("status") != "built":
                        (err if guide.get("status") == "ready" else warn)(f"{tag} {tid}: counts {ctr}, which the app doesn't count yet")
                    if not (isinstance(t.get("target"), int) and not isinstance(t.get("target"), bool) and t["target"] > 0):
                        err(f"{tag} {tid}: a counter task needs a target, a whole number above 0")
                if t.get("evidence") != "honor" and not t.get("bench"):
                    err(f"{tag} {tid}: Command Center checks this task, so name the bench test that proves the check")
                for b in t.get("bench", []):
                    if b not in tests:
                        err(f"{tag} {tid}: names bench test {b}, which pytest doesn't collect from bench/")
                for fid in t.get("features", []):
                    if fid not in fmap:
                        err(f"{tag} {tid}: uses feature {fid}, which features.yaml doesn't have")
                    elif fmap[fid]["mission"] > n:
                        err(f"{tag} {tid}: uses {fid}, which doesn't arrive until mission {fmap[fid]['mission']}")
                    elif fmap[fid]["status"] == "planned":
                        (err if guide.get("status") == "ready" else warn)(f"{tag} {tid}: relies on {fid}, which is still planned in the app")
                w = t.get("why")
                if w is not None:
                    ch = w.get("choices") if isinstance(w, dict) else None
                    if not (isinstance(ch, list) and 2 <= len(ch) <= 4 and isinstance(w.get("answer"), int)
                            and 0 <= w["answer"] < len(ch) and w.get("question") and w.get("because")):
                        err(f"{tag} {tid}: a why question needs a question, 2-4 choices, the answer's number and a because")
                if tid not in claimed_tasks:
                    err(f"{tag} {tid}: no app module checks this task; list it in a mission MANIFEST's tasks")
    for tid, f in claimed_tasks.items():
        if tid not in task_ids:
            err(f"{f}: checks task {tid}, which no mission's levels have")
    for c in sorted(concepts - set(introduced)):
        err(f"kit/concepts.yaml: {c} isn't introduced by any level")

    # logbook: the kid's counters count the kid's catches; the station's run on their own
    book_file = root / "kit" / "logbook.yaml"
    book = yaml.safe_load(book_file.read_text()) if book_file.exists() else {}
    claimed_book = {c: man["_file"] for man in manifests(root) for c in man.get("logbook", [])}
    book_ids = set()
    for section in ("yours", "station", "records", "firsts"):
        for c in book.get(section, []):
            cid, tag = c.get("id", "?"), f"kit/logbook.yaml {section} {c.get('id', '?')}"
            if cid in book_ids:
                err(f"{tag}: id is used twice")
            book_ids.add(cid)
            if not isinstance(c.get("mission"), int) or isinstance(c.get("mission"), bool) or not 1 <= c["mission"] <= MISSIONS:
                err(f"{tag}: belongs to no mission from 1 to {MISSIONS}")
            if c.get("status") not in ("planned", "built"):
                err(f"{tag}: status should be planned or built")
            if section == "yours":
                ms = c.get("milestones")
                if not (isinstance(ms, list) and ms and all(isinstance(x, int) and not isinstance(x, bool) and x > 0 for x in ms)
                        and ms == sorted(set(ms))):
                    err(f"{tag}: milestones should be whole numbers that go up")
                if c.get("evidence") not in ("checked", "honor", "derived"):
                    err(f"{tag}: the kid's counters count what the kid did (checked, honor or derived), never device")
            elif "milestones" in c:
                err(f"{tag}: only the kid's own counters have milestones")
            w = c.get("same_within_minutes")
            if w is not None and not (isinstance(w, int) and not isinstance(w, bool) and w > 0):
                err(f"{tag}: same_within_minutes should be a whole number of minutes")
            if section in ("yours", "station") and not c.get("once_per"):
                err(f"{tag}: say what counts as one (once_per)")
            if c.get("status") == "built":
                if section in ("yours", "station") and not c.get("bench"):
                    err(f"{tag}: built counters name a bench test proving what counts once")
                for b in c.get("bench", []):
                    if b not in tests:
                        err(f"{tag}: names bench test {b}, which pytest doesn't collect from bench/")
                if cid not in claimed_book:
                    err(f"{tag}: marked built but no app module counts it; list it in a mission MANIFEST's logbook")
            elif cid in claimed_book:
                err(f"{claimed_book[cid]}: counts {cid}, but kit/logbook.yaml still says planned; mark it built")
    for cid, f in claimed_book.items():
        if cid not in book_ids:
            err(f"{f}: counts {cid}, which kit/logbook.yaml doesn't have")

    # each mission's icon is a plain icon name
    for m in missions:
        if not re.fullmatch(r"[a-z0-9-]+", str(m.get("icon", ""))):
            err(f"{m['_file']}: icon should be a plain icon name (letters, digits, dashes)")

    # the kiosk that runs the touchscreen must let the alarm make sound with nobody touching the screen
    for f in sorted((root / "apps").rglob("*")):
        if not f.is_file() or f.suffix in (".md", ".txt", ".py", ".js", ".css", ".html", ".json"):
            continue
        try:
            text = f.read_text()
        except (UnicodeDecodeError, OSError):
            continue
        commands = re.sub(r"\\\n", " ", text).splitlines()           # join shell continuation lines
        launches = [l for l in commands if re.search(r"(^|[\s/=;&|'\"])chromium(-browser)?(\s|$)", l)
                    and not l.lstrip().startswith("#") and not re.search(r"\b(apt|apt-get|install|remove)\b", l)]
        for line in launches:
            if KIOSK_FLAG not in re.sub(r"\s#.*$", "", line):
                err(f"{f.relative_to(root)}: Chromium must start with {KIOSK_FLAG}, or the alarm is silent")
                break

    return {"tasks": len(task_ids)}
