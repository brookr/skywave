"""The sync check and the site builder.

Each sync rule in the README gets a test that breaks a copy of the real kit in exactly that way and
checks the error is raised. A rule with no test here is a rule that can quietly stop working.
"""
import html
import importlib.util
import json
import re
import shutil
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
# Words that would say where the maintainer's family lives, kept out of the public repo: one per line in the
# git-ignored .private-words file (empty or missing on CI and in other people's copies).
PRIVATE_FILE = ROOT / ".private-words"
PRIVATE = [w.strip() for w in (PRIVATE_FILE.read_text().splitlines() if PRIVATE_FILE.exists() else [])
           if w.strip() and not w.lstrip().startswith("#")]


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


check = _load("check")
build_site = _load("build_site")


@pytest.fixture
def kit(tmp_path):
    """A copy of everything check.py reads, to break on purpose."""
    for d in ("kit", "bench", "apps/center/skywave_center/missions"):
        shutil.copytree(ROOT / d, tmp_path / d, ignore=shutil.ignore_patterns("__pycache__"))
    (tmp_path / "tools").mkdir()
    shutil.copy(ROOT / "tools/skywave_checks.py", tmp_path / "tools/skywave_checks.py")   # kit/crate.yaml `checks:`
    return tmp_path


def edit_yaml(path, fn):
    doc = yaml.safe_load(path.read_text())
    fn(doc)
    path.write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True))


def m01(kit):
    return kit / "kit/missions/01-sky-command.yaml"


def errors(kit):
    return check.run(kit, today=date(2026, 11, 28))[0]


def assert_error(kit, pattern):
    errs = errors(kit)
    assert any(re.search(pattern, e) for e in errs), f"expected /{pattern}/ in {errs}"


def test_real_kit_passes():
    errs, warns, counts = check.run(ROOT, today=date(2026, 11, 28))
    assert errs == []
    assert counts["parts"] > 50 and counts["features"] > 20 and counts["steps"] >= 10
    assert all("verify" in w or "planned" in w for w in warns)


def test_untouched_copy_passes(kit):
    assert errors(kit) == []


# ---------- parts ----------

def test_duplicate_part_id(kit):
    edit_yaml(kit / "kit/parts.yaml", lambda d: d["missions"][0]["rows"].append(dict(d["missions"][0]["rows"][0])))
    assert_error(kit, r"part id m01-\S+ is used twice")


def test_part_id_under_wrong_mission(kit):
    def f(d):
        d["missions"][1]["rows"].append({"id": "m01-extra", "name": "x", "price": 1, "kind": "part"})
    edit_yaml(kit / "kit/parts.yaml", f)
    assert_error(kit, "m01-extra is listed under mission 2")


@pytest.mark.parametrize("price", [None, "12", True])
def test_part_without_a_real_price(kit, price):
    def f(d):
        d["missions"][0]["rows"][0]["price"] = price
    edit_yaml(kit / "kit/parts.yaml", f)
    assert_error(kit, "has no price")


def test_ok_price_needs_a_quote_date(kit):
    def f(d):
        row = next(r for r in d["missions"][0]["rows"] if r.get("price_status") == "ok")
        del row["quoted"]
    edit_yaml(kit / "kit/parts.yaml", f)
    assert_error(kit, "marked ok but has no quoted date")


def test_stale_quote_is_a_warning():
    _, warns, _ = check.run(ROOT, today=date(2027, 6, 1))
    assert any("more than 60 days ago" in w for w in warns)


def test_parts_row_feature_from_another_mission(kit):
    def f(d):
        row = next(r for r in d["missions"][0]["rows"] if "feature" in r)
        row["feature"] = "noaa-check"
    edit_yaml(kit / "kit/parts.yaml", f)
    assert_error(kit, "mission 1 lists feature noaa-check, which features.yaml puts in mission 3")


def test_parts_row_unknown_feature(kit):
    def f(d):
        next(r for r in d["missions"][0]["rows"] if "feature" in r)["feature"] = "time-machine"
    edit_yaml(kit / "kit/parts.yaml", f)
    assert_error(kit, "points at feature time-machine")


# ---------- features ----------

def test_duplicate_feature(kit):
    edit_yaml(kit / "kit/features.yaml", lambda d: d["features"].append(dict(d["features"][0])))
    assert_error(kit, "is listed twice")


def test_unknown_feature_status(kit):
    def f(d):
        d["features"][0]["status"] = "done"
    edit_yaml(kit / "kit/features.yaml", f)
    assert_error(kit, "unknown status done")


def test_built_feature_nobody_claims(kit):
    def f(d):
        next(x for x in d["features"] if x["id"] == "noaa-check")["status"] = "built"
    edit_yaml(kit / "kit/features.yaml", f)
    assert_error(kit, "noaa-check is marked built but no app mission module claims it")


def test_app_delivers_a_planned_feature(kit):
    def f(d):
        next(x for x in d["features"] if x["id"] == "gear-up")["status"] = "planned"
    edit_yaml(kit / "kit/features.yaml", f)
    assert_error(kit, "delivers gear-up, but features.yaml still says planned")


# ---------- app modules ----------

MOD = kit_missions = "apps/center/skywave_center/missions"


def test_app_claims_unknown_feature(kit):
    p = kit / MOD / "m01_sky.py"
    p.write_text(p.read_text().replace('"grown-up-summary"]', '"grown-up-summary", "teleporter"]'))
    assert_error(kit, "claims feature teleporter")


def test_two_modules_claim_one_feature(kit):
    (kit / MOD / "m02_dupe.py").write_text('MANIFEST = {"mission": 1, "features": ["gear-up"], "api": []}\n')
    assert_error(kit, "claims gear-up, which m01_sky.py already claims")


def test_annotated_manifest_is_still_read(kit):
    (kit / MOD / "m02_dupe.py").write_text('MANIFEST: dict = {"mission": 1, "features": ["gear-up"], "api": []}\n')
    assert_error(kit, "already claims")


def test_module_not_registered_with_the_app(kit):
    p = kit / MOD / "__init__.py"
    p.write_text(p.read_text().replace("MANIFESTS = [m01_sky.MANIFEST]", "MANIFESTS = []"))
    assert_error(kit, "m01_sky.py: has a MANIFEST but missions/__init__.py doesn't list it")


def test_app_claims_a_feature_from_another_mission(kit):
    def f(d):
        x = next(x for x in d["features"] if x["id"] == "noaa-check")
        x["status"] = "built"
    edit_yaml(kit / "kit/features.yaml", f)
    p = kit / MOD / "m01_sky.py"
    p.write_text(p.read_text().replace('"grown-up-summary"]', '"grown-up-summary", "noaa-check"]'))
    assert_error(kit, "claims noaa-check, which belongs to mission 3")


# ---------- missions ----------

def test_missing_mission_file(kit):
    next((kit / "kit/missions").glob("02-*.yaml")).unlink()
    assert_error(kit, "no file for mission 2")


