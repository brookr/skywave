# Architecture: storage, and one repo or many

Status: recommendation, not built. Written once Mission 1 and the levels system existed and the other eleven
missions' hardware was known (kit/parts.yaml).

## Where the data is today

| What | File | Size and rate |
|---|---|---|
| Settings and the grown-up PIN | `settings.json` | tiny; changed at setup |
| Levels, logbook, news | `skywave.db`, `events` table (append-only; SQLite since Nov 2026) | a few events a day |
| Feed caches (NASA, NWS, launches, orbits) | one JSON file per URL | refreshed every few hours |
| Alarm silence, PIN guard | `silenced.txt`, `pin-guard.json` | tiny |

JSON files are right for settings and caches. They aren't right for what comes next, so the event log has
already moved to SQLite (below), ready for Mission 2's readings.

## What's coming

| Mission | New data | Rate |
|---|---|---|
| 2 Planes | aircraft positions (ADS-B) | hundreds of messages a second; ~200 different planes a day |
| 3 Weather | backyard sensor; balloon telemetry | a reading every 30 s (~3,000 a day); balloons twice a day |
| 4–5 Messages, Explorer | chat history with signal strength (RSSI, SNR); GPS check-ins | dozens a day, kept for good |
| 6 Skywave | stations logged; signal readings for the night graph | dozens a night |
| 7–8 Power, Outpost | battery and solar readings | a reading a minute (~1,400 a day) |
| 9 Eyes in Space | Earth picture files and their times | a few a day (files, ~MBs) |
| 10 Storm Tracker | strikes, disturbers, noise level (and VLF if added) | bursts; most days zero |
| 11–12 Call Sign, Fox Hunt | hams heard; hunt times | dozens a day |

Every mission screen wants the same queries: "right now", "per day for the last five weeks" (the calendar
drill-downs), "records" and "firsts". Scanning JSON files for those gets slower every day, and keeping per-day
totals in sync by hand is where bugs breed.

## Storage: move to SQLite, before Mission 2

**Recommendation: one SQLite database (`skywave.db`) for everything that grows; keep `settings.json`.**

- SQLite ships with Python (no new dependency), is one file, and survives power cuts when set up for it.
- **Events stay events.** The `events` table keeps the design that works now: an append-only log that stars,
  the logbook and news are worked out from. Only `progress.Log` changes; nothing above it notices.
- **Readings get two tables per kind:**
  - raw (kept a few days, for "right now" and the last 24 hours);
  - daily totals (kept forever, for the calendars, records and the year in review).
  Raw plane positions never need to live forever. "Planes on 14 March" does.
- **Settings stay JSON**: tiny, human-readable, and a grown-up or helper can inspect or fix it with any editor.
- **Feed caches stay files**: they're raw responses, read whole.
- **USB backup stays a JSON export** (portable and readable). The database also gets a full copy with SQLite's
  backup function, for a new memory card.

How, so it holds up on a Pi:
- **WAL mode** with `synchronous=NORMAL`: readers never wait for the writer, and a power cut loses at most the
  last moment, never the file.
- **One writer.** Collectors (planes, weather sensor, power) hand readings to a writer thread that commits in
  batches, every few seconds rather than every message. That keeps memory-card wear down. (A high-endurance
  card is already worth recommending in the guide.)
- **Schema versions** with `PRAGMA user_version` and small, tested migration steps, each reading the version
  under the write lock so two processes opening a new database can't both run one. The first migration
  imports `logbook.jsonl` (kept afterwards as `logbook.jsonl.imported`).
- **Same validation as now:** a damaged row is skipped, never fatal; tests run against a temporary database;
  mutation testing covers the storage module.

Status (Nov 2026): **built for the event log** (`apps/center/skywave_center/store.py`, `tests/test_store.py`).
The server's connection uses `synchronous=FULL`, since a kid's catch is rare and should be on the card before the
screen says "Logged!"; collectors will use `NORMAL` on their own connections. A file SQLite reports as damaged is
set aside as `skywave.db.damaged-N` and a fresh one started; busy or locked is never mistaken for damage. Still to
come with Mission 2: the readings tables (raw and daily), the batching writer thread, and the database copy in
the USB export (until readings exist, the JSON export holds everything).

## One repo or one per mission

**Recommendation: keep one repo, and make each mission a self-contained package inside it, with separate
deployables only where the hardware is a separate device.**

Why one repo:
- **One device.** Every mission runs on the same Pi, behind the same server, touchscreen, PIN, settings and
  database. Twelve codebases would mean twelve copies of that plumbing, or a shared library versioned across
  twelve repos.
- **The checks span missions.** The sync check is the kit's safety net, and most of what it checks crosses
  mission lines:
  - parts arrive in order;
  - ideas are taught before later missions rely on them;
  - features belong to exactly one mission;
  - the kid page, guide and parts list agree.

  Across repos, none of that can be checked in one place.
- **One kid page, one guide, one mission book.** They're generated from all twelve missions together.
- **Consistency is the point.** A kid learns one screen grammar (big visual, stats, list with a full table,
  chart that opens a calendar, predictions) and twelve missions should feel like one Command Center.

What to change inside the repo, as missions arrive:

```
apps/center/skywave_center/
  core/            server, settings, PIN, storage (SQLite), progress engine, feeds
  missions/
    m01_sky/       screens.py (API answers), levels.py (task checks), MANIFEST
    m02_planes/    collector.py (reads dump1090), screens.py, levels.py, MANIFEST
    ...
apps/center/ui/
  core.js          stage, navigation, forms, stars, logbook, grown-ups
  grammar.js       shared pieces: stat row, list + full table, chart + calendar drill-down, prediction days
  missions/m01.js  each mission's screen, built from the shared pieces (plain ES modules, still no build step)
apps/outpost/      Mission 8's outpost computer: its own small app, deployed separately
```

- **Collectors are separate processes** (systemd services) wherever a radio tool already exists: `dump1090`
  for planes, `rtl_433` for the backyard sensor, `goestools` for Earth pictures, and the Meshtastic service for
  messages. Each one writes readings to the database through the one writer. A crashing decoder never takes down
  the touchscreen.
- **The outpost (Mission 8) is a second device**, so it gets its own app folder and its own install step, still in
  this repo so its protocol and tests stay in step with Command Center.
- **Microcontroller radios (messengers, the fox beacon) run stock Meshtastic firmware**, configured rather than
  forked. If the beacon ever needs custom firmware, that's the one thing that might earn its own repo, because it
  has its own toolchain and release cycle.
- **`app.js` splits into modules soon.** At about 560 lines with one mission, it's the first thing that won't
  scale. The split is mechanical, and the browser tests cover it.

## Order of work

1. Split `app.js` into `core.js`, `grammar.js` and `missions/m01.js` (no behaviour change; browser tests prove it).
2. Build the shared screen grammar (list with full table, chart with calendar drill-down, prediction days) on
   Mission 1 first.
3. ~~Add SQLite storage behind `progress.Log`, with the import from `logbook.jsonl`.~~ Done.
4. Mission 2's collector and screens, on that foundation.
