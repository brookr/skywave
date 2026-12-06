// Setup, the alarm screen, levels, the logbook and the grown-up screens, end to end. These change state, so they
// run one at a time against their own demo server (frozen at 6:30 PM on Sat 28 Nov 2026 in Kansas City),
// which is reset before each test. The demo grown-up PIN is 1234.
const { test, expect } = require("@playwright/test");
const AxeBuilder = require("@axe-core/playwright").default;
const { tidy, problems } = require("./tidy");

test.describe.configure({ mode: "serial" });
const PIXEL = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==", "base64");

test.beforeEach(async ({ page, request }, info) => {
  await request.post("/api/demo/reset", { data: { configured: true } });
  await page.route(url => !["localhost", "127.0.0.1"].includes(url.hostname), route =>
    route.request().resourceType() === "image" ? route.fulfill({ body: PIXEL, contentType: "image/png" }) : route.abort());
  const errors = [];
  page.on("pageerror", e => errors.push(String(e)));
  page.on("console", m => { if (m.type() === "error" && !/Failed to load resource/.test(m.text())) errors.push(m.text()); });
  info.pageErrors = errors;
});
test.afterEach(async ({}, info) => { expect(info.pageErrors, "no script errors").toEqual([]); });

async function accessible(page) {
  const { violations } = await new AxeBuilder({ page }).include("#stage").withTags(["wcag2a", "wcag2aa"]).analyze();
  const serious = violations.filter(v => ["serious", "critical"].includes(v.impact));
  expect(serious.map(v => `${v.id}: ${v.nodes.length} × ${v.nodes[0].target}`)).toEqual([]);
}
const mark = (request, task) => request.post("/api/grownup", { data: { pin: "1234", do: "mark", task } });
async function level1Done(request) { for (const t of ["m01-l1-alarm", "m01-l1-tour"]) await mark(request, t); }
// a real page load every time, even when only the #part changes, so the screen reads fresh state from the server
async function open(page, hash = "") { await page.goto("about:blank"); await page.goto("/" + (hash ? "#" + hash : "")); }
async function keys(page, digits) { for (const d of digits) await page.locator(`#keypad [data-key="${d}"]`).click(); }

test("first start goes straight to grown-up setup, and setup works with the on-screen keypad", async ({ page, request }) => {
  await request.post("/api/demo/reset", { data: { configured: false } });
  await open(page);
  await expect(page.locator("#setup")).toBeVisible();
  await expect(page.locator("#setupCancel")).toBeHidden();               // nothing to go back to yet
  await accessible(page);
  await keys(page, "00000");
  await page.locator("#keypad [data-key=next]").click();
  await keys(page, "2468");
  await page.locator("[data-zone='America/Chicago']").click();
  await page.locator("#setupSave").click();
  await expect(page.locator("#setupMsg")).toHaveText("Command Center doesn't know ZIP 00000. Check it, or try a nearby ZIP.");
  await page.locator("[data-field=zip]").click();
  for (let i = 0; i < 5; i++) await page.locator("#keypad [data-key=back]").click();
  await keys(page, "64105");
  await page.locator("[data-out='0'][data-d='15']").click();             // the bus is 15 minutes later
  await page.locator("[data-runs=cold]").click();
  await page.locator("#setupSave").click();
  await expect(page.locator("#home")).toBeVisible();
  await expect(page.locator("#featureBig")).toHaveText(/^Moon \d+%$/);
  const f = await (await request.post("/api/grownup", { data: { pin: "2468", do: "settings" } })).json();
  expect([f.zip, f.runs, f.outside_times[0], f.has_pin]).toEqual(["64105", "cold", "07:45", true]);
});

test("changing setup later goes through the grown-up PIN, and only then shows the ZIP", async ({ page }) => {
  await open(page, "setup");
  await expect(page.locator("#grownup")).toBeVisible();
  await expect(page.locator("#guGateMsg")).toHaveText("Enter the grown-up PIN to change setup.");
  for (const k of "1234") await page.locator(`[data-gk="${k}"]`).click();
  await page.locator("[data-gk=ok]").click();
  await page.locator("#guSetup").click();
  await expect(page.locator("#setup")).toBeVisible();
  await expect(page.locator("[data-field=zip] b")).toHaveText("64105");
  await page.locator("[data-runs=warm]").click();
  await page.locator("#setupSave").click();
  await expect(page.locator("#home")).toBeVisible();
});