def test_two_files_for_one_mission(kit):
    shutil.copy(m01(kit), kit / "kit/missions/01-copy.yaml")
    assert_error(kit, "mission 1 has 2 files")


def test_mission_file_missing_one_of_its_features(kit):
    edit_yaml(m01(kit), lambda d: d["features"].remove("gear-up"))
    assert_error(kit, "gives this mission gear-up, but the mission file doesn't list it")


def test_mission_file_lists_another_missions_feature(kit):
    edit_yaml(m01(kit), lambda d: d["features"].append("noaa-check"))
    assert_error(kit, "lists noaa-check, which features.yaml puts in mission 3")


@pytest.mark.parametrize("status", ["draft", "ready"])
def test_guide_with_no_steps(kit, status):
    def f(d):
        d["guide"] = {"status": status, "steps": []}
    edit_yaml(m01(kit), f)
    assert_error(kit, f"guide is marked {status} but has no steps")


# ---------- guide steps ----------

def step(d, i=0):
    return d["guide"]["steps"][i]


def test_duplicate_step_id(kit):
    edit_yaml(m01(kit), lambda d: d["guide"]["steps"].append(dict(step(d))))
    assert_error(kit, "step id m01-s01 is used twice")


def test_step_id_prefix(kit):
    edit_yaml(m01(kit), lambda d: step(d).update(id="m02-s01"))
    assert_error(kit, "should start with m01-s")


@pytest.mark.parametrize("field", ["title", "who", "minutes", "text", "check"])
def test_step_missing_field(kit, field):
    edit_yaml(m01(kit), lambda d: step(d).pop(field))
    assert_error(kit, f"missing {field}")


def test_step_uses_unknown_part(kit):
    edit_yaml(m01(kit), lambda d: step(d).setdefault("parts", []).append("m01-flux-capacitor"))
    assert_error(kit, "uses part m01-flux-capacitor")


def test_step_uses_part_from_a_later_box(kit):
    later = next(r["id"] for pm in yaml.safe_load((kit / "kit/parts.yaml").read_text())["missions"] if pm["mission"] == 2
                 for r in pm["rows"] if "id" in r)
    edit_yaml(m01(kit), lambda d: step(d).setdefault("parts", []).append(later))
    assert_error(kit, f"uses {later}, which doesn't arrive until mission 2")


def test_part_in_box_no_step_uses(kit):
    def f(d):
        for s in d["guide"]["steps"]:
            if "m01-cooler" in s.get("parts", []):
                s["parts"].remove("m01-cooler")
    edit_yaml(m01(kit), f)
    assert_error(kit, "part m01-cooler is in the box but no guide step uses it")


def test_step_names_missing_bench_test(kit):
    edit_yaml(m01(kit), lambda d: step(d).update(bench=["test_does_not_exist"]))
    assert_error(kit, "names bench test test_does_not_exist")


@pytest.mark.parametrize("hide", [
    "class Helpers:\n    def {name}(self):\n        pass\n",          # pytest doesn't collect this class
    "def helper():\n    def {name}():\n        pass\n",               # nested: never collected
    "import pytest\n\n@pytest.mark.skip\ndef {name}():\n    pass\n",   # collected but never run
])
def test_bench_test_that_pytest_wont_run_doesnt_count(kit, hide):
    name = "test_ghost"
    (kit / "bench/test_ghost.py").write_text(hide.format(name=name))
    edit_yaml(m01(kit), lambda d: step(d).update(bench=[name]))
    assert_error(kit, f"names bench test {name}")


def test_bench_test_in_a_test_class_counts(kit):
    (kit / "bench/test_ghost.py").write_text("class TestGhost:\n    def test_ghost(self):\n        pass\n")
    edit_yaml(m01(kit), lambda d: step(d).update(bench=["test_ghost"]))
    assert errors(kit) == []


def test_step_mentions_unknown_feature(kit):
    edit_yaml(m01(kit), lambda d: step(d).setdefault("features", []).append("teleporter"))
    assert_error(kit, "mentions feature teleporter")


def test_ready_guide_cannot_have_verify_notes_or_planned_features(kit):
    def ready(d):
        d["guide"].update(status="ready")
        step(d).setdefault("features", []).append("overnight-report")        # still planned in features.yaml
    edit_yaml(m01(kit), ready)
    errs = errors(kit)
    assert any("still to verify" in e for e in errs)
    assert any("which is still planned" in e for e in errs)


def test_kiosk_launcher_needs_the_autoplay_flag(kit):
    (kit / "apps/kiosk.sh").write_text("chromium --kiosk http://localhost:8080\n")
    assert_error(kit, "autoplay-policy")
    (kit / "apps/kiosk.sh").write_text("chromium --kiosk --autoplay-policy=no-user-gesture-required http://localhost:8080\n")
    assert errors(kit) == []



# ---------- levels and ideas ----------

def lv(d, k):
    return d["levels"][k - 1]


def task(d, k, i=0):
    return lv(d, k)["tasks"][i]


@pytest.mark.parametrize("change,pattern", [
    (lambda d: d["levels"].pop(), "needs levels 1, 2 and 3"),
    (lambda d: lv(d, 1)["steps"].pop(), "should list every build step"),
    (lambda d: lv(d, 1).update(tasks=lv(d, 1)["tasks"][:1]), "needs 2 or 3 tasks"),
    (lambda d: task(d, 1).update(evidence="checked"), "level 1 is finished on build day"),
    (lambda d: lv(d, 2)["tasks"].pop(), "needs 3 tasks"),
    (lambda d: lv(d, 3)["tasks"].pop(), "needs 3 tasks"),
    (lambda d: task(d, 2).pop("why"), "level 2 asks why"),
    (lambda d: lv(d, 1)["introduce"].append("telepathy"), "introduces telepathy, which kit/concepts.yaml doesn't have"),
    (lambda d: lv(d, 3)["introduce"].append("orbits"), "already introduced in mission 1 level 2; use revisit"),
    (lambda d: lv(d, 2)["rely_on"].append("prediction"), "relies on prediction before any earlier level introduces it"),
    (lambda d: lv(d, 2).setdefault("revisit", []).append("prediction"), "revisits prediction before"),
    (lambda d: lv(d, 2).pop("summary"), "needs a name and a one-line summary"),
    (lambda d: lv(d, 2)["rely_on"].append("magic"), "names idea magic"),
    (lambda d: task(d, 2, 1).update(id=task(d, 2)["id"]), "is used twice"),
    (lambda d: task(d, 2).update(id="m01-l3-moon"), "should start with m01-l2-"),
    (lambda d: task(d, 2).update(evidence="vibes"), "evidence should be device, checked, predict or honor"),
    (lambda d: task(d, 2).update(needs="luck"), "needs should be sky or event"),
    (lambda d: task(d, 2).update(text=""), "missing text"),
    (lambda d: task(d, 2).pop("bench"), "name the bench test"),
    (lambda d: task(d, 2).update(bench=["test_nope"]), "names bench test test_nope"),
    (lambda d: task(d, 2)["features"].append("teleporter"), "uses feature teleporter"),
    (lambda d: task(d, 2)["features"].append("noaa-check"), "doesn't arrive until mission 3"),
    (lambda d: task(d, 2)["why"].update(answer=7), "a why question needs"),
    (lambda d: task(d, 2)["why"].update(choices=["only one"]), "a why question needs"),
    (lambda d: task(d, 2)["why"].pop("because"), "a why question needs"),
    (lambda d: task(d, 2).update(id="m01-l2-unchecked"), "no app module checks this task"),
    (lambda d: task(d, 2).update(text="Find the <b>moon</b>"), "page text has markup"),
    (lambda d: task(d, 2).update(counter="unicorns"), "counts unicorns, which isn't one of the kid's counters"),
    (lambda d: task(d, 2).update(target=0), "needs a target, a whole number above 0"),
    (lambda d: task(d, 2).pop("target"), "needs a target"),
    (lambda d: task(d, 2, 1).update(counter="days-online", target=1), "counts days-online, which isn't one of the kid's"),
    (lambda d: task(d, 2).update(counter="planes-spotted"), "counts planes-spotted, which doesn't start until mission 2"),
    (lambda d: task(d, 2).update(counter=["moonspotting"]), "isn't one of the kid's counters"),
])
def test_level_rules(kit, change, pattern):
    edit_yaml(m01(kit), change)
    assert_error(kit, pattern)


