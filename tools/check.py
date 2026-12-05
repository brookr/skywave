"""Keeps the kit's description, parts, guide and code in step. Run before every commit (CI runs it too).

    uv run python tools/check.py

Errors fail the check. Warnings are printed but pass. tests/test_check.py breaks a copy of the kit in
every way listed in the README and makes sure each one is caught.
"""
from __future__ import annotations

import ast
import re
import sys
from datetime import date
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
STATUS = ["planned", "built", "bench-tested", "family-tested"]
STALE_DAYS = 60
MISSIONS = 12
KIOSK_FLAG = "--autoplay-policy=no-user-gesture-required"
WHO = ("kid", "grown-up", "grown-up helps", "together")


def load(root: Path):
    kit = root / "kit"
    parts = yaml.safe_load((kit / "parts.yaml").read_text())
    features = yaml.safe_load((kit / "features.yaml").read_text())["features"]
    missions = [yaml.safe_load(p.read_text()) | {"_file": p.name} for p in sorted((kit / "missions").glob("*.yaml"))]
    return parts, features, missions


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


def _marks(decorators) -> list[str]:
    """Names of pytest marks that always apply: @pytest.mark.skip / @mark.skip -> "skip"; skipif(True) counts too."""
    out = []
    for d in decorators:
        node = d.func if isinstance(d, ast.Call) else d
        if not isinstance(node, ast.Attribute):
            continue
        base = node.value
        if (isinstance(base, ast.Attribute) and base.attr == "mark") or (isinstance(base, ast.Name) and base.id == "mark"):
            name = node.attr
            if name == "skipif" and isinstance(d, ast.Call) and d.args and isinstance(d.args[0], ast.Constant) and d.args[0].value:
                name = "skip"
            out.append(name)
    return out


def _always_skipped(fn) -> bool:
    """Unconditionally skipped: @pytest.mark.skip, or a body that starts by calling pytest.skip()."""
    if "skip" in _marks(fn.decorator_list):
        return True
    first = fn.body[0] if fn.body else None
    call = first.value if isinstance(first, ast.Expr) else None
    return isinstance(call, ast.Call) and ast.unparse(call.func) in ("pytest.skip", "skip")


def _file_skipped(tree) -> bool:
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "pytestmark" for t in node.targets):
            marks = node.value.elts if isinstance(node.value, (ast.List, ast.Tuple)) else [node.value]
            if "skip" in _marks(marks):
                return True
    return False


TEST_FN = (ast.FunctionDef, ast.AsyncFunctionDef)


def bench_tests(root: Path) -> set[str]:
    """Test names pytest really collects and runs: module-level test_ functions and methods of Test classes."""
    names = set()
    for f in (root / "bench").glob("test_*.py"):
        tree = ast.parse(f.read_text())
        if _file_skipped(tree):
            continue
        for node in tree.body:
            if isinstance(node, TEST_FN) and node.name.startswith("test_") and not _always_skipped(node):
                names.add(node.name)
            elif isinstance(node, ast.ClassDef) and node.name.startswith("Test") and "skip" not in _marks(node.decorator_list):
                if any(isinstance(n, TEST_FN) and n.name == "__init__" for n in node.body):
                    continue                            # pytest won't collect a test class with __init__
                names |= {n.name for n in node.body
                          if isinstance(n, TEST_FN) and n.name.startswith("test_") and not _always_skipped(n)}
    return names


