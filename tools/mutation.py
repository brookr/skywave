"""Mutation testing for the Command Center app: change the code in small ways and check a test notices.

    uv run python tools/mutation.py            # all of skywave_center
    uv run python tools/mutation.py alarm gear # just these modules

mutmut wants code under src/, so this stages a copy in .mutation/ (git-ignored) with the app at
src/skywave_center, runs mutmut there against tests/ and bench/, and prints every mutant that survived.
A survivor is a real change to the code that every test still passed: either a missing test, or code
that doesn't matter. Each one gets a test, or a comment saying why it's harmless.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STAGE = ROOT / ".mutation"

CONFTEST = '''"""Staged copy for mutation testing: same demo setup as the repo's conftest.py."""
import os
from datetime import datetime
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
os.environ["SKYWAVE_DEMO"] = "1"
os.environ["SKYWAVE_NOW"] = (HERE / "demo-data" / "now.txt").read_text().strip()


@pytest.fixture
def demo_now():
    return datetime.fromisoformat(os.environ["SKYWAVE_NOW"])
'''


def stage(modules: list[str]) -> None:
    if STAGE.exists():
        shutil.rmtree(STAGE)
    ign = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(ROOT / "apps/center/skywave_center", STAGE / "src/skywave_center", ignore=ign)
    shutil.copytree(ROOT / "apps/center/ui", STAGE / "src/ui")                      # server.py serves ../ui
    shutil.copytree(ROOT / "apps/demo-data", STAGE / "demo-data")                   # feeds.py reads ../../demo-data
    shutil.copytree(ROOT / "bench", STAGE / "bench", ignore=ign)
    shutil.copytree(ROOT / "tests", STAGE / "tests", ignore=shutil.ignore_patterns("__pycache__", "test_tools*.py"))
    (STAGE / "conftest.py").write_text(CONFTEST)
    # mutmut copies only source_paths, so always give it the whole package (the tests import all of it) and,
    # for a few modules, tell it not to mutate the rest
    app = STAGE / "src/skywave_center"
    chosen = {f"src/skywave_center/{m}.py" for m in modules}
    skip = sorted(str(f.relative_to(STAGE)) for f in app.rglob("*.py")) if modules else []
    skip = [f for f in skip if f not in chosen]
    (STAGE / "pyproject.toml").write_text(
        "[tool.pytest.ini_options]\ntestpaths = [\"tests\", \"bench\"]\n"
        "filterwarnings = [\"ignore::DeprecationWarning:skyfield.*\"]\n\n"
        f"[tool.mutmut]\nsource_paths = [\"src/skywave_center\"]\ndo_not_mutate = {skip!r}\n"
        "pytest_add_cli_args_test_selection = [\"tests\", \"bench\"]\n"
        "also_copy = [\"src/ui\", \"demo-data\", \"conftest.py\", \"bench\"]\n")


def main() -> int:
    stage(sys.argv[1:])
    # the ephemeris is downloaded once and shared; the levels and logbook are read from the real kit/
    env = os.environ | {"SKYWAVE_DATA": str(ROOT / ".data"), "SKYWAVE_KIT": str(ROOT / "kit")}
    run = subprocess.run([sys.executable, "-m", "mutmut", "run", "--max-children", str(os.cpu_count() or 4)],
                         cwd=STAGE, env=env)
    if run.returncode:
        print("\nThe tests didn't pass before mutating (see above), so nothing was measured.")
        return run.returncode
    res = subprocess.run([sys.executable, "-m", "mutmut", "results"], cwd=STAGE, env=env, capture_output=True, text=True)
    survivors = [l.split(":")[0].strip() for l in res.stdout.splitlines() if l.strip().endswith("survived")]
    print(f"\n{len(survivors)} surviving mutants")
    for s in survivors:
        print("  ", s)
    print(f"\nSee one:  (cd {STAGE.relative_to(ROOT)} && uv run mutmut show <name>)")
    return run.returncode


if __name__ == "__main__":
    sys.exit(main())