def test_honor_tasks_need_no_bench_test(kit):
    edit_yaml(m01(kit), lambda d: lv(d, 3)["tasks"][2].pop("bench", None))
    assert errors(kit) == []


def test_unchecked_task_claimed_by_the_app(kit):
    p = kit / MOD / "m01_sky.py"
    p.write_text(p.read_text().replace('"m01-l3-meteors"]', '"m01-l3-meteors", "m01-l3-ghost"]'))
    assert_error(kit, "checks task m01-l3-ghost, which no mission's levels have")


def test_ready_guide_tasks_cannot_rely_on_planned_features(kit):
    def ready(d):
        d["guide"]["status"] = "ready"
        task(d, 2)["features"].append("overnight-report")
    edit_yaml(m01(kit), ready)
    assert_error(kit, "relies on overnight-report, which is still planned")


def test_draft_guide_task_counting_an_unbuilt_counter_is_a_warning(kit):
    edit_yaml(kit / "kit/logbook.yaml", lambda d: next(c for c in d["yours"] if c["id"] == "moonspotting").update(status="planned"))
    errs, warns, _ = check.run(kit, today=date(2026, 11, 28))
    assert any("counts moonspotting, which the app doesn't count yet" in w for w in warns)


def test_draft_guide_task_on_a_planned_feature_is_a_warning(kit):
    edit_yaml(m01(kit), lambda d: task(d, 2)["features"].append("overnight-report"))
    errs, warns, _ = check.run(kit, today=date(2026, 11, 28))
    assert errs == [] and any("overnight-report" in w for w in warns)


def test_parts_list_and_mission_file_agree_on_the_name(kit):
    edit_yaml(kit / "kit/parts.yaml", lambda d: d["missions"][2].update(name="Weather Wizard"))
    assert_error(kit, "mission 3 is called 'Weather Wizard', but its mission file calls it")


def test_relying_on_another_missions_level_3_idea(kit):
    """Mission 2 can't rely on prediction: Mission 1 only teaches it in its optional level 3."""
    m2 = kit / "kit/missions/02-plane-spotter.yaml"
    edit_yaml(m2, lambda d: d.update(levels=[{"level": 1, "name": "Get it working", "summary": "x", "rely_on": ["prediction"], "tasks": []}]))
    assert_error(kit, "relies on prediction, which is only introduced in mission 1's optional level 3")


def test_levels_on_a_mission_with_no_build_steps_yet(kit):
    m2 = kit / "kit/missions/02-plane-spotter.yaml"
    edit_yaml(m2, lambda d: d.update(levels=[{"level": 1, "name": "Get it working", "summary": "x", "tasks": []}]))
    assert not [e for e in errors(kit) if "build step" in e]


def test_relying_on_an_earlier_core_level_is_fine(kit):
    m2 = kit / "kit/missions/02-plane-spotter.yaml"
    edit_yaml(m2, lambda d: d.update(levels=[{"level": 1, "name": "Get it working", "rely_on": ["orbits"], "tasks": []}]))
    assert not [e for e in errors(kit) if "relies on" in e]


def test_concept_nobody_introduces(kit):
    edit_yaml(kit / "kit/concepts.yaml", lambda d: d["concepts"].append({"id": "radio-waves", "name": "Radio waves", "says": "x"}))
    assert_error(kit, "radio-waves isn't introduced by any level")


# ---------- the logbook ----------

def book(kit):
    return kit / "kit/logbook.yaml"


def mine(d, cid="moonspotting"):
    return next(c for c in d["yours"] if c["id"] == cid)


@pytest.mark.parametrize("change,pattern", [
    (lambda d: d["yours"].append(dict(mine(d))), "id is used twice"),
    (lambda d: mine(d).update(mission=13), "belongs to no mission"),
    (lambda d: mine(d).update(mission=True), "belongs to no mission"),
    (lambda d: mine(d).update(status="done"), "status should be planned or built"),
    (lambda d: mine(d).update(milestones=[15, 3]), "milestones should be whole numbers that go up"),
    (lambda d: mine(d).update(milestones=[3, 3, 5]), "milestones should be whole numbers that go up"),
    (lambda d: mine(d).update(milestones=[0, 3]), "milestones should be whole numbers that go up"),
    (lambda d: mine(d).update(milestones=[]), "milestones should be whole numbers that go up"),
    (lambda d: mine(d).update(evidence="device"), "never device"),
    (lambda d: d["station"][0].update(milestones=[10]), "only the kid's own counters have milestones"),
    (lambda d: mine(d).pop("once_per"), "once_per"),
    (lambda d: d["station"][0].pop("once_per"), "once_per"),
    (lambda d: mine(d).pop("bench"), "built counters name a bench test"),
    (lambda d: mine(d).update(bench=["test_nope"]), "names bench test test_nope"),
    (lambda d: mine(d, "planes-spotted").update(status="built", bench=["test_l1_setup_task"]), "no app module counts it"),
    (lambda d: mine(d).update(status="planned"), "still says planned; mark it built"),
    (lambda d: d["yours"].remove(mine(d)), "counts moonspotting, which kit/logbook.yaml doesn't have"),
    (lambda d: mine(d, "station-sightings").update(same_within_minutes="ten"), "same_within_minutes should be a whole number"),
])
def test_logbook_rules(kit, change, pattern):
    edit_yaml(book(kit), change)
    assert_error(kit, pattern)

