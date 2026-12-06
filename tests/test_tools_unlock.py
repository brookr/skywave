"""Unlock codes: one per mission, in the kit, the same for every kid, and printed in each mission book."""
import re
import shutil
from datetime import date
from pathlib import Path

import pytest
import yaml

from tools import build_site, check

ROOT = Path(__file__).resolve().parents[1]
KIT = [yaml.safe_load(p.read_text()) for p in sorted((ROOT / "kit/missions").glob("*.yaml"))]


def test_every_mission_but_the_first_has_its_own_numeric_code():
    codes = {m["mission"]: m["unlock"]["code"] for m in KIT if m["mission"] != 1}
    assert sorted(codes) == list(range(2, 13))
    assert all(re.fullmatch(r"\d{3,6}", c) for c in codes.values())
    assert len(set(codes.values())) == len(codes)
    assert "unlock" not in KIT[0]


def test_codes_are_the_missions_key_numbers():
    codes = {m["mission"]: m["unlock"]["code"] for m in KIT if m["mission"] != 1}
    assert codes[2] == "1090" and codes[3] == "433" and codes[4] == "915" and codes[9] == "1694"


def test_the_checker_passes_the_real_kit():
    errs, _, _ = check.run(ROOT)
    assert not [x for x in errs if "unlock" in x]


def mission_file(kit, n):
    return next((kit / "kit/missions").glob(f"{n:02d}-*.yaml"))


@pytest.mark.parametrize("n,change,pattern", [
    (3, lambda d: d["unlock"].update(code="1090"), "already mission 2's"),
    (2, lambda d: d["unlock"].update(code="SKY-1"), "3 to 6 digits"),
    (2, lambda d: d["unlock"].update(code=1090), "3 to 6 digits"),
    (2, lambda d: d.pop("unlock"), "3 to 6 digits"),
    (2, lambda d: d["unlock"].update(why=" "), "where the code's number comes from"),
    (1, lambda d: d.update(unlock={"code": "123", "why": "x"}), "mission 1 has an unlock block"),
    (2, lambda d: d.update(unlock="1090"), "unlock should be a block"),
    (2, lambda d: d["unlock"].update(hardware="usb-dongle"), "isn't one Command Center can look for"),
])
def test_the_checker_catches_bad_codes(tmp_path, n, change, pattern):
    for d in ("kit", "bench", "apps/center/skywave_center/missions"):
        shutil.copytree(ROOT / d, tmp_path / d, ignore=shutil.ignore_patterns("__pycache__"))
    (tmp_path / "tools").mkdir()
    shutil.copy(ROOT / "tools/skywave_checks.py", tmp_path / "tools/skywave_checks.py")
    f = mission_file(tmp_path, n)
    doc = yaml.safe_load(f.read_text())
    change(doc)
    f.write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True))
    errs = check.run(tmp_path, today=date(2026, 11, 28))[0]
    assert any(pattern in e for e in errs), errs


def test_a_mission_book_ends_its_first_chapter_with_the_code():
    parts, _, missions = build_site.load()
    m = next(x for x in missions if x["mission"] == 2)
    m["guide"] = {"status": "draft", "grown_up_prep": "x", "steps": [
        {"id": "m02-s01", "title": "Look", "who": "kid", "minutes": 5, "text": "t", "check": "c"}]}
    pages = build_site.book_pages(m, parts, missions)
    code_page = next(i for i, p in enumerate(pages) if "Your mission code" in p)
    first_step = next(i for i, p in enumerate(pages) if "bstep" in p)
    assert code_page < first_step                     # the reveal comes before any building
    assert "<b>1</b><b>0</b><b>9</b><b>0</b>" in pages[code_page]
    assert "1090 MHz" in pages[code_page]
    assert "Plugged in" in pages[code_page]


def test_mission_one_book_has_no_code_page():
    parts, _, missions = build_site.load()
    m = next(x for x in missions if x["mission"] == 1)
    assert not any("Your mission code" in p for p in build_site.book_pages(m, parts, missions))

