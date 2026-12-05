"""ZIP code to latitude/longitude, offline, from the US Census ZCTA gazetteer.

`tools/fetch_zcta.py` downloads the table once into the data folder. An IP-based guess may prefill the
setup box, but the grown-up always confirms the ZIP.
"""
from pathlib import Path

from .config import DATA_DIR


def lookup(zip_code: str, table: Path | None = None) -> tuple[float, float] | None:
    table = table or DATA_DIR / "zcta.txt"
    if not table.exists():
        return None
    zip_code = zip_code.strip()[:5]
    with table.open() as f:
        header = f.readline().rstrip("\n").split("\t")
        lat_i = header.index("INTPTLAT")
        lon_i = [i for i, h in enumerate(header) if h.strip() == "INTPTLONG"][0]
        for line in f:
            cols = line.rstrip("\n").split("\t")
            if cols[0] == zip_code:
                return float(cols[lat_i]), float(cols[lon_i].strip())
    return None