# ---------- the public site ----------

class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hrefs, self.ids = [], set()

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get("id"):
            self.ids.add(a["id"])
        if tag == "a" and a.get("href"):
            self.hrefs.append(a["href"])


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    out = tmp_path_factory.mktemp("dist")
    build_site.build(out)
    return out


def test_site_has_every_page(site):
    names = {str(p.relative_to(site)) for p in site.rglob("*.html")}
    assert {"index.html", "guide/index.html", "guide/m01.html"} <= names
    assert (site / ".nojekyll").exists()


def test_site_keeps_private_things_private(site):
    text = "".join(p.read_text() for p in site.rglob("*.html")).lower()
    for secret in ("pricing model", "gross margin", "shipping quote", *PRIVATE):
        assert secret.lower() not in text, secret
    assert not re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", text), "no email addresses on the public site"


def test_guide_lists_every_box_part_and_no_shipping(site):
    html = (site / "guide/m01.html").read_text()
    parts = yaml.safe_load((ROOT / "kit/parts.yaml").read_text())
    for r in next(m for m in parts["missions"] if m["mission"] == 1)["rows"]:
        if "id" not in r:
            continue
        name = build_site.e(r["name"])
        assert (name in html) == (r.get("kind") != "shipping"), r["id"]


def test_guide_steps_are_anchored_and_link_to_prefilled_issues(site):
    p = Links()
    p.feed((site / "guide/m01.html").read_text())
    steps = yaml.safe_load(m01_src().read_text())["guide"]["steps"]
    for s in steps:
        assert s["id"] in p.ids
    issues = [h for h in p.hrefs if "issues/new" in h]
    assert len(issues) == 2 * len(steps)
    for h in issues:
        q = parse_qs(urlparse(h).query)
        assert q["labels"][0].startswith("feedback,") and q["title"][0].startswith("[m01-s")
        assert "Kit version:" in q["body"][0]


def m01_src():
    return ROOT / "kit/missions/01-sky-command.yaml"


def test_guide_internal_links_resolve(site):
    for page in site.rglob("*.html"):
        p = Links()
        p.feed(page.read_text())
        for h in p.hrefs:
            if h.startswith(("http://", "https://", "mailto:", "#")):
                continue
            target = (page.parent / h.split("#")[0]).resolve()
            if target.is_dir():
                target = target / "index.html"
            assert target.exists(), f"{page.relative_to(site)} links to missing {h}"


def test_buy_links_are_https(site):
    p = Links()
    p.feed((site / "guide/m01.html").read_text())
    buys = [h for h in p.hrefs if "github.com" not in h and h.startswith("http")]
    assert buys and all(h.startswith("https://") for h in buys)


def test_kid_page_has_all_twelve_missions(site):
    html = (site / "index.html").read_text()
    assert "/*POWERS*/" not in html
    for f in sorted((ROOT / "kit/missions").glob("*.yaml")):
        assert yaml.safe_load(f.read_text())["name"] in html


def test_kid_page_script_cannot_be_closed_by_kit_text(tmp_path, monkeypatch):
    missions = [yaml.safe_load(p.read_text()) for p in sorted((ROOT / "kit/missions").glob("*.yaml"))]
    missions[0]["page"]["fact"] = "</script><script>alert(1)</script>"
    out = build_site.kid_page(missions)
    assert "</script><script>alert(1)" not in out


def test_rebuild_removes_withdrawn_pages(tmp_path):
    (tmp_path / "guide").mkdir()
    (tmp_path / "guide" / "m07.html").write_text("old")
    build_site.build(tmp_path)
    assert not (tmp_path / "guide" / "m07.html").exists()


def test_build_refuses_to_wipe_an_unexpected_folder(tmp_path):
    (tmp_path / "important.txt").write_text("keep")
    with pytest.raises(SystemExit):
        build_site.build(tmp_path)
    assert (tmp_path / "important.txt").read_text() == "keep"


def test_kid_page_is_a_full_standards_document(site):
    head = (site / "index.html").read_text()[:200].lower()
    assert head.startswith("<!doctype html>") and '<html lang="en">' in head


@pytest.mark.parametrize("text", ["<b>wow</b>", "Tom &amp; Jerry", "a > b", "&#60;script"])
def test_kit_page_text_must_be_plain(kit, text):
    edit_yaml(m01(kit), lambda d: d["page"].update(fact=text))
    assert_error(kit, "page text has markup")


def test_mission_number_outside_range(kit):
    shutil.copy(m01(kit), kit / "kit/missions/13-extra.yaml")
    edit_yaml(kit / "kit/missions/13-extra.yaml", lambda d: d.update(mission=13, features=[], guide={}))
    assert_error(kit, "13 isn't a whole number from 1 to 12")


@pytest.mark.parametrize("src,counts", [
    ("import pytest\n\n@pytest.mark.skipif(False, reason='x')\ndef test_ghost():\n    pass\n", True),
    ("import pytest\n\n@pytest.mark.parametrize('m', ['skip-ahead'])\ndef test_ghost(m):\n    pass\n", True),
    ("async def test_ghost():\n    pass\n", True),
    ("import pytest\npytestmark = pytest.mark.skip\n\ndef test_ghost():\n    pass\n", False),
    ("import pytest\n\ndef test_ghost():\n    pytest.skip('later')\n", False),
    ("import pytest\n\n@pytest.mark.skip\nclass TestG:\n    def test_ghost(self):\n        pass\n", False),
    ("class TestG:\n    def __init__(self):\n        pass\n\n    def test_ghost(self):\n        pass\n", False),
])
def test_bench_tests_match_what_pytest_runs(kit, src, counts):
    (kit / "bench/test_ghost.py").write_text(src)
    edit_yaml(m01(kit), lambda d: step(d).update(bench=["test_ghost"]))
    errs = errors(kit)
    assert (not any("test_ghost" in e for e in errs)) == counts, errs


def test_aliased_registration_counts(kit):
    p = kit / MOD / "__init__.py"
    p.write_text("from . import m01_sky as sky\n\nMANIFESTS: list = [sky.MANIFEST]\n")
    assert errors(kit) == []


@pytest.mark.parametrize("name,text,bad", [
    ("kiosk.sh", "chromium-browser --kiosk \\\n  --autoplay-policy=no-user-gesture-required \\\n  http://localhost:8080\n", False),
    ("setup.sh", "sudo apt install -y chromium-browser\n", False),
    ("kiosk2.sh", "chromium --x='#' --autoplay-policy=no-user-gesture-required http://localhost:8080\n", False),
    ("kiosk3.sh", "exec /usr/bin/chromium --kiosk http://localhost:8080\n", True),
    ("start-center.sh", "chromium --kiosk http://localhost:8080\n", True),
    ("kiosk/start.sh", "chromium-browser --kiosk http://localhost:8080  # --autoplay-policy=no-user-gesture-required\n", True),
    ("skywave.service", "ExecStart=/usr/bin/chromium --autoplay-policy=no-user-gesture-required --kiosk http://localhost:8080\n", False),
    ("kiosk-notes.md", "chromium needs a flag\n", False),
])
def test_kiosk_rule(kit, name, text, bad):
    f = kit / "apps" / name
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text)
    assert any("autoplay-policy" in e for e in errors(kit)) == bad


