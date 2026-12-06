# Skywave

A 12-mission radio build kit for kids, built around one touchscreen Command Center (a Raspberry Pi 5).
Nothing is sold: each family runs its own "crate", buying each box's parts, printing the mission book and packing
the box, and the kid builds what's inside.

Site: the kid page (`index.html`), the grown-ups' crate guide (`crate.html`: every box as one order per store, how
early to order, cost trade-offs) and the build guides with printable mission books (`guide/`), published from
this repo by GitHub Pages at https://opencrates.org/skywave/.

## One source of truth

Every fact lives in exactly one place. Everything else is generated from it and checked against it.

| What | Where | Generated into |
|---|---|---|
| Parts, prices, stores, delivery days, quote dates | `kit/parts.yaml` | crate guide, guide "What to buy" tables, the kid page's costs |
| Every promised feature and its status | `kit/features.yaml` | guide badges ("Software coming") |
| Mission copy, box contents, guide steps, levels | `kit/missions/NN-*.yaml` | kid page, guide pages, printable mission book |
| Ideas a kid meets, in order | `kit/concepts.yaml` | checked against each mission's levels |
| Logbook counters, station totals, records, firsts | `kit/logbook.yaml` | the touchscreen's logbook |
| The real Command Center app | `apps/center/` | runs on the Pi; demo mode drives screenshots |
| Recorded feeds for one demo day | `apps/demo-data/` | demo mode and bench tests |
| Bench tests | `bench/` | named by guide steps' `bench:` field |

`tools/check.py` runs the shared Open Crate check; its rules live in the [Open Crate format](https://github.com/opencrates/format) (its SPEC.md), and `kit/crate.yaml` sets this crate's own options. It fails if any of these drift apart:

- a guide step uses a part that isn't in `parts.yaml`, or a part that arrives in a later mission;
- a part is in the box but no guide step uses it;
- a guide step names a bench test that doesn't exist;
- the app claims a feature `features.yaml` doesn't list, or delivers one still marked `planned`;
- a feature is marked built but no app module claims it;
- a mission file and `features.yaml` disagree about which mission owns a feature;
- a guide marked `ready` still has `verify:` notes or relies on a planned feature (warnings while `draft`);
- a guide marked `draft` or `ready` has no steps, or a mission has no file (or two);
- two app modules claim the same feature, or a module's MANIFEST isn't registered in `missions/__init__.py`;
- a guide step names a bench test pytest wouldn't actually run (nested, in a non-`Test` class, or skipped);
- a parts-table feature row points at another mission's feature;
- a launcher starts Chromium without the flag that lets the alarm play sound;
- kit page text contains markup (the kid page shows it as HTML, so it must be plain words);
- a written guide doesn't have three levels, level 1 doesn't list every build step or isn't all checked by Command
  Center, levels 2 and 3 don't have three tasks, or level 2 has no why question;
- a level relies on an idea no earlier core level (1 or 2) introduced, or an idea is introduced twice;
- a task Command Center checks names no bench test, or no app module claims it (`MANIFEST["tasks"]`);
- a logbook counter of the kid's is `device` evidence, has milestones that don't go up, or is built with no code
  counting it (`MANIFEST["logbook"]`) and no bench test proving what counts once.

`tests/test_tools.py` breaks a copy of the kit in each of these ways and checks the error appears.

Prices quoted more than 60 days ago are warnings.

Feature status moves `planned -> built -> bench-tested -> family-tested`. A guide moves `not-written -> draft -> ready`
once every step has a family's "this worked".

## Work on it

```bash
uv sync
uv run python tools/check.py        # sync check
uv run pytest                       # unit, property and bench tests on the recorded demo day
uv run python tools/build_site.py   # site/dist
```

## Validation

Code is validated before a person reviews it. Every change runs all of these, and CI runs the first four:

| Layer | Command | What it proves |
|---|---|---|
| Sync check | `uv run python tools/check.py` | kit, guide, app and tests agree |
| Unit and property tests | `uv run pytest --cov=skywave_center --cov=tools` | each rule, with published sky data (USNO, NWS wind chill chart) as the answer key; Hypothesis tries thousands of times, dates and temperatures; coverage must stay at 90% or more |
| Bench tests | `bench/` (same pytest run) | every "check it works" line in the guide has code proving it |
| Browser tests | `npm run e2e` (Node from `.nvmrc`) | the real touchscreen in Chromium at 1280x720 and the public site: screens, taps and swipes, the alarms (wheels, days, five slots) and the wake-up sound from glow to silence, a layout check on every screen (nothing overlapping, sticking out of its panel, or left alone on a line), setup on the on-screen keypad, levels and logging forms, the logbook and grown-up screens, feeds that are down or hostile, accessibility (axe, WCAG AA), phone widths, the printed mission book |
| Mutation testing | `uv run python tools/mutation.py` | changes the app's code in small ways; a change no test notices is a missing test |
| Independent review | a fresh reviewer agent and Codex read the diff without being told what to expect | the bugs the author can't see |

`tests/` holds the unit tests, `bench/` the guide's bench tests, `e2e/` the browser tests.
The demo day (`apps/demo-data`) is recorded, and the clock is frozen, so every run sees the same sky.

Run Command Center in demo mode (recorded feeds, frozen clock):

```bash
cd apps/center && SKYWAVE_DEMO=1 SKYWAVE_NOW=$(cat ../demo-data/now.txt) SKYWAVE_DATA=../../.data uv run --project ../.. python -m skywave_center.server
```

Then open http://localhost:8080. Refresh the demo day with `uv run python tools/refresh_demo_data.py`.

## Privacy

No family's location or names go in this repo. The ZIP code is typed at setup and stays on the device.
The only thing that leaves it is the location, rounded to about a kilometer, sent to the National Weather
Service for the forecast. The touchscreen loads NASA's picture of the day straight from NASA (only
`nasa.gov` addresses are allowed), so NASA sees the home's internet address, as it would for any visitor.
The touchscreen's server answers only `localhost` pages on its own port, so a web page can't read the
location or silence the alarm. Settings are saved readable by the Pi's own user only.
The demo location is downtown Kansas City, and the demo grown-up PIN is 1234. Share-with-science networks start switched off.

Levels, stars and the logbook live in an event log on the device (the `events` table in `skywave.db`, readable by
the Pi's user only; an older `logbook.jsonl` is imported once and kept as `logbook.jsonl.imported`),
never sent anywhere. It holds what the kid logged and when, and distances and counts, never the kid's location.
A grown-up can save it to a USB stick and restore it. See `docs/progression.md` for how the system is designed.

## Help out

Families running a crate are the best testers. Open an issue for a price that changed, a dead link, a part that
didn't fit, or a guide step that worked or tripped you up (each step's buttons open one for you). Pull requests are
welcome for the kit data and the app alike: change facts in `kit/`, then run the validation above.

Never put a family's location, names or contact details in an issue, a commit or the kit. Maintainers can list
words that must never be published in a git-ignored `.private-words` file (one per line);
`tests/test_tools.py` then fails if any of them appears anywhere in the repo or on the site.

## License

The software (the Command Center app, tools and tests) is MIT-licensed: see `LICENSE`. The kit content (parts
lists, missions, guide steps, page templates, docs, and the site and mission books built from them) is CC BY-SA
4.0: see `LICENSE-content`.