def run(root: Path = ROOT, today: date | None = None) -> tuple[list[str], list[str], dict]:
    errors: list[str] = []
    warnings: list[str] = []
    err, warn = errors.append, warnings.append
    parts_doc, features, missions = load(root)
    today = today or date.today()

    # parts: unique ids, real prices, fresh quotes, feature rows owned by the same mission
    part_mission: dict[str, int] = {}
    feature_rows: list[tuple[str, int]] = []
    for m in parts_doc["missions"]:
        for row in m["rows"]:
            if "feature" in row:
                feature_rows.append((row["feature"], m["mission"]))
                continue
            pid = row["id"]
            if pid in part_mission:
                err(f"parts.yaml: part id {pid} is used twice")
            if not pid.startswith(f"m{m['mission']:02d}-"):
                err(f"parts.yaml: {pid} is listed under mission {m['mission']}; ids start with their mission number")
            part_mission[pid] = m["mission"]
            bw = row.get("buy_with")
            if bw is not None and not (isinstance(bw, int) and 1 <= bw < m["mission"]):
                err(f"parts.yaml: {pid} is bought with box {bw!r}; that has to be an earlier box")
            if row.get("store") not in (parts_doc.get("stores") or {}):
                err(f"parts.yaml: {pid} comes from store {row.get('store')!r}, which the stores list doesn't have")
            if not isinstance(row.get("price"), (int, float)) or isinstance(row.get("price"), bool):
                err(f"parts.yaml: {pid} has no price")
            if row.get("price_status") == "ok":
                q = row.get("quoted")
                if not q:
                    err(f"parts.yaml: {pid} is marked ok but has no quoted date")
                elif (today - date.fromisoformat(str(q))).days > STALE_DAYS:
                    warn(f"parts.yaml: {pid} price was quoted {q}, more than {STALE_DAYS} days ago")

    for key, st in (parts_doc.get("stores") or {}).items():
        days = st.get("days")
        if not (isinstance(days, list) and len(days) == 2 and all(isinstance(d, int) for d in days) and 0 <= days[0] <= days[1]):
            err(f"parts.yaml: store {key} needs days as [fewest, most]")

    # features: unique ids, known status, parts rows point at real features of the same mission
    fmap = {}
    for f in features:
        if f["id"] in fmap:
            err(f"features.yaml: {f['id']} is listed twice")
        if f["status"] not in STATUS:
            err(f"features.yaml: {f['id']} has unknown status {f['status']}")
        fmap[f["id"]] = f
    for fid, n in feature_rows:
        if fid not in fmap:
            err(f"parts.yaml: row points at feature {fid}, which features.yaml doesn't have")
        elif fmap[fid]["mission"] != n:
            err(f"parts.yaml: mission {n} lists feature {fid}, which features.yaml puts in mission {fmap[fid]['mission']}")

    # the parts list names each mission the way its mission file does
    names = {m.get("mission"): m.get("name") for m in missions}
    for pm in parts_doc["missions"]:
        if pm.get("mission") in names and pm.get("name") != names[pm["mission"]]:
            err(f"parts.yaml: mission {pm['mission']} is called {pm.get('name')!r}, but its mission file calls it {names[pm['mission']]!r}")

    # every mission has exactly one mission file
    numbers = [m.get("mission") for m in missions]
    for n in range(1, MISSIONS + 1):
        if numbers.count(n) == 0:
            err(f"kit/missions: no file for mission {n}")
        elif numbers.count(n) > 1:
            err(f"kit/missions: mission {n} has {numbers.count(n)} files")
    for n in {f.get("mission") for f in features} | {m.get("mission") for m in parts_doc["missions"]} | set(numbers):
        if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= MISSIONS:
            err(f"mission {n!r} isn't a whole number from 1 to {MISSIONS}")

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

    # missions and guide steps
    tests = bench_tests(root)
    seen_steps = set()
    for m in missions:
        n, where = m["mission"], m["_file"]
        for fid in m.get("features", []):
            if fid not in fmap:
                err(f"{where}: lists feature {fid}, which features.yaml doesn't have")
            elif fmap[fid]["mission"] != n:
                err(f"{where}: lists {fid}, which features.yaml puts in mission {fmap[fid]['mission']}")
        mine = {fid for fid, f in fmap.items() if f["mission"] == n}
        for fid in mine - set(m.get("features", [])):
            err(f"{where}: features.yaml gives this mission {fid}, but the mission file doesn't list it")
        guide = m.get("guide") or {}
        steps = guide.get("steps") or []
        if guide.get("status") in ("draft", "ready") and not steps:
            err(f"{where}: guide is marked {guide['status']} but has no steps")
        used = set()
        for st in steps:
            sid = st.get("id", "?")
            if sid in seen_steps:
                err(f"{where}: step id {sid} is used twice")
            seen_steps.add(sid)
            if not sid.startswith(f"m{n:02d}-s"):
                err(f"{where}: step id {sid} should start with m{n:02d}-s")
            for k in ("title", "who", "minutes", "text", "check"):
                if not st.get(k):
                    err(f"{where} {sid}: missing {k}")
            if st.get("who") and st["who"] not in WHO:
                err(f"{where} {sid}: who should be one of {', '.join(WHO)}")
            for pid in st.get("parts", []):
                if pid not in part_mission:
                    err(f"{where} {sid}: uses part {pid}, which parts.yaml doesn't have")
                elif part_mission[pid] > n:
                    err(f"{where} {sid}: uses {pid}, which doesn't arrive until mission {part_mission[pid]}")
                used.add(pid)
            for fid in st.get("features", []):
                if fid not in fmap:
                    err(f"{where} {sid}: mentions feature {fid}, which features.yaml doesn't have")
                elif fmap[fid]["status"] == "planned":
                    (err if guide.get("status") == "ready" else warn)(
                        f"{where} {sid}: the guide relies on {fid}, which is still planned in the app")
            for t in st.get("bench", []):
                if t not in tests:
                    err(f"{where} {sid}: names bench test {t}, which pytest doesn't collect from bench/")
            if st.get("verify"):
                (err if guide.get("status") == "ready" else warn)(f"{where} {sid}: still to verify: {st['verify']}")
        if steps:
            box = {r["id"] for pm in parts_doc["missions"] if pm["mission"] == n for r in pm["rows"]
                   if "id" in r and r.get("kind") == "part"}
            for pid in sorted(box - used):
                err(f"{where}: part {pid} is in the box but no guide step uses it")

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

    # kit text is shown on the public kid page as HTML: plain words only, never markup
    def strings(v):
        if isinstance(v, str):
            yield v
        elif isinstance(v, dict):
            for x in v.values():
                yield from strings(x)
        elif isinstance(v, list):
            for x in v:
                yield from strings(x)
    for m in missions:
        if not re.fullmatch(r"#[0-9A-Fa-f]{6}", str(m.get("color", ""))):
            err(f"{m['_file']}: color should be a hex color like #F2581B")
        if not re.fullmatch(r"[a-z0-9-]+", str(m.get("icon", ""))):
            err(f"{m['_file']}: icon should be a plain icon name (letters, digits, dashes)")
        for text in strings({k: m.get(k) for k in ("name", "freq", "page", "levels", "guide")}):
            if re.search(r"[<>\"`]|&\w+;|&#", text):
                err(f"{m['_file']}: page text has markup ({text[:40]!r}); the kid page shows kit text as HTML, so use plain words")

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

    counts = {"parts": len(part_mission), "features": len(fmap), "steps": len(seen_steps), "tests": len(tests),
              "tasks": len(task_ids)}
    return errors, warnings, counts


def main() -> int:
    errors, warnings, c = run()
    for w in warnings:
        print("warning:", w)
    for e in errors:
        print("ERROR:", e)
    print(f"\n{len(errors)} errors, {len(warnings)} warnings. "
          f"{c['parts']} parts, {c['features']} features, {c['steps']} guide steps, {c['tasks']} level tasks, "
          f"{c['tests']} bench tests.")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