def test_build_ignores_finder_files_and_refuses_nested_strangers(tmp_path):
    build_site.build(tmp_path)
    (tmp_path / ".DS_Store").write_text("x")
    build_site.build(tmp_path)                                      # fine: Finder's file
    (tmp_path / "guide" / "family-notes.txt").write_text("keep")
    with pytest.raises(SystemExit):
        build_site.build(tmp_path)
    assert (tmp_path / "guide" / "family-notes.txt").exists()


def test_broken_kit_leaves_the_old_site(tmp_path, monkeypatch):
    build_site.build(tmp_path)
    monkeypatch.setattr(build_site, "load", lambda: (_ for _ in ()).throw(yaml.YAMLError("bad kit")))
    with pytest.raises(yaml.YAMLError):
        build_site.build(tmp_path)
    assert (tmp_path / "guide" / "m01.html").exists()


def test_from_pytest_import_mark_skip_is_seen(kit):
    (kit / "bench/test_ghost.py").write_text("from pytest import mark\n\n@mark.skip\ndef test_ghost():\n    pass\n")
    edit_yaml(m01(kit), lambda d: step(d).update(bench=["test_ghost"]))
    assert_error(kit, "names bench test test_ghost")


def test_skipif_true_is_a_skip(kit):
    (kit / "bench/test_ghost.py").write_text("import pytest\n\n@pytest.mark.skipif(True, reason='x')\ndef test_ghost():\n    pass\n")
    edit_yaml(m01(kit), lambda d: step(d).update(bench=["test_ghost"]))
    assert_error(kit, "names bench test test_ghost")


@pytest.mark.parametrize("field,value,msg", [
    ("name", 'Sky "Command', "page text has markup"),
    ("color", 'red"><img src=x>', "color should be a hex color"),
    ("icon", 'moon" onload="x', "icon should be a plain icon name"),
])
def test_kit_values_that_land_in_attributes(kit, field, value, msg):
    edit_yaml(m01(kit), lambda d: d.update({field: value}))
    assert_error(kit, msg)


def test_render_error_leaves_the_old_site(tmp_path, monkeypatch):
    build_site.build(tmp_path)
    real = build_site.load

    def broken():
        parts, features, missions = real()
        del missions[0]["page"]["fact"]
        return parts, features, missions
    monkeypatch.setattr(build_site, "load", broken)
    with pytest.raises(KeyError):
        build_site.build(tmp_path)
    assert (tmp_path / "guide" / "m01.html").exists() and (tmp_path / "index.html").exists()


# ---------- levels on the site ----------

def test_guide_lists_the_levels_and_how_each_task_is_checked(site):
    g = (site / "guide/m01.html").read_text()
    assert "<h2>Three levels</h2>" in g and 'href="m01-book.html"' in g
    for words in ("Command Center checks it", "Checked against the real sky", "The kid predicts first", "On the kid's honor",
                  "needs a clear sky", "Any two earn the star", "No shower peak coming up?"):
        assert words in g, words


def book_screen(site):
    """The on-screen copy of the book (the print copies repeat the same pages in other orders)."""
    b = (site / "guide/m01-book.html").read_text()
    return b, b.split('<div class="screen-pages noprint">', 1)[1].split('<div class="print-booklet">', 1)[0]


def test_mission_book_has_the_build_steps_levels_field_notes_and_patches(site):
    b, screen = book_screen(site)
    assert screen.count('class="page"') == 16                              # a multiple of 4: one folded stack
    assert screen.count('class="bstep"') == 10 and screen.count("Check it works:") == 10
    assert screen.count("Date I earned this star") == 3 and "Peel the clear film" in screen
    assert screen.count("<h2>Field notes</h2>") == 2 and "My patch collection" in screen
    assert screen.count("Glue your Mission") == 11                          # Mission 1's own patch is printed in place
    assert "@page{size:letter landscape" in b and "dental floss" in b and "flipping on the short edge" in b
    assert "Raspberry Pi 5" in screen and "$" not in screen                 # the box list, never prices


@pytest.mark.parametrize("n", [4, 8, 16, 20])
def test_booklet_order_folds_into_a_book(n):
    sides = build_site.booklet_order(n)
    assert len(sides) == n // 2 and sorted(p for side in sides for p in side) == list(range(1, n + 1))
    assert all(a + b == n + 1 for a, b in sides)                            # facing pages on a sheet side
    assert sides[0] == (n, 1) and sides[1] == (2, n - 1)                    # outside sheet: back and front covers


def test_later_missions_end_with_a_patch_to_cut_out(site):
    parts, features, missions = build_site.load()
    m2 = dict(missions[1])
    m2["guide"] = {"grown_up_prep": "x", "steps": [{"title": "Trim the antenna", "who": "kid", "minutes": 10, "text": "Cut it.", "check": "It's 6.9 cm."}]}
    pages = build_site.book_pages(m2, parts, missions)
    assert len(pages) % 4 == 0
    assert "Cut out your patch along the dashed line" in pages[-1] and "PLANE SPOTTER" in pages[-1]   # the back cover
    assert "back of your patch" in pages[-2] and "Earned" in pages[-2]                   # cutting it out loses nothing
    assert 'class="patch-spot"' in pages[-1] and 'class="patch-spot back"' in pages[-2]  # same place on both sides
    assert "My patch collection" not in "".join(pages)


def test_guide_page_prints_for_grown_ups(site):
    g = (site / "guide/m01.html").read_text()
    assert 'href="m01-book.html"' in g and "Print this guide" in g
    assert ".photo,.noprint,.badges{display:none!important}" in g


def test_kid_page_shows_levels_for_missions_that_have_them(site):
    page = (site / "index.html").read_text()
    data = json.loads(re.search(r"const POWERS = (\[.*?\]);\n", page).group(1).replace("<\\/", "</"))
    assert [l["name"] for l in data[0]["levels"]] == ["Get it working", "Figure it out", "Push it further"]
    assert all(p["levels"] == [] for p in data[1:])
    assert "stickers" not in page and "printed at home" in page and "Your logbook" in page


def test_book_pages_are_rebuilt_safely(tmp_path):
    out = tmp_path / "dist"
    build_site.build(out)
    build_site.build(out)                              # its own book page is no surprise the second time
    assert (out / "guide/m01-book.html").exists()


