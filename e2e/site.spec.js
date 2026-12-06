// The public GitHub Pages site, built from kit/ exactly as CI builds it.
const { test, expect } = require("@playwright/test");
const AxeBuilder = require("@axe-core/playwright").default;

test.beforeEach(async ({ page }, info) => {
  await page.route(url => !["localhost", "127.0.0.1"].includes(url.hostname) && !/fonts\.(googleapis|gstatic)\.com$/.test(url.hostname),
    route => route.abort());
  const errors = [];
  page.on("pageerror", e => errors.push(String(e)));
  info.pageErrors = errors;
});

test.afterEach(async ({}, info) => {
  expect(info.pageErrors, "no script errors").toEqual([]);
});

const PAGES = ["/", "/crate.html", "/guide/", "/guide/m01.html", "/guide/m01-book.html"];

for (const path of PAGES) {
  test(`${path} has no serious accessibility problems`, async ({ page }) => {
    await page.goto(path);
    const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa"]).analyze();
    const serious = violations.filter(v => ["serious", "critical"].includes(v.impact));
    expect(serious.map(v => `${v.id}: ${v.nodes.length} × ${v.nodes[0].target}`)).toEqual([]);
  });

  test(`${path} fits a phone without sideways scrolling`, async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    await page.goto(path);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(376);
  });
}

test("kid page shows all twelve missions and leads grown-ups to the crate guide, then Box 1's build guide", async ({ page }) => {
  await page.goto("/");
  for (const name of ["Sky Command", "Fox Hunt"]) await expect(page.getByText(name).first()).toBeVisible();
  await expect(page.locator(".plan.best .amt")).toHaveText(/^\$[\d,]+ a year$/);       // what a year costs, from the parts list
  await page.getByRole("link", { name: /crate guide/i }).first().click();
  await expect(page).toHaveURL(/\/crate\.html$/);
  await expect(page.locator("details.box")).toHaveCount(12);
  await page.locator(".crate").first().click();                                         // a crate in the year strip opens its box
  await expect(page.locator("#box-1")).toHaveAttribute("open", "");
  await expect(page.locator("#box-1 .order tr.store").first()).toContainText("PiShop");
  await page.locator("#box-1").getByRole("link", { name: "Grown-up build guide" }).click();
  await expect(page.locator("h1")).toHaveText("Sky Command");
});

test("crate guide: each box is an order per store with how early to order", async ({ page }) => {
  await page.goto("/crate.html#box-6");
  await expect(page.locator("#box-6")).toHaveAttribute("open", "");
  await expect(page.locator("#box-6 .sum-r .ahead")).toHaveText("order 8 weeks ahead");   // the shortwave stick ships from China
  await expect(page.locator("#box-4 .sum-r .ahead")).toHaveText("order 3 weeks ahead");
  await expect(page.locator("#box-6 .sum-r .prep")).toHaveText(/^about \d+ min of prep$/);
  await expect(page.locator("#box-1 .printlist a")).toHaveText(["Mission book and patch", "Grown-up build guide"]);
  await expect(page.locator("#box-2 .printlist")).toContainText("still being written");
});

test("guide index links to Mission 1 and says it's a draft", async ({ page }) => {
  await page.goto("/guide/");
  await expect(page.locator(".missions li")).toHaveCount(12);
  await expect(page.locator(".missions li").first()).toContainText("Draft: help us test it");
  await page.getByRole("link", { name: "Mission 1: Sky Command" }).click();
  await expect(page.locator("h1")).toHaveText("Sky Command");
});

