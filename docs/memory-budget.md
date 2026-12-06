# Memory budget: does a 4 GB Pi 5 run all twelve missions?

Status: measured on 2026-11-28 to 2026-12-01, before any Pi arrived. The answer is **yes, with room to spare**, which
is why `kit/parts.yaml` lists the **Raspberry Pi 5, 4 GB**.

## How it was measured

A separate local test rig (`~/projects/skywave-memtest`, not in this repo) ran everything Command Center will run by
Mission 12 as Docker containers pinned to `linux/arm64`, like the Pi, with recorded or synthetic radio data standing in
for the USB sticks:

| Container | Stands in for | Data fed to it |
|---|---|---|
| kiosk | Chromium full-screen on the 7" display | a stand-in dashboard: plane map, temperature chart, shortwave waterfall, message log |
| backend | Command Center's backend | decoder output plus 25 simulated planes |
| planes | Stick 1, readsb | a recorded 1090 MHz capture, replayed in real time |
| sensor | Stick 2, rtl_433 | recorded AcuRite 592TXR captures, every 16 s |
| balloon | Stick 2's schedule, radiosonde_auto_rx | a simulated RS41 sonde (see "Not verified") |
| shortwave | Stick 3, OpenWebRX+ | a synthetic 2 MS/s I/Q stream |
| aprs | Stick 5, Dire Wolf | generated APRS packets at real-time audio speed |

Pass rule: the peak of all containers plus 500 MB for the Pi's OS and desktop must stay under 3,200 MB (leaving about
800 MB of the 4 GB for graphics memory and headroom), and memory must not grow more than 50 MB a day after the first
hour.

## Result (72-hour run, 4,177 samples)

| Container | Peak | Growth |
|---|---|---|
| kiosk (Chromium) | 508 MB | +3 MB/day |
| shortwave (OpenWebRX+) | 155 MB | −4 MB/day |
| balloon (auto_rx) | 85 MB | −1 MB/day |
| backend | 17 MB | 0 |
| aprs | 10 MB | 0 |
| planes | 5 MB | 0 |
| sensor | 4 MB | 0 |
| **All containers** | **763 MB** | **−2 MB/day** |

With the 500 MB OS allowance that's **about 1,263 MB of 4,096 MB**: a pass with roughly 2.8 GB to spare and no leak.
Chromium is two thirds of the total, so the kiosk page is where memory matters most.

A 2 GB Pi 5 would leave only about 785 MB after the same estimate, before graphics memory and file cache. Don't
recommend it.

## Not verified

- **Balloon decoding.** The balloon container ran auto_rx's real scanner and decoder against a simulated RS41
  sonde (fake `rtl_fm`/`rtl_power`), but the results don't show that it detected and decoded a flight. Its memory
  may be low until it does. Check this on a real Pi with a real sonde, or finish the simulation.
- **CPU load.** The test ran on a Mac, which is much faster than a Pi 5. Five decoders plus Chromium may be
  CPU-bound on the Pi even though memory is fine.
- **The real app.** The backend and dashboard were stand-ins written before Command Center existed. Re-measure
  with the real app (and the bundled fonts) once the installer runs on a Pi.
- **Graphics memory**, which the Pi reserves outside Linux, is covered only by the ~800 MB gap in the pass rule.