def test_kid_page_escapes_kit_text_even_without_the_check():
    """check.py keeps kit text plain; the builder escapes it anyway, so a slip can't put markup on the page."""
    parts, features, missions = build_site.load()
    bad = [dict(m) for m in missions]
    bad[0] = bad[0] | {"page": bad[0]["page"] | {"pitch": '<img src=x onerror="alert(1)">'}}
    page = build_site.kid_page(bad)
    assert "<img src=x" not in page and "&lt;img src=x onerror=&quot;alert(1)&quot;&gt;" in page


def test_book_escapes_who(site):
    parts, features, missions = build_site.load()
    m = dict(missions[0]); g = dict(m["guide"]); st = dict(g["steps"][0]); st["who"] = "<em>helper</em>"
    g["steps"] = [st] + g["steps"][1:]; m["guide"] = g
    assert "<em>helper</em>" not in "".join(build_site.book_pages(m, parts, missions))


def test_step_who_must_be_known(kit):
    edit_yaml(m01(kit), lambda d: step(d).update(who="robot"))
    assert_error(kit, "who should be kid, grown-up, grown-up helps or together")


def test_kid_page_calendar_matches_command_center(monkeypatch):
    """The public page shows the demo week's sparkles as a fixed list; this keeps it equal to what Command
    Center works out from the same demo date and recorded forecast."""
    from datetime import datetime
    monkeypatch.setenv("SKYWAVE_DEMO", "1")
    from skywave_center import server
    from skywave_center.missions import m01_sky
    root = Path(__file__).parents[1]
    page = (root / "site/templates/kid.html").read_text()
    shown = json.loads(re.search(r"const SKY_NIGHTS = (\{.*?\});", page).group(1))
    now = datetime.fromisoformat((root / "apps/demo-data/now.txt").read_text().strip())
    cal = m01_sky.calendar_screen(server.settings(), now)
    assert shown == {d["date"]: d["mark"] for d in cal["days"] if d["mark"]}


# ---------- the crate guide and the kid page: for sharing, not selling ----------

def money_in(html, label):
    m = re.search(r"<b>(\$[\d,]+)</b><span>" + re.escape(label), html)
    return m and m.group(1)


def test_crate_guide_has_a_box_for_every_mission_with_its_real_total(site):
    html = (site / "crate.html").read_text()
    parts, features, missions = build_site.load()
    year = 0
    for m in missions:
        n = m["mission"]
        rows = build_site.box_rows(parts, n)
        cost = build_site.box_cost(rows)
        year += cost
        box = html[html.index(f'id="box-{n}"'):]
        box = box[:box.index("</details>")]
        assert f"<b>{build_site.usd(cost, False)}</b>" in box, n
        for r in rows:                                            # every part and shipping row is on its list
            if r.get("kind") in ("part", "shipping"):
                assert build_site.e(r["name"]) in box, (n, r["id"])
    assert money_in(html, "parts for the whole year") == build_site.usd(year, False)


def test_each_store_order_adds_up(site):
    html = (site / "crate.html").read_text()
    for table in re.findall(r'<div class="order"><table><tbody>(.*?)</tbody>', html):
        for block in re.split(r'(?=<tr class="store">)', table)[1:]:
            total = float(re.search(r'<th class="num">\$([\d,.]+)</th>', block).group(1).replace(",", ""))
            items = [float(x.replace(",", "")) for x in re.findall(r'<td class="num">\$([\d,.]+)', block)]
            assert abs(sum(items) - total) < 0.01, block[:120]


def test_order_ahead_follows_the_slowest_store():
    parts = build_site.load()[0]
    stores = parts["stores"]
    assert build_site.ahead(build_site.box_lead(build_site.box_rows(parts, 4), stores)) == "order 3 weeks ahead"   # RAK, 21 days
    assert build_site.ahead(build_site.box_lead(build_site.box_rows(parts, 6), stores)) == "order 8 weeks ahead"   # the V4L
    assert build_site.ahead(0) == "nothing to order ahead" and build_site.ahead(5) == "order a week ahead"


def test_the_kid_page_and_crate_guide_agree_on_costs(site):
    kid, crate = (site / "index.html").read_text(), (site / "crate.html").read_text()
    year = money_in(crate, "parts for the whole year")
    assert f'class="amt">{year}<small> a year' in kid
    box1 = money_in(crate, "Box 1, the Command Center")
    assert f"Box 1, the Command Center: {box1}" in kid
    assert "<!--" not in re.sub(r"<!--[^>]*?-->", "", kid.split("<script")[0]).replace("<!-- ", "")  # every placeholder filled
    for k in ("YEAR", "BOX1", "BIGGEST", "TYPICAL"):
        assert f"<!--{k}-->" not in kid
    for k in ("YEAR", "TILES", "BOXES", "SAVE", "TESTS", "PLANNED", "BOOKS", "SHIP"):
        assert f"<!--{k}-->" not in crate


@pytest.mark.parametrize("page", ["index.html", "crate.html"])
def test_nothing_on_the_shared_pages_is_selling_or_says_where_we_live(site, page):
    html = (site / page).read_text()
    for words in ("I want this one", "Best value", "/month", "Mission pass", "suggested price", "Skip or cancel", "installments",
                  "radio ships", "ships with", "sealed in the box", "pre-loaded", "ask us", *PRIVATE):
        assert not re.search(whole_word(words), html.lower()), words


def whole_word(w: str) -> str:
    """A regex for w that won't match inside a longer word, but still matches 'name@' at the start of an address."""
    w = w.lower()
    return (r"(?<!\w)" if w[:1].isalnum() else "") + re.escape(w) + (r"(?!\w)" if w[-1:].isalnum() else "")


@pytest.mark.parametrize("page", ["index.html", "crate.html"])
def test_make_only_ever_means_making_the_crate(site, page):
    """Open Crates' words: a grown-up makes the crate (orders, prints, packs), a kid builds what's in it, and someone
    designs a crate. 'Make' never means anything else on the pages families read."""
    text = re.sub(r"(?s)<(script|style)\b.*?</\1>", " ", (site / page).read_text())
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text))
    loose = [m.group(0) for m in re.finditer(r"(?i)\b(make|makes|making|made|maker|makers)\b.{0,24}", text)
             if not re.match(r"(?i)(make|makes|making) the crates?\b", m.group(0))]
    assert not loose, loose


def test_whole_word_matches_an_address_prefix_but_not_inside_words():
    assert re.search(whole_word("pat@"), "mail pat@example.test") and not re.search(whole_word("pat@"), "spat@x")
    assert re.search(whole_word("64105"), "zip 64105.") and not re.search(whole_word("64105"), "1641059")


@pytest.mark.skipif(not PRIVATE, reason="no .private-words file in this copy")
def test_no_private_words_anywhere_in_the_repo():
    import subprocess
    files = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=ROOT, capture_output=True,
                           check=True).stdout.decode().split("\0")
    found = []
    for name in filter(None, files):
        path = ROOT / name
        if not path.is_file():
            continue
        text = path.read_bytes().decode("utf-8", "ignore").lower()
        found += [f"{name}: {w}" for w in PRIVATE if re.search(whole_word(w), text)]
    assert not found, found