test("Mission 1 guide: parts, steps, checks and feedback links", async ({ page }) => {
  await page.goto("/guide/m01.html");
  const rows = page.locator("table tbody tr");
  expect(await rows.count()).toBeGreaterThan(5);
  await expect(page.locator("table")).not.toContainText(/shipping/i);
  const steps = page.locator(".step");
  await expect(steps).toHaveCount(10);
  for (const s of await steps.all()) {
    await expect(s.locator(".check")).toContainText("Check it works:");
    await expect(s.getByRole("link", { name: "This step worked" })).toHaveAttribute("href", /github\.com\/.+\/issues\/new\?/);
    await expect(s.getByRole("link", { name: "I got stuck" })).toHaveAttribute("href", /labels=feedback%2Cstuck/);
  }
  await expect(page.locator("#m01-s01")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Three levels" })).toBeVisible();
  await expect(page.locator(".level")).toHaveCount(3);
  await page.getByRole("link", { name: "Print the mission book" }).click();
  await expect(page.locator("h1").first()).toHaveText("Sky Command: mission book");
});

test("the kid page shows Sky Command's three levels when its card opens", async ({ page }) => {
  await page.goto("/");
  const card = page.locator(".box").first();
  await expect(card.locator(".lv3 li")).toHaveCount(3);
  await expect(card.locator(".lv3")).toBeHidden();                                  // folded away until asked for
  await card.getByText("The build, the stars, the box").click();
  await expect(card.locator(".lv3 li").first()).toBeVisible();
  await expect(card.locator(".lv3 li").first()).toContainText("Get it working Build it, set your alarm");
  await expect(card.locator(".prep-note")).toContainText(/Your grown-up's prep for this box: about \d+ min/);
  await expect(page.locator(".box").nth(1).locator(".lv3")).toHaveCount(0);
  await expect(page.locator(".box").nth(1).locator(".lv-soon")).toHaveCount(1);
});

test("every mission card shows its three stars, and the patch strip jumps to a card and opens it", async ({ page }) => {
  await page.goto("/");
  await expect(page.locator(".box")).toHaveCount(12);
  for (const box of await page.locator(".box").all()) await expect(box.locator(".stars .lv-star")).toHaveCount(3);
  await expect(page.locator(".box details.more[open]")).toHaveCount(0);
  const cardHeights = await page.locator(".box").evaluateAll(bs => bs.map(b => b.getBoundingClientRect().height));
  expect(Math.max(...cardHeights)).toBeLessThan(760);                                  // Mission 1 used to run past 1,000px
  await page.locator("#jump").getByRole("link", { name: /Fox Hunt/ }).click();
  await expect(page).toHaveURL(/#mission-12$/);
  await expect(page.locator("#mission-12 details.more")).toHaveAttribute("open", "");
  await expect(page.locator("#mission-12")).toBeInViewport();
  const targets = await page.locator("#jump a").evaluateAll(as => as.map(a => !!document.querySelector(`article${a.getAttribute("href")}`)));
  expect(targets).toEqual(Array(12).fill(true));                                       // every link lands on a card
  await page.locator("#mission-12 details.more > summary").click();                    // close it, then the same link again
  await expect(page.locator("#mission-12 details.more")).not.toHaveAttribute("open", "");
  await page.locator("#jump").getByRole("link", { name: /Fox Hunt/ }).click();
  await expect(page.locator("#mission-12 details.more")).toHaveAttribute("open", "");
  await page.getByRole("button", { name: "See Weather Watcher on screen" }).click();    // the screen demo still works
  await expect(page.locator("#fName")).toHaveText("Weather Watcher");
});

test("a mission link opens that card on arrival", async ({ page }) => {
  await page.goto("/#mission-4");
  await expect(page.locator("#mission-4 details.more")).toHaveAttribute("open", "");
  await expect(page.locator("#mission-1 details.more")).not.toHaveAttribute("open", "");
});

// ---------- light and dark ----------
test("pages follow the device, a pick sticks across pages, and picking it again goes back to the device", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await page.goto("/");
  const bg = () => page.evaluate(() => getComputedStyle(document.body).backgroundColor);
  const dark = await bg();
  await expect(page.locator(".oc-theme button[aria-pressed=true]")).toHaveCount(0);   // nothing picked: following the device
  await page.getByRole("button", { name: "Light" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await expect(page.getByRole("button", { name: "Light" })).toHaveAttribute("aria-pressed", "true");
  expect(await bg()).not.toBe(dark);
  await page.goto("/crate.html");                                                      // the pick carries to other pages
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await page.getByRole("button", { name: "Light" }).click();                           // click it again: back to the device
  await expect(page.locator("html")).not.toHaveAttribute("data-theme", /.+/);
  expect(await page.evaluate(() => localStorage.getItem("oc-theme"))).toBeNull();
  await page.goto("/");
  expect(await bg()).toBe(dark);
  await page.emulateMedia({ colorScheme: "light" });
  await page.getByRole("button", { name: "Dark" }).click();
  expect(await bg()).toBe(dark);
});

for (const path of PAGES) {
  test(`${path} in dark has no serious accessibility problems`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: "dark" });
    await page.goto(path);
    await page.locator(".box details.more").evaluateAll(ds => ds.forEach(d => { d.open = true; }));
    await page.locator("details.box").evaluateAll(ds => ds.forEach(d => { d.open = true; }));
    const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa"]).analyze();
    const serious = violations.filter(v => ["serious", "critical"].includes(v.impact));
    expect(serious.map(v => `${v.id}: ${v.nodes.length} × ${v.nodes[0].target}`)).toEqual([]);
  });
}

// ---------- the full-screen mission demos on the kid page ----------
async function openMission(page, n) {
  await page.goto("/");
  await page.locator("#month").evaluate(el => { el.value = 12; el.dispatchEvent(new Event("input")); });
  await page.locator(`#tiles .tile[data-n="${n}"]`).click();
  await expect(page.locator("#fs")).toBeVisible();
}

test("Plane Spotter: a map with no sweep, the full plane table, and a calendar that takes predictions", async ({ page }) => {
  await openMission(page, 2);
  await expect(page.locator("#fsName")).toHaveText("Plane Spotter");
  await expect(page.locator("#fsVisual .radar.map")).toBeVisible();
  expect(await page.locator("#fsVisual .radar").evaluate(el => getComputedStyle(el, "::before").display)).toBe("none");
  await page.locator("#fsListPanel").click();
  await expect(page.locator("#fsPop .tbl tbody tr")).toHaveCount(14);
  await expect(page.locator("#fsPop")).toContainText("they're a good guess for airlines");
  await page.locator("#fsPopClose").click();
  await page.locator("#fsHistPanel").click();
  await expect(page.locator(".daycal .cal > .d")).toHaveCount(35);
  await expect(page.locator(".daycal .dq")).toHaveCount(7);                       // next week: still to predict
  await expect(page.locator(".daycal .gm")).toHaveCount(3);                       // earlier guesses, marked
  const marks = await page.locator(".daycal .gm.ok").count();
  await expect(page.locator(".cal-foot")).toContainText(`${marks} right of 3`);   // marks come from the numbers
  await page.locator(".daycal .dq").nth(2).click();
  await expect(page.locator(".cal-foot")).toContainText("Tuesday, Dec 1:");
  await expect(page.locator(".cal-foot .rival")).toContainText("Command Center guesses");
  const { violations } = await new AxeBuilder({ page }).include("#fs").withTags(["wcag2a", "wcag2aa"]).analyze();
  expect(violations.filter(v => ["serious", "critical"].includes(v.impact)).map(v => v.id)).toEqual([]);
  await expect(page.locator(".daycal .dq").nth(2)).toBeFocused();                // re-drawn, focus kept
  await page.locator(".cal-foot .pk").nth(1).click();
  await expect(page.locator(".cal-foot .locked")).toContainText("Locked in at bedtime");
  await expect(page.locator(".cal-foot .pk").nth(1)).toBeFocused();
  await expect(page.locator(".daycal .dq.guessed")).toHaveCount(1);
  await expect(page.locator("#fsPop")).toBeVisible();                             // using it doesn't close it
  await page.keyboard.press("Escape");
  await expect(page.locator("#fsPop")).toBeHidden();
  await expect(page.locator("#fsHistPanel")).toBeFocused();                       // focus goes back where it came from
});

test("Secret Messages: a link, not a radar; chat with Mission Control answers", async ({ page }) => {
  await openMission(page, 4);
  await expect(page.locator("#fsVisual .radar")).toHaveCount(0);
  await expect(page.locator("#fsVisual svg")).toHaveAttribute("aria-label", /4 of 5 bars/);
  await page.locator("#fsListPanel").click();
  await page.getByRole("tab", { name: "Mission Control" }).click();
  const before = await page.locator(".bubbles li").count();
  await page.locator("[data-ask='📡 SKY?']").click();
  await expect(page.locator(".bubbles li")).toHaveCount(before + 2);
  await expect(page.locator(".bubbles li").last()).toContainText("Moon 74%");
  await page.locator("#fsPopClose").click();
  await page.locator("#fsHistPanel").click();
  await expect(page.locator("#fsPop .tbl")).toContainText("Park (with a grown-up)");
});

test("no radar where there's no direction to show", async ({ page }) => {
  for (const n of [4, 8, 12]) {
    await openMission(page, n);
    await expect(page.locator("#fsVisual .radar")).toHaveCount(0);
  }
  for (const n of [2, 5, 11]) {
    await openMission(page, n);
    await expect(page.locator("#fsVisual .radar.map .north")).toHaveText("N");
  }
});

test("Weather Watcher's calendar shows highs and lows and asks about the low", async ({ page }) => {
  await openMission(page, 3);
  await expect(page.locator("#fsName")).toHaveText("Weather Watcher");
  await page.locator("#fsHistPanel").click();
  await expect(page.locator(".daycal .dv").first()).toContainText("°");
  await page.locator(".daycal .dq").first().click();
  await expect(page.locator(".cal-foot")).toContainText("the low:");
  await expect(page.locator(".cal-foot .rival")).toContainText("forecast says");
});

// ---------- the printed mission book ----------
test("the mission book prints as a folded booklet, every page fitting its half-sheet", async ({ page }) => {
  await page.goto("/guide/m01-book.html");
  await page.emulateMedia({ media: "print" });
  const sides = page.locator(".print-booklet .side");
  await expect(sides).toHaveCount(8);
  await expect(page.locator(".print-single")).toBeHidden();
  expect(await sides.first().locator(".page").evaluateAll(p => p.map(x => x.dataset.page))).toEqual(["16", "1"]);
  const over = await page.locator(".print-booklet .page").evaluateAll(ps => ps.filter(p => p.scrollHeight > p.clientHeight + 1).map(p => p.dataset.page));
  expect(over).toEqual([]);
  await page.emulateMedia({ media: "screen" });
  await page.getByLabel(/One side only/).check();
  await page.emulateMedia({ media: "print" });
  await expect(page.locator(".print-single")).toBeVisible();
  expect(await page.locator(".print-single .side").first().locator(".page").evaluateAll(p => p.map(x => x.dataset.page))).toEqual(["1", "2"]);
});

for (const width of [320, 375, 600]) test(`on a ${width}px phone, every mission book page shows all its text`, async ({ page }) => {
  await page.setViewportSize({ width, height: 812 });
  await page.goto("/guide/m01-book.html");
  await page.evaluate(() => document.fonts.ready);
  const pages = page.locator(".screen-pages .page");
  expect(await pages.count()).toBeGreaterThan(0);
  await expect(pages.first()).toBeVisible();
  await expect(pages.last()).toBeVisible();
  const cut = await pages.evaluateAll(ps => ps.filter(p => p.scrollHeight > p.clientHeight + 1 || p.scrollWidth > p.clientWidth + 1)
    .map(p => p.dataset.page));
  expect(cut).toEqual([]);
});

test("every mission's full screen, and every view it opens, passes the accessibility check", async ({ page }) => {
  test.setTimeout(120_000);
  const check = async what => {
    const { violations } = await new AxeBuilder({ page }).include("#fs").withTags(["wcag2a", "wcag2aa"]).analyze();
    expect(violations.filter(v => ["serious", "critical"].includes(v.impact)).map(v => `${what}: ${v.id} ${v.nodes[0].target}`)).toEqual([]);
  };
  for (let n = 1; n <= 12; n++) {
    await openMission(page, n);
    await check(`mission ${n}`);
    for (const panel of ["#fsListPanel", "#fsHistPanel"]) {
      if (await page.locator(`${panel}.tappable`).count()) {
        await page.locator(panel).click();
        await expect(page.locator("#fsPop")).toBeVisible();
        await check(`mission ${n} ${panel}`);
        await page.locator("#fsPopClose").click();
      }
    }
  }
});

test("Sky Command's calendar puts a sparkle on the clear, dark nights", async ({ page }) => {
  await openMission(page, 1);
  await page.locator("#fsHistPanel").click();
  const days = page.locator("#fsPop .cal > .d");
  await expect(days).toHaveCount(35);
  await expect(page.locator("#fsPop .cal .d.best")).toHaveCount(2);              // Nov 29 and Dec 1
  await expect(days.nth(14).locator(".ev[title^='Best night for stars']")).toHaveCount(1);
  await expect(days.nth(15).locator("svg.mk.cloudy")).toHaveCount(1);              // dark, but the forecast says clouds
  await expect(days.nth(13).locator("svg.mk")).toHaveCount(0);                     // tonight: too much moon
  await expect(page.locator("#fsPop .cal-key")).toContainText("Clear and dark: best for stars");
  await page.screenshot({ path: "test-results/kid-sky-calendar.png" });
});
