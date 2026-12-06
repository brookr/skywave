"""Keeps Skywave's kit, guide and app in step, using the shared Open Crate check (https://github.com/opencrates/format).

    uv run python tools/check.py      # same as: uv run opencrate check

The rules and what each one catches are in the format's SPEC.md. kit/crate.yaml sets Skywave's own options.
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

from opencrate.check import report
from opencrate.check import run as _run

ROOT = Path(__file__).resolve().parents[1]


def run(root: Path = ROOT, today: date | None = None):
    return _run(root, today)           # Skywave's own rules are named in kit/crate.yaml `checks:`


def main() -> int:
    errors, warnings, counts = run()
    print(report(errors, warnings, counts))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