def test_crate_guide_escapes_kit_text():
    parts, features, missions = build_site.load()
    parts["missions"][0]["rows"][0]["name"] = '<img src=x onerror=alert(1)>'
    parts["stores"]["pishop"]["name"] = '"><script>alert(2)</script>'
    out = build_site.crate_page(parts, features, missions)
    assert "<img src=x" not in out and "<script>alert(2)" not in out


def test_a_part_from_an_unknown_store_is_an_error(kit):
    edit_yaml(kit / "kit/parts.yaml", lambda d: d["missions"][0]["rows"][0].update(store="corner-shop"))
    assert_error(kit, r"m01-pi5 comes from store 'corner-shop'")


def test_a_store_needs_its_delivery_days(kit):
    edit_yaml(kit / "kit/parts.yaml", lambda d: d["stores"]["rak"].update(days=[21, 15]))
    assert_error(kit, r"store rak needs days")


def test_parts_bought_with_an_earlier_box_count_there_and_show_where_they_went(site):
    parts, _, _ = build_site.load()
    early = [r for pm in parts["missions"] for r in pm["rows"] if r.get("buy_with")]
    assert len(early) == 4
    box1 = build_site.box_rows(parts, 1)
    assert sum(r.get("for_box") is not None for r in box1) == 4
    assert all(r["id"] not in {x["id"] for x in build_site.box_rows(parts, 2)} for r in early if r["id"].startswith("m02"))
    html = (site / "crate.html").read_text()
    box2 = html[html.index('id="box-2"'):]
    box2 = box2[:box2.index("</details>")]
    assert "Already bought with an earlier box" in box2 and "(with Box 1)" in box2
    assert "(for Box 11)" in html[html.index('id="box-1"'):html.index('id="box-2"')]


def test_a_part_bought_with_a_later_box_is_an_error(kit):
    edit_yaml(kit / "kit/parts.yaml", lambda d: d["missions"][1]["rows"][1].update(buy_with=5))
    assert_error(kit, r"bought with mission 5; that has to be an earlier mission")


def test_the_crate_guide_says_where_things_stand(site):
    html = (site / "crate.html").read_text()
    assert re.search(r"Box 1 is ready to build: parts, mission book, and \d+ of its \d+ software features", html)
    assert "Boxes 2–12 have their parts lists" in html
    assert "out of stock" in html.lower()                       # a part that can't be bought today says so on its row


def test_the_pages_point_at_the_public_repo_and_its_licenses(site):
    for page in ("index.html", "crate.html"):
        assert 'href="https://github.com/opencrates/skywave"' in (site / page).read_text(), page
        assert 'Skywave is an <a href="https://opencrates.org/">Open Crate</a>' in (site / page).read_text(), page
    crate = (site / "crate.html").read_text()
    assert "MIT-licensed" in crate and "CC BY-SA" in crate
    assert (ROOT / "LICENSE").read_text().startswith("MIT License")
    assert "Attribution-ShareAlike 4.0" in (ROOT / "LICENSE-content").read_text()



def test_fine_print_shows_once_on_the_crate_guide_only(tmp_path):
    """The parts-and-steps disclaimer lives in kit/disclaimer.yaml and appears once, beside the shopping lists."""
    build_site.build(tmp_path)
    d = yaml.safe_load((ROOT / "kit/disclaimer.yaml").read_text())
    text = d["text"].format(age=d["age"])
    crate = (tmp_path / "crate.html").read_text()
    assert crate.count(build_site.e(text)) == 1
    for claim in ("recommendations only", "mistakes", "supervise", "Suggested age", "no warranty", "Nothing is sold"):
        assert claim in text
    for f in tmp_path.rglob("*.html"):
        if f.name != "crate.html":
            assert "recommendations only" not in f.read_text(), f


def test_every_page_carries_the_review_loader_that_stays_off_for_visitors(tmp_path):
    """Review mode (hub README): one tiny loader per page, which only loads the hub's review.js after ?edit, and which
    names a real kit file as the source of each page's words, so review notes lead back to kit/, not site/dist."""
    import json as _json
    build_site.build(tmp_path)
    pages = sorted(tmp_path.rglob("*.html"))
    assert pages
    for f in pages:
        text = f.read_text()
        assert text.count('k="oc-review"') == 1, f
        tag = text[text.index('<script>(function(){try{var q=new URLSearchParams'):]
        tag = tag[:tag.index("</script>")]
        assert 'if(localStorage.getItem(k)!=="1")return;' in tag            # visitors stop here
        assert tag.index("return;") < tag.index("createElement")
        cfg = _json.loads(re.search(r"var c=(\{.*?\}),s=", tag)[1])
        assert cfg["src"] == "https://opencrates.org/review.js"
        assert cfg["repo"] == "opencrates/skywave"
        rel = f.relative_to(tmp_path).as_posix()
        source = cfg["kit"].split(";")[0].split(",")[0].split(" and ")[0]
        assert (build_site.ROOT / source).exists(), (rel, source)
        for pattern, hint in _json.loads(cfg["ids"]):
            re.compile(pattern)
            assert hint.startswith("kit/")
        assert text.index('k="oc-review"') > text.rfind("<body") or "<body" not in text


def test_review_loader_goes_before_the_end_of_any_page():
    assert build_site.with_review_loader("crate.html", "<html><body>x</body></html>").endswith("</script></body></html>")
    assert build_site.with_review_loader("index.html", "<html>x</html>").endswith("</script></html>")
    assert build_site.with_review_loader("index.html", "x").endswith("</script>")
    assert build_site.review_source("guide/m01-book.html").endswith(", levels (its parts list: kit/parts.yaml)")
    assert build_site.review_source("guide/m99.html") == "kit/missions/, guide"
    assert build_site.review_source("other.html") == "kit/"


# ---------- grown-up prep time (kit/missions prep:) ----------

def _missions():
    return build_site.load()[2]


def test_every_box_says_how_long_the_grown_ups_prep_takes():
    """prep: is the one place a box's prep time lives: whole minutes, honest about being an estimate, plain words."""
    missions = _missions()
    assert len(missions) == 12
    for m in missions:
        p = m.get("prep")
        assert isinstance(p, dict), m["mission"]
        assert isinstance(p["minutes"], int) and 5 <= p["minutes"] <= 240, m["mission"]
        assert isinstance(p["timed"], bool), m["mission"]
        assert p["what"].strip().endswith(".") and not re.search(r"[<>`]", p["what"]), m["mission"]
        assert re.search(r"\border\b|\borders\b", p["what"]) and "pack the box" in p["what"], m["mission"]


