// The Command Center touchscreen, end to end: real server in demo mode (frozen at 6:30 PM on Sat 28 Nov 2026
// in Kansas City, recorded feeds), real Chromium at the Touch Display 2's 1280x720.
const { test, expect } = require("@playwright/test");

const PIXEL = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==", "base64");

test.beforeEach(async ({ page }, info) => {
  // Nothing leaves the machine during tests: images from NASA get a stand-in pixel, anything else external fails.
  await page.route(url => !["localhost", "127.0.0.1"].includes(url.hostname), route =>
    route.request().resourceType() === "image" ? route.fulfill({ body: PIXEL, contentType: "image/png" }) : route.abort());
  const errors = [];
  page.on("pageerror", e => errors.push(String(e)));
  page.on("console", m => { if (m.type() === "error" && !/Failed to load resource/.test(m.text())) errors.push(m.text()); });
  page.on("dialog", d => { info.pageErrors.push("dialog: " + d.message()); d.dismiss(); });
  info.pageErrors = errors;
});

test.afterEach(async ({}, info) => {
  expect(info.pageErrors, "no script errors or dialogs").toEqual([]);
});

async function sky(page, body) {
  // replace /api/sky with a modified copy of the real demo answer
  await page.route("**/api/sky", async route => {
    const real = await (await route.fetch()).json();
    await route.fulfill({ json: typeof body === "function" ? body(real) : body });
  });
}

test.describe("home", () => {
  test("shows the clock, Sky Command and one unlocked power", async ({ page }) => {
    await page.goto("/");
    await expect(page.locator("#clock")).toHaveText("COMMAND CENTER · 6:30 PM");
    await expect(page.locator("#featureBig")).toHaveText(/^Moon \d+%$/);
    await expect(page.locator("#featureSub")).toContainText("Waning gibbous");
    await expect(page.locator("#tiles > *")).toHaveCount(12);
    await expect(page.locator("#tiles .tile:not(.locked)")).toHaveCount(1);
    await expect(page.locator("#powers")).toHaveText("POWERS 1/12");
  });

  test("gear chip says what to wear tomorrow (it's after 4 PM)", async ({ page }) => {
    await page.goto("/");
    await expect(page.locator("#gearChip")).toBeVisible();
    await expect(page.locator("#gearChip")).toHaveText(/ TOMORROW$/);
  });

  test("the demo clock stays frozen with the server's", async ({ page }) => {
    await page.clock.install();
    await page.goto("/");
    await expect(page.locator("#clock")).toHaveText("COMMAND CENTER · 6:30 PM");
    await page.clock.fastForward("02:00:00");
    await expect(page.locator("#clock")).toHaveText("COMMAND CENTER · 6:30 PM");
  });

  test("setup needed", async ({ page }) => {
    await page.route("**/api/sky", r => r.fulfill({ status: 409, json: { error: "setup needed" } }));
    await page.goto("/");
    await expect(page.locator("#featureSub")).toHaveText("A grown-up needs to finish setup");
  });

  test("no forecast hides the gear chip", async ({ page }) => {
    await page.route("**/api/gear", r => r.fulfill({ json: { items: [], headline: "No forecast yet", detail: "" } }));
    await page.goto("/");
    await expect(page.locator("#featureBig")).toHaveText(/Moon/);
    await expect(page.locator("#gearChip")).toBeHidden();
    expect(await page.locator("#gearChip").evaluate(e => getComputedStyle(e).display)).toBe("none");
  });

  test("the stage fits any window, whole and centred, without scrolling", async ({ page }) => {
    for (const [w, h] of [[800, 480], [1024, 768], [1920, 1080], [1280, 720]]) {
      await page.setViewportSize({ width: w, height: h });
      await page.goto("/");
      const box = await page.locator("#stage").boundingBox();
      expect(box.x, `${w}x${h} left`).toBeGreaterThanOrEqual(-1);
      expect(box.y, `${w}x${h} top`).toBeGreaterThanOrEqual(-1);
      expect(box.x + box.width, `${w}x${h} right`).toBeLessThanOrEqual(w + 1);     // nothing cut off on the right
      expect(box.y + box.height, `${w}x${h} bottom`).toBeLessThanOrEqual(h + 1);
      expect(Math.abs(box.x - (w - box.x - box.width)), `${w}x${h} centred`).toBeLessThanOrEqual(2);
      expect(Math.max(box.width / w, box.height / h), `${w}x${h} as big as fits`).toBeGreaterThan(.99);
    }
  });
});

