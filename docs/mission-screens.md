# Mission screens: one grammar, honest data

Status: review of the kid page's full-screen mission demos (site/templates/kid.html `FULL`), written with Fable
on 29 Nov 2026 against the real parts list. The changes marked ✅ are made on the kid page; the rest guide each
mission's software when it's written. Hardware facts come from the parts list and the chips' and protocols'
documentation; items marked "test" need a bench build to confirm.

## The shared screen grammar

1. **The big visual matches the data's shape.**
   - **Bearing and distance** (M2 planes, M5 GPS, M11 ham positions): a map with north up and range rings, and no
     rotating sweep.
   - **Signal strength only** (M4, M8, M12): a link diagram or a signal meter, never a radar.
   - **One number** (M3, M7, M10): the number, with a small trace behind it.
2. **Three stats: one now, one today, one personal record.** Each says where it comes from ("your antenna",
   "the internet", "you logged it"). No constants, and nothing that needs other people.
3. **The list is a preview.** Three rows, then "See all", which opens a full view that fits the data: a table
   (M2, M11), chat with scrollback (M4), an event log (M3, M10), or a gallery (M9).
4. **Every daily chart opens one shared calendar**: 3 past weeks, this week, and 1 future week (Mission 1 keeps
   its forward-looking sky calendar, because the sky can be calculated).