// a slow drag (no flick): hold still at the end so the wheel stops where the finger did
async function drag(page, from, to) {
  await page.mouse.move(from.x, from.y); await page.mouse.down();
  for (let i = 1; i <= 12; i++) await page.mouse.move(from.x + (to.x - from.x) * i / 12, from.y + (to.y - from.y) * i / 12);
  for (let i = 0; i < 6; i++) { await page.waitForTimeout(20); await page.mouse.move(to.x, to.y); }
  await page.mouse.up();
}
const middle = async loc => { const b = await loc.boundingBox(); return { x: b.x + b.width / 2, y: b.y + b.height / 2 }; };

test("alarms: swipe the time, slide across the days, up to five each on or off, saved as you go", async ({ page, request }) => {
  await open(page);
  await expect(page.locator("#alarmBtn")).toHaveText("ALARM 7:00 AM");
  await page.locator("#alarmBtn").click();
  await expect(page.locator("#alarmset")).toBeVisible();
  await accessible(page); await tidy(page, "the alarm screen");
  const hour = page.locator("#alHour"), min = page.locator("#alMin");
  await expect(hour).toHaveAttribute("aria-valuetext", "7");
  const h = await middle(hour);
  await drag(page, h, { x: h.x, y: h.y + 96 });                                  // pull the hour wheel down one: 6
  await expect(hour).toHaveAttribute("aria-valuetext", "6");
  const m = await middle(min);
  await page.mouse.click(m.x, m.y + 96);                                          // tap the number under the minutes
  await expect(min).toHaveAttribute("aria-valuetext", "05");
  await drag(page, m, { x: m.x, y: m.y - 4 * 96 });                              // push it up four: 25
  await expect(min).toHaveAttribute("aria-valuetext", "25");
  await min.focus();
  for (const want of ["30", "35", "40", "45"]) { await page.keyboard.press("ArrowUp"); await expect(min).toHaveAttribute("aria-valuetext", want); }
  await expect(page.locator("#alMsg")).toHaveText("Saved");                     // nobody pressed Save
  await expect(page.locator("#alState")).toHaveText("Rings Mon 6:45 AM");
  await expect(page.locator("#alarmBtn")).toHaveText("ALARM 6:45 AM");

  await drag(page, await middle(page.locator("[data-day=fri]")), await middle(page.locator("[data-day=sun]")));   // Fri is on: slide turns off
  await expect(page.locator("#alDays [aria-pressed=true]")).toHaveText(["Mon", "Tue", "Wed", "Thu"]);
  await expect(page.locator(".slot").first()).toContainText("MON–THU");

  await page.locator("#alNew").click();                                           // late-start Fridays
  await expect(page.locator("#alState")).toHaveText("On, but no days picked");
  await page.locator("[data-day=fri]").click();
  await page.locator("[data-ampm=PM]").click(); await page.locator("[data-ampm=AM]").click();
  await hour.focus(); await page.keyboard.press("ArrowUp"); await expect(hour).toHaveAttribute("aria-valuetext", "8");
  await page.locator("[data-sound=morse]").click();
  await page.locator("[data-glow='20']").click();
  await expect(page.locator("#alState")).toHaveText("Rings Fri 8:00 AM");
  await page.locator("#alNew").click();
  await page.locator("[data-preset=weekends]").click();
  await expect(page.locator("#alState")).toHaveText("Rings Sun 7:00 AM");
  await tidy(page, "three alarms");

  await page.locator("[data-slot-on='0']").click();                              // school mornings off for the holidays
  await expect(page.locator("[data-slot-on='0']")).toHaveAttribute("aria-checked", "false");
  await expect(page.locator("#alState")).toHaveText("Rings Sun 7:00 AM");        // still showing the one picked
  await expect(page.locator("#alarmBtn")).toHaveText("ALARM 7:00 AM");          // the next to ring now: Sunday's
  await expect(page.locator("#alMsg")).toHaveText("Saved");
  const saved = (await (await request.get("/api/settings")).json()).alarms;
  expect(saved.map(a => [a.id, a.enabled, a.time, a.days.join(), a.sound, a.glow_minutes])).toEqual([
    [1, false, "06:45", "mon,tue,wed,thu", "chimes", 10], [2, true, "08:00", "fri", "morse", 20], [3, true, "07:00", "sat,sun", "chimes", 10]]);

  await page.locator("[data-slot='1']").click();
  await page.locator("#alRemove").click();
  await expect(page.locator("#alRemove")).toHaveText("Tap again to remove");
  await page.locator("#alRemove").click();
  await expect(page.locator(".slot")).toHaveCount(2);
  for (let i = 0; i < 3; i++) await page.locator("#alNew").click();
  await expect(page.locator(".slot")).toHaveCount(5);
  await expect(page.locator("#alNew")).toHaveCount(0);                            // five is the most
  await tidy(page, "five alarms");
  await page.locator("#alBack").click();                                         // leaving saves what's waiting
  await expect.poll(async () => (await (await request.get("/api/settings")).json()).alarms.map(a => a.id)).toEqual([1, 3, 2, 4, 5]);
  await open(page, "alarmset");
  await expect(page.locator(".slot")).toHaveCount(5);
  await expect(page.locator(".slot").first()).toHaveClass(/off/);
});

