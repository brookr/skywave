"""Record every Mission 1 feed once, so demo mode, screenshots and bench tests replay the same day.

    uv run python tools/refresh_demo_data.py

Writes apps/demo-data/*.txt and demo-data/now.txt (the moment recorded; demo mode freezes the clock there).
The demo location is a public downtown point, not any family's home.
"""
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "center"))
from skywave_center import feeds  # noqa: E402

OUT = ROOT / "apps" / "demo-data"
LAT, LON = 39.0997, -94.5786          # downtown Kansas City, Missouri

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for name in ("iss_tle", "launches", "apod", "kp_forecast"):
        url, _ = feeds.SOURCES[name]
        for attempt in range(5):          # feeds sometimes answer 500 when busy
            try:
                (OUT / f"{name}.txt").write_text(feeds._get(url).decode())
                print("recorded", name)
                break
            except Exception as e:
                print("retrying", name, e)
                time.sleep(3)
        else:
            print("kept the old copy of", name)
    point = json.loads(feeds._get(feeds.SOURCES["nws_point"][0].format(lat=LAT, lon=LON)))
    hourly = json.loads(feeds._get(point["properties"]["forecastHourly"]))
    shaped = [{"start": p["startTime"], "temp_f": p["temperature"], "wind": p.get("windSpeed", ""),
               "rain_chance": (p.get("probabilityOfPrecipitation") or {}).get("value") or 0,
               "sky": p.get("shortForecast", "")} for p in hourly["properties"]["periods"]]
    (OUT / "nws_hourly.txt").write_text(json.dumps(shaped, indent=1))
    print("recorded nws_hourly")
    # Freeze demo time at 6:30 PM local on the recording day: dark out, the evening sky filling in.
    local = datetime.now(ZoneInfo("America/Chicago"))
    now = local.replace(hour=18, minute=30, second=0, microsecond=0)
    (OUT / "now.txt").write_text(now.isoformat() + "\n")
    settings = {"zip": "64105", "lat": LAT, "lon": LON, "place": "Demo town", "timezone": "America/Chicago",
                "alarm": {"enabled": True, "time": "07:00", "days": ["mon", "tue", "wed", "thu", "fri"], "glow_minutes": 10},
                "outside_times": ["07:30", "12:00", "15:15"], "runs": "normal",
                "share": {"adsb": False, "cwop": False, "sondehub": False, "wsprnet": False}}
    (OUT / "settings.json").write_text(json.dumps(settings, indent=2))
    print("demo clock", now.isoformat())

if __name__ == "__main__":
    main()
