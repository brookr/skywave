"""Every bench test runs in demo mode: recorded feeds, frozen clock, demo settings, no internet."""
import os
import sys
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent
DEMO = ROOT / "apps" / "demo-data"
os.environ["SKYWAVE_DEMO"] = "1"
os.environ["SKYWAVE_NOW"] = (DEMO / "now.txt").read_text().strip()
os.environ.setdefault("SKYWAVE_DATA", str(ROOT / ".data"))    # the ephemeris download is cached here
sys.path.insert(0, str(ROOT / "apps" / "center"))


@pytest.fixture
def demo_now():
    return datetime.fromisoformat(os.environ["SKYWAVE_NOW"])