test.describe("Sky Command", () => {
  test("opens from the feature and from the tile, and goes back", async ({ page }) => {
    await page.goto("/");
    await page.locator("#feature").click();
    await expect(page.locator("#sky")).toBeVisible();
    await expect(page.locator("#sky h1")).toHaveText("Sky Command");
    await page.locator("#sky .back").click();
    await expect(page.locator("#home")).toBeVisible();
    await page.locator("#tiles .tile:not(.locked)").click();
    await expect(page.locator("#sky")).toBeVisible();
  });

  test("shows the NASA picture, three stats, coming up, and five moons", async ({ page }) => {
    await page.goto("/#sky");
    await expect(page.locator("#apod img")).toHaveAttribute("src", /^https:\/\//);
    await expect(page.locator("#apod b")).not.toBeEmpty();
    await expect(page.locator("#skyStats .stat")).toHaveCount(3);
    await expect(page.locator("#skyStats .stat span").nth(0)).toHaveText("SKY AT 8 PM");
    await expect(page.locator("#skyList li")).toHaveCount(3);
    await expect(page.locator("#skyList")).toContainText("Saturn");
    await expect(page.locator("#skyList")).toContainText("Space station");
    const moons = page.locator("#moonItems .moon-day");
    await expect(moons).toHaveCount(5);
    await expect(moons.locator("b")).toHaveText(["Waxing gibbous", "Full moon", "Waning gibbous", "Last quarter", "Waning crescent"]);
    await expect(moons.nth(2)).toHaveClass(/today/);
    await expect(moons.nth(2)).toContainText(/Today · \d+%/);
  });

  test("tapping the picture opens it full screen; a tap closes it", async ({ page }) => {
    await page.goto("/#sky");
    await expect(page.locator("#apod b")).not.toBeEmpty();
    await page.locator("#apod").click();
    await expect(page.locator("#pop")).toBeVisible();
    await expect(page.locator("#popTitle")).toHaveText("NASA PICTURE OF THE DAY");
    await expect(page.locator("#popBody")).toContainText(/Credit: |From NASA's Astronomy Picture of the Day\./);
    await page.locator("#pop").click();
    await expect(page.locator("#pop")).toBeHidden();
  });

  test("tapping the moons opens a five-week calendar", async ({ page }) => {
    await page.goto("/#sky");
    await expect(page.locator("#moonItems .moon-day")).toHaveCount(5);
    await page.locator("#moonRow").click();
    await expect(page.locator("#popTitle")).toHaveText("SKY CALENDAR · NOV 15 – DEC 19");
    await expect(page.locator(".cal .dow")).toHaveText(["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"]);
    const days = page.locator(".cal .d");
    await expect(days).toHaveCount(35);
    await expect(page.locator(".cal .d.today")).toHaveCount(1);
    expect(await days.evaluateAll(d => d.findIndex(x => x.classList.contains("today")))).toBe(13);   // Saturday of week 2
    expect(await page.locator(".cal .d.past").count()).toBe(13);
    const dec14 = days.nth(29);
    await expect(dec14).toContainText("14");
    await expect(dec14.locator(".evs svg:not(.mk)")).toHaveCount(1);
    // sparkles: clear and little evening moonlight. The demo forecast clears on Nov 29 and Dec 1, clouds over Nov 30;
    // Dec 4 on is past the forecast, so the dark-moon nights get an outline sparkle; Nov 28's moon is up all evening
    const mark = i => days.nth(i).evaluate(d => ["best", "cloudy", "maybe"].find(c => d.classList.contains(c)) || "");
    expect(await Promise.all([13, 14, 15, 16, 19].map(mark))).toEqual(["", "best", "cloudy", "best", "maybe"]);
    await expect(days.nth(14).locator(".evs svg.mk.best")).toHaveCount(1);
    await expect(page.locator(".cal-key")).toContainText("Clear and dark: best for stars");
    await page.locator("#pop").click();
    await expect(page.locator("#pop")).toBeHidden();
  });

  test("feed text is shown as text, never run as code", async ({ page }) => {
    await sky(page, s => ({
      ...s,
      apod: { ...s.apod, title: '<img src=x onerror="window.__pwned=1">Evil', url: 'https://x.test/a.jpg" onerror="window.__pwned=2',
              hdurl: "javascript:window.__pwned=3", explanation: "<script>window.__pwned=4</script>Hi. There.", credit: "<b>Bold</b>" },
      launches: [{ ...s.launches[0], country: "US", where: '<img src=x onerror="window.__pwned=5">Pad, FL' }],
      planets: [{ ...s.planets[0], name: '<svg onload="window.__pwned=6">' }],
    }));
    await page.goto("/#sky");
    await expect(page.locator("#apod b")).toHaveText('<img src=x onerror="window.__pwned=1">Evil');
    await expect(page.locator("#apod img")).toHaveCount(0);           // the poisoned URL isn't used at all
    await expect(page.locator("#skyList")).toContainText("<img src=x");
    await page.locator("#apod").click();
    await expect(page.locator("#popBody")).toContainText("<b>Bold</b>");
    await page.waitForTimeout(300);
    expect(await page.evaluate(() => window.__pwned)).toBeUndefined();
    expect(await page.locator("#sky img[src='x'], #sky script, #sky svg[onload]").count()).toBe(0);
  });

  test("a launch with no pad and empty lists don't break the screen", async ({ page }) => {
    await sky(page, s => ({ ...s, launches: [{ ...s.launches[0], where: null, country: "US" }], planets: [], iss: [], meteors: [] }));
    await page.goto("/#sky");
    await expect(page.locator("#skyList li")).toHaveCount(1);
    await expect(page.locator("#skyList li")).toHaveText(/^Rocket launch: \w{3} \d+:\d\d [AP]M$/);
    await expect(page.locator("#moonItems .moon-day")).toHaveCount(5);
  });

  test("no NASA picture today", async ({ page }) => {
    await sky(page, s => ({ ...s, apod: null }));
    await page.goto("/#sky");
    await expect(page.locator("#apod b")).toHaveText("Today's picture hasn't arrived yet");
    await page.locator("#apod").click();
    await expect(page.locator("#pop")).toBeHidden();
  });

  test("a video day shows the title without an image", async ({ page }) => {
    await sky(page, s => ({ ...s, apod: { ...s.apod, media_type: "other", url: "https://www.youtube.com/embed/x" } }));
    await page.goto("/#sky");
    await expect(page.locator("#apod img")).toHaveCount(0);
    await expect(page.locator("#apod b")).toHaveText(/\S/);
  });

  test("after 8 PM the tonight tile says now", async ({ page }) => {
    await sky(page, s => ({ ...s, tonight: { ...s.tonight, at: "now" } }));
    await page.goto("/#sky");
    await expect(page.locator("#skyStats .stat span").nth(0)).toHaveText("SKY NOW");
  });

  test("feeds down: every tile shows a dash, nothing breaks", async ({ page }) => {
    await sky(page, s => ({ ...s, apod: null, launches: [], iss: [], sun_activity: { kp: null, aurora: null },
                            tonight: { at: "8 PM", sky: null, temp_f: null, gear: [] } }));
    await page.goto("/#sky");
    await expect(page.locator("#skyStats .stat b")).toHaveText(["--", "--", "--"]);
    await expect(page.locator("#moonItems .moon-day")).toHaveCount(5);
  });

  test("the calendar can't open when its data fails", async ({ page }) => {
    await page.route("**/api/calendar", r => r.fulfill({ status: 500, json: { error: "x" } }));
    await page.goto("/#sky");
    await expect(page.locator("#moonItems .moon-day")).toHaveCount(5);
    await page.locator("#moonRow").click();
    await expect(page.locator("#pop")).toBeHidden();
  });
});

test.describe("bedside alarm", () => {
  function alarmSequence(page, modes) {
    let i = 0;
    return page.route("**/api/alarm", r => {
      const m = modes[Math.min(i++, modes.length - 1)];
      r.fulfill({ json: { alarm: "07:00", next: null, glow_minutes: 10, date: "2026-11-30", ...m } });
    });
  }

  test("glow brightens, then rings, then Silence leads back home", async ({ page }) => {
    await page.clock.install();
    await alarmSequence(page, [{ mode: "glow", progress: 0.2 }, { mode: "glow", progress: 0.9 }, { mode: "ring", progress: 1 }]);
    await page.route("**/api/alarm/silence", r => r.fulfill({ json: { mode: "night", progress: 0 } }));
    await page.goto("/");
    await expect(page.locator("#bedside")).toBeVisible();
    await expect(page.locator("#bedSub")).toHaveText("WAKING UP · ALARM 07:00");
    const dim = await page.locator("#bedside").evaluate(e => e.style.backgroundColor);
    await page.clock.runFor(5000);
    await expect.poll(() => page.locator("#bedside").evaluate(e => e.style.backgroundColor)).not.toBe(dim);
    await page.clock.runFor(5000);
    await expect(page.locator("#ring")).toBeVisible();
    await expect(page.locator("#bedClock")).toBeHidden();
    const [req] = await Promise.all([page.waitForRequest("**/api/alarm/silence"), page.locator("#silence").click()]);
    expect(req.method()).toBe("POST");
    await expect(page.locator("#ring")).toBeHidden();
    await expect(page.locator("#bedSub")).toHaveText("GOOD MORNING · TAP FOR COMMAND CENTER");
    await expect(page.locator("#wakeGear")).toBeVisible();
    await expect(page.locator("#wakeGear b")).toHaveText(/^Gear up: /);
    await page.locator("#bedside").click({ position: { x: 640, y: 100 } });
    await expect(page.locator("#home")).toBeVisible();
  });

  test("a ring nobody silences ends, and tomorrow's glow shows the clock again", async ({ page }) => {
    await page.clock.install();
    await alarmSequence(page, [{ mode: "ring", progress: 1 }, { mode: "night", progress: 0 }, { mode: "glow", progress: 0.1 }]);
    await page.goto("/");
    await expect(page.locator("#ring")).toBeVisible();
    await page.clock.runFor(5000);
    await expect(page.locator("#home")).toBeVisible();
    await page.clock.runFor(60000);                    // at night it looks once a minute
    await expect(page.locator("#bedside")).toBeVisible();
    await expect(page.locator("#ring")).toBeHidden();
    await expect(page.locator("#bedClock")).toBeVisible();
  });

  test("the wake-up sound starts barely there and comes louder and more often with the glow, then louder still", async ({ page }) => {
    await page.addInitScript(() => {                 // a stand-in for the speaker that writes down every note
      window.NOTES = [];
      class Param { constructor() { this.peak = 0; } setValueAtTime(v) { this.peak = Math.max(this.peak, v); } exponentialRampToValueAtTime(v) { this.peak = Math.max(this.peak, v); } }
      class Osc { constructor() { this.frequency = new Param(); } connect(g) { this.g = g; return g; } start() { NOTES.push({ at: Date.now(), hz: this.frequency.peak, vol: this.g.gain.peak }); } stop() {} }
      window.AudioContext = class { constructor() { this.currentTime = 0; this.state = "running"; this.destination = {}; }
        createOscillator() { return new Osc(); } createGain() { return { gain: new Param(), connect: n => n }; } resume() {} };
    });
    await page.clock.install();
    const modes = [...Array(24).keys()].map(k => ({ mode: "glow", progress: k / 24 })).concat(Array(20).fill({ mode: "ring", progress: 1 }));
    await alarmSequence(page, modes.map(m => ({ ...m, sound: "birds" })));
    await page.goto("/");
    await expect(page.locator("#bedside")).toBeVisible();
    for (let i = 0; i < 44; i++) await page.clock.runFor(5000);
    const notes = await page.evaluate(() => NOTES);
    const sounds = [];                                 // the notes of one sound all start together
    for (const n of notes) {                         // (the test clock runs on in real time, so "together" is within 50 ms)
      if (!sounds.length || n.at - sounds.at(-1).at > 50) sounds.push({ at: n.at, vol: 0, hz: [] });
      sounds.at(-1).vol = Math.max(sounds.at(-1).vol, n.vol); sounds.at(-1).hz.push(n.hz);
    }
    expect(sounds.every(x => x.hz.every(hz => hz >= 2000 && hz <= 4000))).toBe(true);    // birdsong, as picked
    const t0 = sounds[0].at, glow = sounds.filter(x => x.at - t0 < 120000), ring = sounds.filter(x => x.at - t0 >= 120000);
    expect(glow.length).toBeGreaterThan(4); expect(ring.length).toBeGreaterThan(4);
    expect(glow[0].vol).toBeLessThan(.02);                                                 // barely there
    for (let i = 1; i < glow.length; i++) expect(glow[i].vol).toBeGreaterThan(glow[i - 1].vol);
    const gaps = glow.slice(1).map((x, i) => x.at - glow[i].at);
    expect(gaps.at(-1)).toBeLessThan(gaps[0]);                                             // and more often
    expect(Math.min(...ring.map(x => x.vol))).toBeGreaterThan(Math.max(...glow.map(x => x.vol)));
    expect(ring.at(-1).vol).toBeGreaterThan(ring[0].vol);
    expect(Math.max(...ring.map(x => x.vol))).toBeLessThanOrEqual(.45);
  });

  test("a second alarm ringing straight after the first starts soft again", async ({ page }) => {
    await page.addInitScript(() => {
      window.NOTES = [];
      class Param { constructor() { this.peak = 0; } setValueAtTime(v) { this.peak = Math.max(this.peak, v); } exponentialRampToValueAtTime(v) { this.peak = Math.max(this.peak, v); } }
      class Osc { constructor() { this.frequency = new Param(); } connect(g) { this.g = g; return g; } start() { NOTES.push({ at: Date.now(), vol: this.g.gain.peak }); } stop() {} }
      window.AudioContext = class { constructor() { this.currentTime = 0; this.state = "running"; this.destination = {}; }
        createOscillator() { return new Osc(); } createGain() { return { gain: new Param(), connect: n => n }; } resume() {} };
    });
    await page.clock.install();
    await alarmSequence(page, Array(14).fill({ mode: "ring", progress: 1, id: 1 }).concat(Array(3).fill({ mode: "ring", progress: 1, id: 2 })));
    await page.goto("/");
    for (let i = 0; i < 17; i++) await page.clock.runFor(5000);
    const vols = [];                                   // one volume per sound: notes within 50 ms of each other
    let last = -1e9;
    for (const n of await page.evaluate(() => NOTES)) { if (n.at - last > 50) vols.push(n.vol); else vols[vols.length - 1] = Math.max(vols.at(-1), n.vol); last = n.at; }
    const loudest = Math.max(...vols.slice(0, -3));
    expect(loudest).toBeGreaterThan(.4);
    expect(Math.min(...vols.slice(-3))).toBeLessThan(.25);                               // the second alarm, from soft
  });

  test("at night it asks rarely, and wakes right when the glow is due", async ({ page }) => {
    await page.clock.install();
    const frozen = new Date(require("fs").readFileSync("apps/demo-data/now.txt", "utf8").trim());
    const wakes = new Date(frozen.getTime() + 20000).toISOString();
    let asked = 0;
    await page.route("**/api/alarm", r => {
      asked++;
      r.fulfill({ json: asked === 1 ? { alarm: "07:00", next: null, glow_minutes: 10, mode: "night", progress: 0, wakes }
                                    : { alarm: "07:00", next: null, glow_minutes: 10, mode: "glow", progress: 0, date: "2026-11-28" } });
    });
    await page.goto("/");
    await expect.poll(() => asked).toBe(1);
    await page.clock.runFor(15000);
    expect(asked).toBe(1);                                                // nothing to do yet: no asking
    await page.clock.runFor(6000);
    await expect.poll(() => asked).toBe(2);                               // right at the glow
    await expect(page.locator("#bedside")).toBeVisible();
  });

  test("at night the screen is left alone", async ({ page }) => {
    await page.goto("/#sky");
    await page.waitForTimeout(500);
    await expect(page.locator("#sky")).toBeVisible();
  });

  test("Silence reaches the real server and isn't refused by its guard", async ({ page }) => {
    // the demo server is at 6:30 PM, so silencing does nothing there; this proves the browser's request is accepted
    await alarmSequence(page, [{ mode: "ring", progress: 1 }]);
    await page.goto("/");
    const [res] = await Promise.all([page.waitForResponse("**/api/alarm/silence"), page.locator("#silence").click()]);
    expect(res.status()).toBe(200);
  });

  test("if silencing fails, it keeps ringing and says so", async ({ page }) => {
    await alarmSequence(page, [{ mode: "ring", progress: 1 }]);
    await page.route("**/api/alarm/silence", r => r.fulfill({ status: 500, json: { error: "x" } }));
    await page.goto("/");
    await page.locator("#silence").click();
    await expect(page.locator("#ring")).toBeVisible();
    await expect(page.locator("#ringText")).toHaveText("Couldn't silence. Tap again!");
  });

  test("yesterday's wake-up report is gone when the next glow starts", async ({ page }) => {
    await page.clock.install();
    await alarmSequence(page, [{ mode: "ring", progress: 1 }, { mode: "night", progress: 0 }, { mode: "glow", progress: 0.1 }]);
    await page.route("**/api/alarm/silence", r => r.fulfill({ json: { mode: "night", progress: 0 } }));
    await page.goto("/");
    await page.locator("#silence").click();
    await expect(page.locator("#wakeGear")).toBeVisible();
    await page.clock.runFor(70000);                    // nobody taps; the next alarm's glow begins
    await expect(page.locator("#bedSub")).toHaveText("WAKING UP · ALARM 07:00");
    await expect(page.locator("#wakeGear")).toBeHidden();
    await expect(page.locator("#ringText")).toHaveText("Rise and shine!");
  });

  test("a failed forecast refresh drops the old advice", async ({ page }) => {
    await page.clock.install();
    await page.goto("/");
    await expect(page.locator("#gearChip")).toBeVisible();
    await page.route("**/api/gear", r => r.fulfill({ status: 500, json: {} }));
    const [res] = await Promise.all([page.waitForResponse("**/api/gear"), page.clock.fastForward("30:01")]);   // refreshes every 30 min
    expect(res.status()).toBe(500);
    await expect(page.locator("#gearChip")).toBeHidden();
    expect(await page.locator("#wakeGear").innerHTML()).toBe("");
  });
});

test.describe("server guard", () => {
  test("another site can't silence the alarm", async ({ request }) => {
    const r = await request.post("/api/alarm/silence", { headers: { Origin: "https://evil.test" } });
    expect(r.status()).toBe(403);
  });

  test("a rebound hostname can't read the family's location", async ({ request }) => {
    const r = await request.get("/api/sky", { headers: { Host: "evil.test" } });
    expect(r.status()).toBe(403);
  });
});