test("alarms: a spin lands on the alarm it started on, Remove forgets when you leave, focus stays put", async ({ page, request }) => {
  await request.post("/api/alarm/settings", { data: { alarms: [{ time: "06:45", days: ["mon"], enabled: true, glow_minutes: 10 },
                                                                { time: "09:00", days: ["sat"], enabled: true, glow_minutes: 15 }] } });
  await open(page); await page.locator("#alarmBtn").click();
  const hour = page.locator("#alHour");
  await expect(hour).toHaveAttribute("aria-valuetext", "6");
  const h = await middle(hour);
  await page.mouse.move(h.x, h.y); await page.mouse.down();                     // a quick flick up on the first alarm...
  for (let i = 1; i <= 4; i++) await page.mouse.move(h.x, h.y - 60 * i);
  await page.mouse.up();
  await page.locator("[data-slot='1']").click();                                 // ...and straight to the second
  await expect(hour).toHaveAttribute("aria-valuetext", "9");                    // the second is untouched
  await expect(page.locator("[data-glow='15']")).toHaveAttribute("aria-pressed", "true");
  await expect.poll(async () => (await (await request.get("/api/settings")).json()).alarms.map(a => a.time)).not.toEqual(["06:45", "09:00"]);
  const times = (await (await request.get("/api/settings")).json()).alarms.map(a => a.time);
  expect(times[1]).toBe("09:00"); expect(times[0]).not.toBe("06:45");

  await page.locator("#alRemove").click();
  await expect(page.locator("#alRemove")).toHaveText("Tap again to remove");
  await page.locator("#alBack").click();
  await page.locator("#alarmBtn").click();
  await expect(page.locator("#alRemove")).toHaveText("Remove");                 // a fresh visit asks again

  await page.locator("[data-day=tue]").focus();
  await page.keyboard.press("Space");
  await expect(page.locator("[data-day=tue]")).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator("[data-day=tue]")).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(page.locator("[data-day=wed]")).toBeFocused();
});