def test_prep_shows_as_an_estimate_until_a_family_times_it():
    m = {"prep": {"minutes": 45, "timed": False, "what": "x."}}
    assert build_site.prep_time(m) == "about 45 min (estimate)"
    m["prep"]["timed"] = True
    assert build_site.prep_time(m) == "about 45 min"
    assert build_site.prep_average([{"prep": {"minutes": 40}}, {"prep": {"minutes": 52}}]) == 45   # 46 → nearest 5
    assert build_site.prep_average([{"prep": {"minutes": 60}}, {"prep": {"minutes": 70}}]) == 65


def test_the_pages_show_each_boxs_prep_exactly_as_the_kit_says(site):
    """The drift check: change a box's prep in kit/missions and every page that shows it changes with it."""
    missions = _missions()
    crate = (site / "crate.html").read_text()
    kid = (site / "index.html").read_text()
    for m in missions:
        n, p = m["mission"], m["prep"]
        box = crate[crate.index(f'id="box-{n}"'):]
        box = box[:box.index("</details>")]
        assert f"about {p['minutes']} min of prep" in box, n
        assert html.escape(p["what"]) in box and build_site.prep_time(m) in box, n
        powers = json.loads(re.search(r"const POWERS = (\[.*?\]);\n", kid)[1])
        assert powers[n - 1]["n"] == n and powers[n - 1]["prep"] == html.escape(build_site.prep_time(m)), n
        guide = site / f"guide/m{n:02d}.html"
        if guide.exists():
            assert html.escape(p["what"]) in guide.read_text(), n
    avg = build_site.prep_average(missions)
    assert f"<b>{avg} min</b><span>your prep for a typical box" in crate


# ---------- light and dark (tools/theme.py) ----------

def test_every_page_has_one_theme_toggle_and_its_script_in_the_head(site):
    pages = sorted(site.rglob("*.html"))
    assert pages
    for f in pages:
        text = f.read_text()
        assert "<!--THEME-->" not in text, f
        assert text.count('class="oc-theme"') == 1, f
        assert text.count('value="light"') == 1 and text.count('value="dark"') == 1, f
        head = text[:text.index("<title")]
        assert 'localStorage.getItem(k)' in head and '"oc-theme"' in head, f      # runs before anything is drawn


def test_every_page_has_dark_colors_for_the_device_and_for_a_pick(site):
    for f in sorted(site.rglob("*.html")):
        text = f.read_text()
        assert re.search(r"prefers-color-scheme: ?dark\) ?\{ ?:root:not\(\[data-theme=light\]\)", text), f
        assert re.search(r":root\[data-theme=dark\] ?\{", text), f


def test_with_theme_needs_one_mark_and_a_title():
    theme = _load("theme")
    good = "<html><head><title>t</title></head><body><!--THEME--></body></html>"
    out = theme.with_theme(good)
    assert out.index(theme.HEAD) < out.index("<title") and theme.TOGGLE in out
    for bad in ("<title>t</title>no mark", "<title>t</title><!--THEME--><!--THEME-->", "<!--THEME--> but no title"):
        with pytest.raises(ValueError):
            theme.with_theme(bad)


# ---------- mission cards: short, with more on demand, and a list to jump to any of them ----------

def test_each_mission_has_a_card_to_jump_to_with_its_details_folded_away(site):
    kid = (site / "index.html").read_text()
    missions = _missions()
    assert '<a href="#mission-${p.n}">' in kid and 'id="mission-${p.n}"' in kid   # drawn by the page's script; e2e checks all 12
    assert 'class="more"' in kid and "location.hash" in kid


def test_each_boxs_prep_counts_the_orders_its_parts_list_really_needs():
    """'Place 3 orders' has to stay true when kit/parts.yaml changes: one order per store with nothing local about it
    (a hardware-store trip, your printer, things already at home and fees are not orders)."""
    local = {"hardware", "print", "print3d", "custom", "home", "fees", "printables"}
    parts, _, missions = build_site.load()
    for m in missions:
        n = m["mission"]
        stores = {r["store"] for r in build_site.box_rows(parts, n) if r.get("kind") == "part" and not r.get("for_box")}
        stores |= {r["store"] for pm in parts["missions"] if pm["mission"] != n for r in pm["rows"]
                   if "id" in r and r.get("kind") == "part" and r.get("buy_with") == n}
        orders = len(stores - local)
        said = re.search(r"Place (\d+) orders?", m["prep"]["what"])
        assert (int(said[1]) if said else 0) == orders, (n, orders, m["prep"]["what"])
        assert ("hardware" in stores) == ("hardware-store trip" in m["prep"]["what"]), n


def test_the_hubs_copy_of_the_theme_code_matches_this_one():
    """The hub (opencrates.github.io) carries the theme script and toggle by hand; tools/theme.py says to keep them in
    step. Runs when the hub sits next to this repo, as it does in the Open Crates workspace."""
    hub = ROOT.parent / "opencrates.github.io" / "index.html"
    if not hub.exists():
        pytest.skip("the hub repo isn't checked out next to this one")
    theme, text = _load("theme"), hub.read_text()
    assert theme.JS in text and theme.CSS in text and theme.TOGGLE in text


def test_check_runs_the_checks_named_in_crate_yaml(tmp_path):
    """The wrapper must not hard-code Skywave's rules: kit/crate.yaml `checks:` decides what runs."""
    import shutil
    import yaml as _yaml
    shutil.copytree(ROOT / "kit", tmp_path / "kit")
    f = tmp_path / "kit/crate.yaml"
    d = _yaml.safe_load(f.read_text())
    d["checks"] = ["tools/missing.py"]
    f.write_text(_yaml.safe_dump(d))
    errors, _, _ = check.run(tmp_path)
    assert any("tools/missing.py" in e for e in errors), errors


def test_a_rebuild_over_the_card_the_ci_wrote_still_works(tmp_path):
    """CI writes crate.json into the built site; a second build into the same folder must not call it a stray file."""
    build_site.build(tmp_path)
    (tmp_path / "crate.json").write_text("{}")
    build_site.build(tmp_path)
    assert (tmp_path / "index.html").exists()


def test_a_kit_the_review_loader_cant_read_leaves_the_old_site_alone(tmp_path, monkeypatch):
    """The loader needs `repo` in kit/crate.yaml; if that's wrong the build stops before it deletes the published site."""
    build_site.build(tmp_path)
    before = (tmp_path / "index.html").read_text()

    def broken(root):
        raise ValueError("kit/crate.yaml needs repo: owner/name")
    monkeypatch.setattr(build_site, "_load_kit", broken)
    with pytest.raises(ValueError, match="repo"):
        build_site.build(tmp_path)
    assert (tmp_path / "index.html").read_text() == before


def test_a_missing_fine_print_stops_the_build(monkeypatch):
    monkeypatch.setattr(build_site, "_disclaimer_html", lambda root: "")
    with pytest.raises(FileNotFoundError, match="disclaimer.yaml"):
        build_site.disclaimer_html()
