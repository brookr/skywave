// Layout check for whatever the Command Center is showing: the screen, or the pop-up or form on top of it.
// The test fails if any of these happens:
// - A button sticks out of the stage or out of the panel it belongs to.
// - Two buttons overlap.
// - Text spills out of its button.
// - A panel's content overflows it (unless the panel scrolls).
// - A row of choices wraps on its own so one button sits alone on the last line.
// Axe checks the accessibility rules; this checks what an eye would catch.
const { expect } = require("@playwright/test");

async function problems(page) {
  return page.evaluate(() => {
    const out = [];
    const shown = el => {
      const r = el.getBoundingClientRect();
      return r.width > 0 && r.height > 0 && !el.closest("[hidden]") && getComputedStyle(el).visibility !== "hidden";
    };
    const label = el => (el.id ? "#" + el.id : el.tagName.toLowerCase() + (typeof el.className === "string" && el.className.trim() ? "." + el.className.trim().split(/\s+/).join(".") : ""))
      + ` "${(el.getAttribute("aria-label") || el.textContent || "").trim().replace(/\s+/g, " ").slice(0, 24)}"`;
    const within = (a, b) => a.left >= b.left - 1 && a.right <= b.right + 1 && a.top >= b.top - 1 && a.bottom <= b.bottom + 1;
    const scrolls = el => /(auto|scroll)/.test(getComputedStyle(el).overflowY + getComputedStyle(el).overflowX);

    const $ = id => document.getElementById(id);
    const layer = [$("form"), $("pop")].find(x => x && !x.hidden) || document.querySelector(".screen:not([hidden])");
    const stage = $("stage").getBoundingClientRect();
    const buttons = [...layer.querySelectorAll("button, input, select, textarea, a[href], [role=button]")].filter(shown);

    for (const b of buttons) {
      const r = b.getBoundingClientRect();
      if (!within(r, stage)) out.push(`${label(b)} sticks out of the screen`);
      const panel = b.parentElement.closest(".panel");
      if (panel && layer.contains(panel) && !scrolls(panel) && !within(r, panel.getBoundingClientRect())) out.push(`${label(b)} sticks out of its panel`);
      const text = document.createRange();                 // the words and icons themselves, not glow rings drawn around
      text.selectNodeContents(b);
      if (b.textContent.trim() && !within(text.getBoundingClientRect(), r)) out.push(`${label(b)}: text spills out`);
    }
    for (let i = 0; i < buttons.length; i++) for (let j = i + 1; j < buttons.length; j++) {
      const [a, b] = [buttons[i], buttons[j]];
      if (a.contains(b) || b.contains(a)) continue;
      const p = a.getBoundingClientRect(), q = b.getBoundingClientRect();
      const w = Math.min(p.right, q.right) - Math.max(p.left, q.left), h = Math.min(p.bottom, q.bottom) - Math.max(p.top, q.top);
      if (w > 1 && h > 1) out.push(`${label(a)} overlaps ${label(b)}`);
    }
    for (const panel of [...layer.querySelectorAll(".panel")].filter(shown)) {
      if (scrolls(panel)) continue;
      if (panel.scrollWidth > panel.clientWidth + 1 || panel.scrollHeight > panel.clientHeight + 1) out.push(`${label(panel)}: content overflows the panel`);
    }
    // A wrapped row of choices with one left over looks like a mistake: lay them out to fit, or in even rows.
    const groups = new Set(buttons.filter(b => b.parentElement.children.length >= 3).map(b => b.parentElement));
    for (const g of groups) {
      const kids = [...g.children].filter(k => k.matches("button") && shown(k));
      const css = getComputedStyle(g);                     // a grid lines things up in columns on purpose: only free-wrapping rows
      if (kids.length < 3 || !css.display.includes("flex") || css.flexWrap !== "wrap") continue;
      const lines = [];                                    // a button starts a new line when it's below the last line
      for (const k of kids) {
        const r = k.getBoundingClientRect(), last = lines.at(-1);
        if (last && r.top < last.bottom - 1) { last.n++; last.bottom = Math.max(last.bottom, r.bottom); } else lines.push({ n: 1, bottom: r.bottom });
      }
      const counts = lines.map(l => l.n);                  // one per line is a column, which is fine; 3 + 1 is not
      if (counts.length > 1 && Math.max(...counts) > 1 && counts.at(-1) === 1) out.push(`${label(g)}: "${kids.at(-1).textContent.trim()}" sits alone on its own line`);
    }
    return out;
  });
}

async function tidy(page, where = "") {
  expect(await problems(page), `layout${where ? " of " + where : ""}`).toEqual([]);
}

module.exports = { tidy, problems };