test("a plugged-in or Bluetooth mouse: scroll the wheels, click and drag across the days", async ({ page }) => {
  await open(page); await page.locator("#alarmBtn").click();
  const hour = page.locator("#alHour"), min = page.locator("#alMin");
  await expect(hour).toHaveAttribute("aria-valuetext", "7");
  await hour.hover();
  await page.mouse.wheel(0, 40);                                                  // one notch down: later
  await expect(hour).toHaveAttribute("aria-valuetext", "8");
  await page.mouse.wheel(0, -120);                                                // three notches up
  await expect(hour).toHaveAttribute("aria-valuetext", "5");
  await min.hover();
  for (let i = 0; i < 4; i++) await page.mouse.wheel(0, 10);                      // a trackpad: small steps add up
  await expect(min).toHaveAttribute("aria-valuetext", "05");
  await drag(page, await middle(page.locator("[data-day=sat]")), await middle(page.locator("[data-day=sun]")));
  await expect(page.locator("#alDays [aria-pressed=true]")).toHaveText(["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]);
  await expect(page.locator("#alState")).toHaveText("Rings Sun 5:05 AM");
});

test("the alarm screen with no alarms at all", async ({ page, request }) => {
  await request.post("/api/alarm/settings", { data: { alarms: [] } });
  await open(page);
  await expect(page.locator("#alarmBtn")).toHaveText("ALARM OFF");
  await page.locator("#alarmBtn").click();
  await expect(page.locator("#alNone")).toBeVisible();
  await page.locator("#alNew").click();
  await expect(page.locator("#alEdit")).toBeVisible();
  await page.locator("[data-preset=all]").click();
  await expect(page.locator("#alState")).toHaveText("Rings Sun 7:00 AM");
});

test("level 1 on build day: the tour, an alarm that rings and is silenced, and a star in the morning report", async ({ page, request }) => {
  await open(page);
  await expect(page.locator("#tiles .tile:not(.locked) .stars")).toHaveAttribute("aria-label", "0 of 3 stars");
  await expect(page.locator("#alarmBtn")).toHaveClass(/spot/);                    // the spotlight: set your alarm
  await page.locator("#feature").click();
  await expect(page.locator("#apod b")).not.toBeEmpty();
  await expect(page.locator("#apod b")).not.toHaveText("Today's picture hasn't arrived yet");
  await page.locator("#apod").click();
  await page.locator("#pop").click();
  await page.locator("#moonRow").click();
  await expect(page.locator(".cal .d")).toHaveCount(35);
  await page.locator("#pop").click();
  await request.post("/api/alarm/settings", { data: { enabled: true, time: "18:25", days: ["sat"], glow_minutes: 10 } });
  await page.reload();                          // set from outside the screen, which looks once a minute at night
  await expect(page.locator("#ring")).toBeVisible({ timeout: 10000 });          // it's 6:30: ringing
  await page.locator("#silence").click();
  await expect(page.locator("#wakeNews")).toContainText("Star earned: Sky Command, level 1 (Get it working)");
  await page.locator("#bedside").click({ position: { x: 640, y: 100 } });
  await expect(page.locator("#tiles .tile:not(.locked) .stars")).toHaveAttribute("aria-label", "1 of 3 stars");
  await expect(page.locator("#news")).toBeHidden();                               // seen on the wake-up screen
});

test("levels: level 2 opens after level 1, with next chances, and a locked level 3", async ({ page, request }) => {
  await open(page, "sky");
  await page.locator("#levelsBtn").click();
  await expect(page.locator("[data-tab='1']")).toHaveAttribute("aria-selected", "true");
  await expect(page.locator(".task")).toHaveCount(3);
  await expect(page.locator(".task").first()).toHaveClass(/done/);
  await page.locator("[data-tab='2']").click();
  await expect(page.locator(".locked-note")).toHaveText("Earn level 1's star to open this one.");
  await level1Done(request);
  await open(page, "levels");
  await expect(page.locator("[data-tab='2']")).toHaveAttribute("aria-selected", "true");
  await expect(page.locator("[data-id='m01-l2-planet'] .chance")).toHaveText("TONIGHT: SATURN, LOOK SOUTH, FROM 6:30 PM.");
  await expect(page.locator("[data-id='m01-l2-station'] .chance")).toHaveText("NEXT PASS: SAT 6:40 PM, FROM THE NORTH-WEST, VERY BRIGHT.");
  await expect(page.locator(".lv-note")).toContainText("Any two earn the star");
  await accessible(page);
  await page.locator("[data-tab='3']").click();
  await expect(page.locator(".locked-note")).toBeVisible();
  await open(page, "sky");
  await expect(page.locator("#moonRow")).toHaveClass(/spot/);                     // the spotlight moved on
});

test("Moonspotting: when you looked, how you pointed, checked against the real sky", async ({ page, request }) => {
  await level1Done(request);
  await open(page, "levels");
  await page.locator("[data-id='m01-l2-moon'] [data-form=moonspot]").click();
  await expect(page.locator("#form")).toBeVisible();
  await expect(page.locator("#formSend")).toBeDisabled();
  await expect(page.locator(".angle")).toHaveCount(5);
  await accessible(page);
  await page.locator(".angle").nth(2).click();
  await expect(page.locator("#formSend")).toBeDisabled();                     // which way you faced, too
  await page.locator("[data-facing=W]").click();
  await page.locator("#formSend").click();
  await expect(page.locator("#formMsg")).toHaveText("At that time it was below the horizon. Check the time you looked. Look again, then try once more.");
  for (let i = 0; i < 11; i++) await page.locator("[data-f='-60']").click();
  await expect(page.locator(".stepper.big b")).toHaveText("Today 7:30 AM");
  await page.locator("#formSend").click();
  await expect(page.locator("#formMsg")).toHaveText("Yes! At 7:30 AM the moon was halfway up (about 42 degrees), in the west.");
  await expect(page.locator("#formSend")).toBeHidden();
  await page.locator("#formClose").click();
  await expect(page.locator("[data-id='m01-l2-moon'] .t-meta")).toContainText("1 OF 3");
  await page.locator("[data-id='m01-l2-moon'] [data-form=why]").click();
  await page.locator("[data-choice='0']").click();
  await page.locator("#formSend").click();
  await expect(page.locator("#formMsg")).toContainText("Half the moon is always lit by the sun.");
  await expect(page.locator("#formSend")).toBeHidden();                       // one answer a night
});

test("logging the space station, a planet, and the star they earn", async ({ page, request }) => {
  await level1Done(request);
  await open(page, "levels");
  await page.locator("[data-id='m01-l2-station'] [data-form=station]").click();
  await page.locator("[data-pass]").first().click();
  await page.locator("[data-to=NE]").click();
  await page.locator("[data-fades='1']").click();
  await accessible(page);
  await page.locator("#formSend").click();
  await expect(page.locator("#formMsg")).toHaveText("Logged! It faded out in the north-east as it went into Earth's shadow.");
  await expect(page.locator("#cheer")).toContainText("Space station sightings: your first!");
  await page.locator("#cheer").click();
  await page.locator("#formClose").click();
  await page.locator("[data-id='m01-l2-planet'] [data-form=planet]").click();
  await page.locator("[data-planet=Saturn]").click();
  await page.locator("[data-facing=SE]").click();
  await page.locator(".angle").nth(2).click();
  await page.locator("#formSend").click();
  await expect(page.locator("#cheer")).toContainText("Star earned: Sky Command, level 2 (Figure it out)");
  await page.locator("#cheer").click();
  await page.locator("#formClose").click();
  await expect(page.locator("[data-tab='2'] span")).toHaveText("STAR EARNED");
  await open(page);
  await expect(page.locator("#tiles .tile:not(.locked) .stars")).toHaveAttribute("aria-label", "2 of 3 stars");
});

test("level 3: predict the full moon after next", async ({ page, request }) => {
  await level1Done(request);
  for (const t of ["m01-l2-moon", "m01-l2-planet"]) await mark(request, t);
  await open(page, "levels");
  await expect(page.locator("[data-tab='3']")).toHaveAttribute("aria-selected", "true");
  await page.locator("[data-id='m01-l3-full-moon'] [data-form=predict]").click();
  // 01:28 UTC on 24 Dec is 7:28 PM on the 23rd in Kansas City
  await expect(page.locator(".f-q")).toHaveText("The next full moon is Wednesday, December 23. When will the one after that be?");
  for (let i = 0; i < 4; i++) await page.locator("[data-days='7']").click();
  for (let i = 0; i < 2; i++) await page.locator("[data-days='1']").click();
  await expect(page.locator(".stepper.big b")).toHaveText("Fri, Jan 22");
  await page.locator("#formSend").click();
  await expect(page.locator("#formMsg")).toHaveText("Spot on! The full moon after next is Fri Jan 22. You predicted the sky.");
});

test("news shows on the home screen in the daytime, one at a time, each gone once it's been seen", async ({ page, request }) => {
  await request.post("/api/log", { data: { form: "planet", planet: "Saturn", minutes_ago: 0, angle: 2, facing: "SE" } });  // seen as it's earned
  await request.post("/api/log", { data: { form: "station", pass: "2026-11-27T17:51-06:00", fades: true, to: "NE" } });
  await request.post("/api/news/seen", { data: { ids: ["e0:milestone:station-sightings:1"] } });
  await level1Done(request);                                                     // marked by a grown-up: news
  await open(page);
  await expect(page.locator("#news")).toContainText("Star earned: Sky Command, level 1");   // and level 2 waits its turn
  await expect(page.locator("#news small")).toHaveText("1 MORE · TAP FOR NEXT");
  await page.locator("#news").click();
  await expect(page.locator("#news")).toContainText("Star earned: Sky Command, level 2");
  await expect(page.locator("#news small")).toHaveText("TAP TO CLOSE");
  await page.locator("#news").click();
  await expect(page.locator("#news")).toBeHidden();
});

test("news after a reload stays gone", async ({ page, request }) => {
  await level1Done(request);
  await open(page);
  await expect(page.locator("#news")).toContainText("Star earned: Sky Command, level 1");
  await page.locator("#news").click();
  await expect(page.locator("#news")).toBeHidden();
  await page.reload();
  await expect(page.locator("#tiles .stars")).toHaveAttribute("aria-label", "1 of 3 stars");
  await expect(page.locator("#news")).toBeHidden();
});

test("logbook: rings for what you found, the station's own totals", async ({ page, request }) => {
  await request.post("/api/log", { data: { form: "planet", planet: "Saturn", minutes_ago: 0, angle: 2, facing: "SE" } });
  await open(page);
  await page.locator("#logbookBtn").click();
  await expect(page.locator("#logbook")).toBeVisible();
  await expect(page.locator("#lbRank")).toHaveText("LOGBOOK · RANK: CADET");
  await expect(page.locator("#lbRings .lb-ring")).toHaveCount(3);
  await expect(page.locator(".lb-ring").filter({ hasText: "Planets seen" }).locator("[role=img]")).toHaveAttribute("aria-label", "Planets seen: 1, next milestone 3");
  await expect(page.locator("#lbStation")).toHaveText("Days online: 1");
  await expect(page.locator("#lbMore")).toContainText("Planets seen: 1");
  await accessible(page);
});

test("the logbook keeps counting after a task is done", async ({ page, request }) => {
  await level1Done(request);
  await request.post("/api/log", { data: { form: "planet", planet: "Saturn", minutes_ago: 0, angle: 2, facing: "SE" } });
  await open(page, "logbook");
  const planets = page.locator(".lb-ring").filter({ hasText: "Planets seen" });
  await planets.getByRole("button", { name: "Log one" }).click();
  await expect(page.locator("#formTitle")).toHaveText("Log a planet");
  await page.locator("[data-planet=Saturn]").click();
  await page.locator("[data-facing=SE]").click();
  await page.locator(".angle").nth(2).click();
  await page.locator("#formSend").click();
  await expect(page.locator("#formMsg")).toHaveText("Saturn is already in your logbook. Can you find a different planet?");
});

test("grown-ups: PIN, summary, mark done, new explorer", async ({ page }) => {
  await open(page, "logbook");
  await page.locator("#logbook [data-open=grownup]").click();
  for (const k of "0000") await page.locator(`[data-gk="${k}"]`).click();
  await page.locator("[data-gk=ok]").click();
  await expect(page.locator("#guGateMsg")).toHaveText("That grown-up PIN isn't right.");
  await accessible(page);
  for (const k of "1234") await page.locator(`[data-gk="${k}"]`).click();
  await page.locator("[data-gk=ok]").click();
  await expect(page.locator("#guMain")).toBeVisible();
  await expect(page.locator("#guTasks .gu-row")).toHaveCount(9);
  await expect(page.locator("#guIdeas")).toHaveText("None yet: they come with each star.");
  await page.locator("[data-mark='m01-l1-alarm']").click();
  await expect(page.locator("#guMsg")).toHaveText("Marked done.");
  await page.locator("[data-mark='m01-l1-tour']").click();
  await expect(page.locator("#guIdeas")).toHaveText("Your sky, calculated");
  await accessible(page);
  await page.locator("#guExplorer").click();
  await expect(page.locator("#guExplorer")).toHaveText("Tap again: start a new explorer");
  await page.locator("#guExplorer").click();
  await expect(page.locator("#guMsg")).toHaveText("A new explorer starts fresh. Earlier catches stay as house records.");
  await expect(page.locator("#guIdeas")).toHaveText("None yet: they come with each star.");
  await page.locator("#guExport").click();
  await expect(page.locator("#guMsg")).toHaveText("Plug in a USB stick, then try again.");
});

// A Pi without the design fonts falls back to wide ones (DejaVu on Raspberry Pi OS and on CI), so check both.
const WIDE = `:root { --display: "DejaVu Sans", Verdana, sans-serif !important; --body: "DejaVu Sans", Verdana, sans-serif !important;
  --mono: "DejaVu Sans Mono", Menlo, monospace !important; }`;
for (const [fonts, css] of [["its own fonts", null], ["wide fallback fonts", WIDE]])
test(`every screen, pop-up and form is laid out cleanly at 1280x720, with ${fonts}`, async ({ page, request }) => {
  if (css) await page.addInitScript(rule => document.addEventListener("DOMContentLoaded", () => {
    const s = document.createElement("style"); s.textContent = rule; document.head.append(s);
  }), css);
  const found = [];
  const look = async where => { for (const p of await problems(page)) found.push(`${where}: ${p}`); };
  const pin = async () => { for (const k of "1234") await page.locator(`[data-gk="${k}"]`).click(); await page.locator("[data-gk=ok]").click(); };

  await open(page); await expect(page.locator("#featureBig")).toHaveText(/Moon/); await look("home");
  await open(page, "sky"); await expect(page.locator("#moonItems .moon-day")).toHaveCount(5); await look("Sky Command");
  await page.locator("#apod").click(); await look("NASA picture"); await page.locator("#pop").click();
  await page.locator("#moonRow").click(); await expect(page.locator(".cal .d")).toHaveCount(35); await look("sky calendar"); await page.locator("#pop").click();

  for (const time of ["07:00", "22:55"]) {                                    // the widest time there is: 10:55 PM
    await request.post("/api/alarm/settings", { data: { enabled: true, time, days: ["mon"], glow_minutes: 30 } });
    await open(page); await page.locator("#alarmBtn").click(); await expect(page.locator("#alarmset")).toBeVisible();
    await look(`alarm at ${time}`);
  }

  await request.post("/api/alarm/settings", { data: { alarms: [1, 2, 3, 4, 5].map(i => ({ time: `${9 + i}:55`.padStart(5, "0"), days: ["mon", "wed", "thu", "sat"], enabled: i % 2 === 0, glow_minutes: 30, sound: "morse" })) } });
  await open(page); await page.locator("#alarmBtn").click(); await expect(page.locator(".slot")).toHaveCount(5); await look("five alarms");
  await request.post("/api/alarm/settings", { data: { alarms: [{ time: "07:00", days: ["mon"], enabled: true, glow_minutes: 10 }] } });

  await open(page, "levels"); await expect(page.locator(".task").first()).toBeVisible(); await look("levels 1");
  await level1Done(request);
  for (const tab of ["2", "3"]) {
    if (tab === "3") for (const t of ["m01-l2-moon", "m01-l2-planet"]) await mark(request, t);
    await open(page, "levels"); await page.locator(`[data-tab='${tab}']`).click(); await look(`levels ${tab}`);
    const forms = page.locator("#levels [data-form]");
    for (let i = 0; i < await forms.count(); i++) {
      const name = await forms.nth(i).getAttribute("data-form");
      await forms.nth(i).click(); await expect(page.locator("#form")).toBeVisible(); await look(`form ${name}`);
      await page.locator("#formClose").click(); await expect(page.locator("#form")).toBeHidden();
    }
  }
  await open(page, "logbook"); await expect(page.locator("#lbRings .lb-ring")).toHaveCount(3); await look("logbook");
  await page.locator("#logbook [data-open=grownup]").click(); await look("grown-up PIN");
  await pin(); await expect(page.locator("#guMain")).toBeVisible(); await look("grown-ups");
  await page.locator("#guSetup").click(); await expect(page.locator("#setup")).toBeVisible(); await look("setup");

  await request.post("/api/alarm/settings", { data: { enabled: true, time: "18:35", days: ["sat"], glow_minutes: 10 } });
  await open(page); await expect(page.locator("#bedSub")).toContainText("WAKING UP", { timeout: 10000 }); await look("sunrise glow");
  await request.post("/api/alarm/settings", { data: { enabled: true, time: "18:25", days: ["sat"], glow_minutes: 10 } });
  await expect(page.locator("#ring")).toBeVisible({ timeout: 10000 }); await look("ringing");
  await page.locator("#silence").click(); await expect(page.locator("#bedSub")).toContainText("GOOD MORNING"); await look("good morning");

  expect(found).toEqual([]);
});

test.describe("mission codes", () => {
  const typeCode = async (page, code) => {
    await page.locator("#codeBtn").click();
    for (const d of code) await page.locator(`#pad [data-k="${d}"]`).click();
    await page.locator('#pad [data-k="go"]').click();
  };

  test("a mission code wakes its tile, which waits for Plugged in", async ({ page }) => {
    await open(page);
    await expect(page.locator("#tiles .tile.waiting")).toHaveCount(0);
    await typeCode(page, "1090");
    await expect(page.locator("#codeSay")).toContainText("Plane Spotter is awake");
    await page.locator("#code .back").click();
    await expect(page.locator("#tiles .tile.waiting")).toHaveCount(1);
    await expect(page.locator("#tiles .tile.waiting")).toContainText("Asleep until your hardware is on");
    await expect(page.locator("#powers")).toHaveText("POWERS 1/12");           // waiting isn't running yet
  });

  test("a wrong code says so and wakes nothing", async ({ page }) => {
    await open(page);
    await typeCode(page, "1234");
    await expect(page.locator("#codeSay")).toContainText("doesn't match a mission");
    await page.locator("#code .back").click();
    await expect(page.locator("#tiles .tile.waiting")).toHaveCount(0);
  });

  test("tapping Plugged in with no receiver offers 'it is plugged in', which goes live", async ({ page }) => {
    await open(page);
    await typeCode(page, "1090");
    await page.locator("#code .back").click();
    await page.locator("[data-plug]").click();
    await expect(page.locator("#tiles .tile.waiting small")).toContainText("can't see your receiver stick");
    await page.locator("[data-plug]").click();
    await expect(page.locator("#tiles .tile.waiting")).toHaveCount(0);
    await expect(page.locator("#powers")).toHaveText("POWERS 2/12");
  });

  test("the number pad works on touch-sized buttons and stops at six digits", async ({ page }) => {
    await open(page);
    await page.locator("#codeBtn").click();
    await accessible(page);
    for (const d of "12345678") await page.locator(`#pad [data-k="${d}"]`).click();
    await expect(page.locator("#codeShow")).toHaveText("123456");
    await page.locator('#pad [data-k="del"]').click();
    await expect(page.locator("#codeShow")).toHaveText("12345");
    const box = await page.locator('#pad [data-k="5"]').boundingBox();
    expect(box.width).toBeGreaterThanOrEqual(64);
    expect(box.height).toBeGreaterThanOrEqual(64);
  });
});
