"""Download the US Census ZIP-code (ZCTA) table once, so ZIP lookups work offline on the Pi.

    uv run python tools/fetch_zcta.py
"""
import io
import sys
import urllib.request
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps" / "center"))
from skywave_center.config import DATA_DIR  # noqa: E402

URL = "https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2024_Gazetteer/2024_Gaz_zcta_national.zip"

with urllib.request.urlopen(URL, timeout=60) as r:
    z = zipfile.ZipFile(io.BytesIO(r.read()))
name = next(n for n in z.namelist() if n.endswith(".txt"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
(DATA_DIR / "zcta.txt").write_bytes(z.read(name))
print("saved", DATA_DIR / "zcta.txt")