5. **Predictions on future days.**
   - A future day shows "?". The kid taps it and picks one of four buckets drawn from their own history (fewer
     than usual, usual, more than usual, record day), which keeps it fair everywhere.
   - The guess locks at bedtime. The result comes in the morning report ("You said 200 to 230 planes. It was
     212."), so nights stay quiet.
   - Command Center shows its own guess (the same weekday's average) for the kid to beat.
   - This is the existing `predict` evidence type. One logbook counter, "Predictions checked", counts guesses
     made, never accuracy streaks.
6. **Everything works for one kid.** Each mission has a stat and a task that work with nobody else home. Other
   people's activity is a bonus.
7. **Signal strength is logged everywhere.** Every receiver reports it, and it's the spine of the idea path
   (M2 → 4 → 5 → 8 → 12).

## Per mission

**1 Sky Command.** Mostly sound.
- Label the stats as internet forecasts.
- "Coming up" opens a full agenda.
- Add an honor prediction: "Clear at 8 PM tonight?", checked by looking out the window.

**2 Plane Spotter** (was Sky Watcher) ✅
- **Name:** the hobby's real name. It matches the "Planes spotted" counter and drops one of three "Sky" names.
- **Big visual:** a map is honest, since ADS-B carries position. Plot real bearings without the sweep. Coverage
  will be lopsided toward the window, which is the level 2 lesson on line of sight.
- **Stats:** planes now; farthest today; next to look for (direction and how high, using Mission 1's pointing picker).
- **Full view ✅:** a table of flight, type, altitude, speed, distance, climbing or descending, signal, and where to look.
- **Origin and destination:** ADS-B doesn't carry them. It sends the aircraft's 24-bit address, call sign,
  position, altitude, speed, track, climb rate, squawk and a rough category.
  - Type and "military" come from an offline aircraft database keyed by that address.
  - Routes come from a call-sign lookup: a bundled route table refreshed monthly (tens of MB, for example the
    Virtual Radar Server standing data), or a per-flight internet query (adsbdb, adsb.lol).
  - Routes are right for most airline flights and wrong or missing for cargo, charters, private planes, military
    and test flights. Show "Probably Kansas City → Denver", and hide it when the plane's track doesn't fit.
- **Chart ✅:** planes per day opens the calendar, with a count per day and predictions.
- **Be honest:** one receiver stick does planes and FM, but not both at once. While the kid listens to FM, plane
  counting pauses, and that day's count is marked "paused".

**3 Weather Watcher** (was Weather Spy) ✅
- **Big visual:** yard temperature, plus humidity and when the sensor last reported (about every 16 s).
- **Stats:** yard now; last night's real low; yard vs forecast (that gap is the level 2 idea). "Low tonight" was a
  forecast presented as a reading.
- **List:** separate Yard, Balloons and Alerts in the full view.
- **Chart ✅:** 24 hours opens the calendar, with past days' high and low. Future days: predict tomorrow's low,
  with the forecast as the rival. This is the easiest prediction to check.
- **Be honest:** stick #2 takes turns on 433, 162 and 403 MHz.
  - While it's on the yard band it can't hear a NOAA alert, so the automatic switch comes from the internet alert
    feed.
  - The yard log has gaps during balloon windows.
  - Balloon catches depend on how far the nearest launch site is and on the wind, so they're a "first", not a
    milestone ladder.
- **Solo extra:** the same receiver hears neighbours' weather sensors. Show types and counts only.

**4 Secret Messages** ✅
- **Big visual:** a radar isn't honest here. There's no GPS until Mission 5 and never any bearing, and "1.8 mi
  farthest" can't be measured in this box. Use a link diagram instead: Command Center ↔ messenger, with live signal
  bars and when it was last heard.
- **Chat ✅:** tapping the list opens a full-screen conversation with scrollback and the on-screen keyboard. Tabs
  for Family and Mission Control. Each bubble shows delivered or not, and a signal tick.
- **Signal is logged on every message ✅:** Meshtastic gives the base radio the signal-to-noise ratio and strength
  of every packet it receives (last hop only), the hop count, and the messenger's battery.
- **Bottom chart ✅:** "Signal of every message", one dot per message. It opens by spot ("bedroom", "mailbox",
  "park"). Prediction: "Will it get through from the park? How many bars?"
- **Mission Control status reports ✅:** a small service on the Pi watches the base radio and answers.
  - The knob picks a canned request ("SKY?", "PLANES?", "YARD?"). Test whether the messenger's screen shows emoji.
  - Replies stay under about 200 characters ("Yard 38°F. 212 planes today. Station 8:42 PM, NW").
  - "From anywhere" means within radio range, and farther once Mission 8's tree relay is up.
- **More solo uses:**
  - Alerts pushed to the pocket: station in 10 minutes, frost, a rare plane.
  - A daily cipher from Mission Control (level 3 is encryption).
  - Read-only counts of other radios heard on the public mesh (busy in many cities), never strangers' words.
- **Stats ✅:** last signal; Mission Control replies today; weakest message that still got through.

**5 Explorer**
- **Big visual:** a map is honest now. But no kid coordinates are stored (docs/progression.md), so show the
  position live and log only distance.
- **Stats:** "Miles explored per week" and "range record" reward wandering far, which breaks "never reward risk".
  Use instead: GPS satellites in use now; last check-in; signal at the last check-in.
- **Chart:** signal against distance, the kid's own reach curve. It opens each range test.
- **Solo prediction:** how many satellites at the window, in the basement, in the yard.

**6 Skywave**
- **Not honest:** "840 miles away right now". AM carries no station ID, so Command Center can't know which
  station it is or how far until the kid identifies it. Stations and countries are "logged by you".
- **Honest automatic data:** an AM band scan (how many stations are on the air, day vs night) and the strength of
  the WWV time signals at 5, 10 and 15 MHz, all day.
- **Big visual:** a band strip with a peak for each station.
- **Stats:** stations on the air now; farthest logged; best WWV frequency now.
- **Chart:** stations by hour with sunset marked, opening a calendar of nights.
- **Predictions:** "How many at 9 PM?" or "When does 10 MHz fade?"
- **Full view:** the listening log as a table.

**7 Off-Grid**
- **Not honest as specified:** one INA237 measures one wire, so "Solar in", "Using" and "82%" need more.
  - The Victron controller broadcasts panel watts, battery volts, load current and today's harvest over
    Bluetooth, which the Pi can read (test; the key comes from the Victron app).
  - Lead-acid percentage from voltage is rough. Show volts and Full / OK / Low.
- **Chart:** 24 hours opens a calendar of watt-hours per day with a sky icon.
- **Prediction:** tomorrow's sun harvest, using Mission 1's cloud forecast. It's fully solo and the best
  prediction in the kit.

**8 Outpost**
- **Big visual:** a radar isn't honest (a fixed box, no bearing). Use a chain diagram: Command Center → tree
  antenna → messenger, with the signal on each hop.
- **Stats:** "4 family radios" assumes optional purchases, and "23 relayed" assumes family traffic. Use outpost
  battery volts, days running on sun, and wake-ups answered.
- **Chart:** each night's lowest voltage, opening a calendar.
- **Prediction:** "Will it stay above 12.0 V tonight?"

**9 Eyes in Space**
- **Satellite:** choose by location. In the western US, GOES-18 (West) sits much higher than GOES-19 (East).
- **Stats:** "22,236 mi" is a constant. Use pictures today, signal quality, and the next wake-up.
- **Captions:** "Hurricane off Florida" must come from a real source. The same downlink carries the weather
  service's text bulletins; otherwise the kid writes the caption.
- **Calendar:** the same hour each day, playable as a time-lapse, so the day/night line tilts with the seasons.
- **Prediction:** "Cloud over us in tomorrow's 2 PM picture?"

**10 Storm Tracker** (see below)
- **Not honest:**
  - "Storm moving in from the west": the sensor has no direction, as the screen's own fourth row says.
  - The overnight waveform: the chip gives events, not a waveform. Draw dots of distance against time instead.
  - "Closest ever": a badge for the closest lightning breaks "never reward risk".
- Distances come in coarse steps, out to about 25 miles.

**11 Call Sign**
- **Big visual:** honest, since ham position reports (APRS) carry positions. Split "heard directly" from "passed
  along by a relay", or distances mislead.
- **Stats:** heard directly today; last practice score; exam day.
- **Full view:** a table of call sign, distance, direct or relayed, and type.
- **Solo catch:** the Space Station's ham signals near 145.8 MHz. Move the station from Mission 9's 437 MHz on the
  spectrum chart to here.

**12 Fox Hunt**
- **Big visual:** a radar isn't honest (signal strength only). Use a hot/cold meter with a trail.
- **Stats:** "Hidden by: your sister" needs a person. Solo mode: a shielding lab that measures signal lost through a
  wall, a body, foil or a car, with a prediction first.
- **Chart:** hunt times; tap one to replay its signal trace.

## Mission 10 where lightning is rare (a few days a year)

The AS3935 alone would sit silent, or report false strikes from house electronics.

**No extra cost**
- **Zap detector.** The chip reports "disturbers" (man-made pulses) and a noise level. Log both as "radio noise at
  home" by hour. Experiment: click a piezo grill lighter at 10 cm, 1 m and 3 m and see how it's classified
  (test). Label it house noise, not nature.
- **Internet lightning.** "Nearest lightning right now: 840 mi", labelled as internet data (check the
  feed's licence). There's always lightning somewhere.
- **Flare watch with Mission 6's stick.** Solar flares black out daytime shortwave. Logging WWV at 10 and 15 MHz
  shows sudden fade-outs, checkable against NOAA's X-ray readings. HamSCI's citizen-science network does exactly
  this (test).

**About $25–40 more: a flare monitor like Stanford's SuperSID**
- **Parts:** a kid-wound loop (about $10 of wire on a half-metre frame) and a USB sound card that records at 96 kHz.
  Ordinary 48 kHz cards stop just short of the 24–25 kHz navy stations. The SDR sticks can't go that low.
- **Station:** watch a distant one, more than a few hundred miles away. A transmitter that's close arrives along
  the ground and barely reacts to flares. Command Center can pick the right one from the home's location (for
  example NML in North Dakota at 25.2 kHz, or NPM in Hawaii at 21.4 kHz).
- **Alive every day:** the signal shows a sunrise and sunset signature daily, and jumps when a flare hits. The
  solar cycle is past its 2024 peak but still makes flares.
- **Budget:** dropping the $12 warning light (the screen can warn) offsets part of it.

**Not for a bedside kit: natural radio.** Sferics, tweeks, whistlers and dawn chorus are at audio frequencies,
where mains hum swamps them anywhere near house wiring. NASA's INSPIRE receivers are used in fields far from power
lines. They make an optional camping activity: sferics are likely, tweeks plausible at night, whistlers and chorus
lucky catches.

**Not in the kit:** Schumann-resonance health claims and earthquake prediction from radio noise.

## Ranked

1. **Honesty fixes:**
   - Replace the radar where there's no bearing (M4, M8, M12), and drop the sweep elsewhere.
   - Fix the impossible claims: M4's distance, M6's "840 miles right now", M7's three power stats, M10's storm
     direction and waveform.
2. **The shared calendar drill-down with predictions**, starting with M3 lows and M2 plane counts, then M7.
3. **Mission 4 works alone:** chat, Mission Control status reports, and signal on every message.
4. **Mission 10 all year:** a house-noise log and internet "nearest lightning" now; bench-test the flare loop and
   the WWV fade-out monitor.
5. **Full views for lists**, starting with M2's plane table.

Open decision: M5's distance stats conflict with "never reward risk".
