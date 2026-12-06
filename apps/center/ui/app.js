/* Command Center touchscreen. Plain JS, no build step, so it runs as-is in Chromium on the Pi. */
const $ = id => document.getElementById(id);
const api = path => fetch(path).then(r => r.ok ? r.json() : Promise.reject(r.status));
/* POST JSON; always resolves, with the server's answer (errors carry {error: "words for a person"}). */
const post = (path, body = {}) => fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
  .then(async r => ({ ok: r.ok, status: r.status, data: await r.json().catch(() => ({})) }))
  .catch(() => ({ ok: false, status: 0, data: { error: "Command Center isn't answering. Try again." } }));
let NOW_OFFSET = 0, FROZEN = null;   // live: offset to the Pi's clock. demo: the server's frozen moment
const now = () => FROZEN ? new Date(FROZEN) : new Date(Date.now() + NOW_OFFSET);
/* Everything from a feed (NASA, launches, weather) is text, never markup. */
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const safeUrl = u => /^https:\/\/[^\s"'<>]+$/.test(u || "") ? u : "";
const tz = { zone: undefined };
const fmtTime = iso => new Date(iso).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", timeZone: tz.zone });
const fmtDay = iso => new Date(iso).toLocaleDateString("en-US", { weekday: "short", timeZone: tz.zone });
const fmtDate = ymd => { const [y, m, d] = ymd.split("-").map(Number); return new Date(y, m - 1, d).toLocaleDateString("en-US", { month: "short", day: "numeric" }); };

/* ---- fit the 1280x720 stage to whatever window it is in ---- */
function fit() {               // scaled from its top-left corner and placed in the middle: never cut off at any size
  const s = Math.min(innerWidth / 1280, innerHeight / 720), st = $("stage").style;
  st.transform = `scale(${s})`; st.left = `${(innerWidth - 1280 * s) / 2}px`; st.top = `${(innerHeight - 720 * s) / 2}px`;
}
addEventListener("resize", fit); fit();

/* ---- moon drawing: lit side on the right while waxing (northern hemisphere) ---- */
function moonSvg(k, waxing, cls = "") {
  const r = 20, c = 22, rx = (r * Math.abs(1 - 2 * k)).toFixed(2), gib = k > .5;
  const a = waxing ? 1 : 0, b = waxing ? (gib ? 1 : 0) : (gib ? 0 : 1);
  const lit = k > .995 ? `<circle cx="${c}" cy="${c}" r="${r}" fill="#F4ECD0"/>` : k < .005 ? "" :
    `<path d="M${c} ${c - r} A${r} ${r} 0 0 ${a} ${c} ${c + r} A${rx} ${r} 0 0 ${b} ${c} ${c - r} Z" fill="#F4ECD0"/>`;
  return `<svg class="${cls}" viewBox="0 0 44 44" aria-hidden="true"><circle cx="${c}" cy="${c}" r="${r}" fill="#24344C" stroke="#3B5374"/>${lit}</svg>`;
}
const EV = {
  rocket: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 2c3.2 2.2 4.5 5.8 4 10.5l-1.8 3.5H9.8L8 12.5C7.5 7.8 8.8 4.2 12 2z"/><circle cx="12" cy="9" r="1.6"/><path d="M8.2 12.5 5 15.5v3l3.6-2.4M15.8 12.5l3.2 3v3l-3.6-2.4M10.5 19.5 12 22l1.5-2.5"/></svg>`,
  meteor: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m16.5 9.5 1.2 2.6 2.8.3-2.1 1.9.6 2.8-2.5-1.4-2.5 1.4.6-2.8-2.1-1.9 2.8-.3z" fill="currentColor"/><path d="M3 3l8 6M5 9.5l5 3.5M9 2.5l3.5 5"/></svg>`
};
/* the sky calendar's marks: a sparkle for the best nights (clear and little moonlight), an outline sparkle for
   dark-moon nights the forecast doesn't reach yet, a cloud for dark nights the forecast says are cloudy */
const SKY_MARK = {
  best: `<svg class="mk best" viewBox="0 0 24 24" aria-hidden="true"><path d="M10 2.5l1.9 6.6 6.6 1.9-6.6 1.9L10 19.5l-1.9-6.6L1.5 11l6.6-1.9z" fill="currentColor"/><path d="M19 14l.9 2.6 2.6.9-2.6.9L19 21l-.9-2.6-2.6-.9 2.6-.9z" fill="currentColor"/></svg>`,
  maybe: `<svg class="mk maybe" viewBox="0 0 24 24" aria-hidden="true"><path d="M10 2.5l1.9 6.6 6.6 1.9-6.6 1.9L10 19.5l-1.9-6.6L1.5 11l6.6-1.9z" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/></svg>`,
  cloudy: `<svg class="mk cloudy" viewBox="0 0 24 24" aria-hidden="true"><path d="M7 18.5h10.5a4 4 0 0 0 .4-8 6 6 0 0 0-11.6 1.4A3.4 3.4 0 0 0 7 18.5z" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/></svg>`
};
const SKY_LABEL = { best: "Best night for stars: clear, little moonlight", maybe: "Little moonlight; clouds not forecast yet", cloudy: "Little moonlight, but cloudy" };
const GEAR_ICON = { rain: "i-umbrella", snow: "i-snow", coat: "i-jacket", jacket: "i-jacket", tshirt: "i-jacket" };

/* ---- navigation ---- */
function show(id) { for (const s of document.querySelectorAll(".screen")) s.hidden = s.id !== id; }
document.addEventListener("click", e => { const g = e.target.closest("[data-go]"); if (g) show(g.dataset.go); });

/* ---- home ---- */
let MISSIONS = Array.from({ length: 12 }, (_, i) => `Mission ${i + 1}`);   // names come from the kit, via /api/status
let ACTIVATION = {}, NOTE = {};          // mission number -> "live" | "waiting" | "locked", from /api/status
function drawTiles(unlocked) {
  const st = n => ACTIVATION[n] || (n <= unlocked ? "live" : "locked");
  $("tiles").innerHTML = MISSIONS.map((name, i) => {
    const n = i + 1, s = st(n);
    if (s === "live") return `<button class="tile" type="button" data-go="sky"><svg><use href="#i-moon"/></svg>${esc(name)}${starsFor(n)}</button>`;
    if (s === "waiting") return `<div class="tile waiting"><svg><use href="#i-moon"/></svg>${esc(name)}<small>${esc(NOTE[n] || "Asleep until your hardware is on")}</small><button class="plug" type="button" data-plug="${n}"${NOTE[n] ? " data-anyway" : ""}>${NOTE[n] ? "IT IS PLUGGED IN" : "PLUGGED IN"}</button></div>`;
    return `<div class="tile locked"><svg><use href="#i-lock"/></svg>${String(n).padStart(2, "0")}</div>`;
  }).join("");
  $("powers").textContent = `POWERS ${MISSIONS.filter((_, i) => st(i + 1) === "live").length}/12`;
}
$("tiles").addEventListener("click", async e => {
  const b = e.target.closest("[data-plug]"); if (!b) return;
  const n = Number(b.dataset.plug);
  const r = await post("/api/ready", { mission: n, anyway: "anyway" in b.dataset });
  NOTE[n] = r.data.can_override ? r.data.say : "";      // can't see it: say so, and offer "it is plugged in" (never a lockout)
  await loadActivation();
});
async function loadActivation() {
  try { const s = await api("/api/status"); ACTIVATION = s.activation || {}; } catch (e) {}
  drawTiles(1);
}
/* ---- mission code pad ---- */
let CODE = "";
function openCode() { CODE = ""; $("codeShow").innerHTML = "&nbsp;"; $("codeSay").textContent = "Type the code from your mission book."; show("code"); }
$("pad").addEventListener("click", async e => {
  const k = e.target.closest("[data-k]")?.dataset.k; if (!k) return;
  if (k === "del") CODE = CODE.slice(0, -1);
  else if (k === "go") {
    if (!CODE) return;
    const r = await post("/api/unlock", { code: CODE });
    $("codeSay").textContent = r.data.say || r.data.error || "Try again.";
    if (r.ok) { CODE = ""; await loadActivation(); } else CODE = "";
  } else if (CODE.length < 6) CODE += k;
  $("codeShow").textContent = CODE || "\u00a0";
});
$("feature").addEventListener("click", () => show("sky"));
function tick() {
  $("clock").textContent = "COMMAND CENTER · " + now().toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", timeZone: tz.zone });
}

/* ---- gear up ---- */
async function loadGear() {
  try {
    const g = await api("/api/gear");
    const has = !!(g.items && g.items.length);
    $("gearChip").hidden = !has;
    if (!has) { $("wakeGear").innerHTML = ""; return; }
    const icon = GEAR_ICON[g.icon] || "i-jacket";
    $("gearChip").innerHTML = `<svg><use href="#${icon}"/></svg>${esc(g.chip)}`;
    $("gearChip").title = g.headline + ". " + g.detail;
    $("wakeGear").innerHTML = `<svg><use href="#${icon}"/></svg><div><b>${esc(g.headline)}</b><span>${esc(g.detail)}</span></div>`;
  } catch (e) { $("gearChip").hidden = true; $("wakeGear").innerHTML = ""; /* no forecast: no advice, not old advice */ }
}

/* ---- times as the screens show them ---- */
const toMin = t => +t.slice(0, 2) * 60 + +t.slice(3, 5);
const hhmm = m => { m = ((m % 1440) + 1440) % 1440; return String(Math.floor(m / 60)).padStart(2, "0") + ":" + String(m % 60).padStart(2, "0"); };
const clock12 = t => { const h = +t.slice(0, 2); return `${h % 12 || 12}:${t.slice(3, 5)} ${h < 12 ? "AM" : "PM"}`; };
document.addEventListener("click", e => { const o = e.target.closest("[data-open]"); if (o) OPEN[o.dataset.open](); });

/* ---- alarm settings: the kid's own; no PIN. Up to five alarms (school days, weekends, late-start Fridays...),
   each on or off. Every change saves itself a moment later: there's no Save button to forget. ---- */
const DAY_NAMES = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
const SOUND_NAMES = { chimes: "Chimes", birds: "Birdsong", beeper: "Beeper", morse: "Morse code" };
let ALARMS = [], PICKED = 0, MAX_ALARMS = 5, GLOWS = [0, 5, 10, 15, 20, 30], SOUND_CHOICES = Object.keys(SOUND_NAMES), SLOTS = {}, SAVING = null;
const cap = d => d[0].toUpperCase() + d.slice(1, 3);
function daysText(days) {
  const on = DAY_NAMES.filter(d => days.includes(d));
  if (!on.length) return "NO DAYS YET";
  if (on.length === 7) return "EVERY DAY";
  if (on.join() === "mon,tue,wed,thu,fri") return "WEEKDAYS";
  if (on.join() === "sat,sun") return "WEEKENDS";
  const i = on.map(d => DAY_NAMES.indexOf(d));
  if (on.length >= 3 && i.at(-1) - i[0] === on.length - 1) return `${cap(on[0])}–${cap(on.at(-1))}`.toUpperCase();
  return on.map(cap).join(" ").toUpperCase();
}
const picked = () => ALARMS[PICKED];

/* A wheel: drag it up or down (it keeps going a little when flicked, then settles on a number), tap the
   number above or below, or use the arrow keys. Wraps around, like a real one. */
function wheel(el, onSet) {
  const H = 96, w = { values: [0], pos: 0, anim: 0, ctx: null, pending: null };
  el.innerHTML = "<span></span>".repeat(5);
  const items = [...el.children];
  const mod = i => ((i % w.values.length) + w.values.length) % w.values.length;
  w.fmt = v => String(v);
  w.draw = () => {
    const base = Math.round(w.pos);
    items.forEach((s, k) => {
      const i = base + k - 2, d = i - w.pos, a = Math.min(1, Math.abs(d));
      s.textContent = w.fmt(w.values[mod(i)]);
      s.style.transform = `translateY(${d * H}px) scale(${1 - .3 * a})`;
      s.style.opacity = 1 - .55 * a;
    });
    const v = w.values[mod(Math.round(w.pos))];
    el.setAttribute("aria-valuetext", w.fmt(v)); el.setAttribute("aria-valuenow", v);
  };
  /* A spin belongs to the alarm it started on (ctx). Showing another alarm mid-spin finishes the spin for
     the first one at once, so it lands on the right alarm and nothing carries over to the next. */
  const commit = () => { const p = w.pending; if (!p) return; w.pending = null; cancelAnimationFrame(w.anim); onSet(w.values[mod(p.target)], p.ctx); };
  w.set = (values, v, ctx) => {
    if (ctx === w.ctx && (drag || w.pending)) { w.values = values; return; }   // a redraw (a save coming back) never takes the wheel from a finger
    commit(); drag = null; w.ctx = ctx; w.values = values; w.pos = Math.max(0, values.indexOf(v)); w.draw();
  };
  const settle = (target, ctx = w.ctx) => {
    cancelAnimationFrame(w.anim);
    w.pending = { target, ctx };
    const from = w.pos, t0 = performance.now(), len = Math.min(450, 120 + 90 * Math.abs(target - from));
    const step = t => {
      const k = Math.min(1, (t - t0) / len); w.pos = from + (target - from) * (1 - (1 - k) ** 3); w.draw();
      if (k < 1) w.anim = requestAnimationFrame(step);
      else { w.pos = mod(target); w.draw(); commit(); }
    };
    w.anim = requestAnimationFrame(step);
  };
  let drag = null;
  el.addEventListener("pointerdown", e => {
    cancelAnimationFrame(w.anim); w.pending = null; el.setPointerCapture(e.pointerId);
    drag = { y: e.clientY, pos: w.pos, moved: 0, ctx: w.ctx, track: [[e.timeStamp, e.clientY]] };
  });
  el.addEventListener("pointermove", e => {
    if (!drag) return;
    drag.moved = Math.max(drag.moved, Math.abs(e.clientY - drag.y));
    w.pos = drag.pos - (e.clientY - drag.y) / H; w.draw();
    drag.track = [...drag.track.slice(-4), [e.timeStamp, e.clientY]];
  });
  const end = e => {
    if (!drag) return;
    const d = drag; drag = null;
    if (d.moved < 8) {                                       // a tap: above the middle goes back one, below forward one
      const r = el.getBoundingClientRect(), y = e.clientY - r.top - r.height / 2;
      return settle(Math.round(w.pos) + (Math.abs(y) < H / 2 ? 0 : Math.sign(y)), d.ctx);
    }
    const [[t0, y0], [t1, y1]] = [d.track[0], d.track.at(-1)];
    const speed = t1 > t0 ? -(y1 - y0) / (t1 - t0) / H : 0;   // numbers per ms; a flick carries on a bit
    settle(Math.round(w.pos + Math.max(-6, Math.min(6, speed * 220))), d.ctx);
  };
  el.addEventListener("pointerup", end); el.addEventListener("pointercancel", end);
  el.addEventListener("keydown", e => {
    const k = { ArrowUp: 1, ArrowDown: -1, PageUp: 3, PageDown: -3 }[e.key];
    if (k) { e.preventDefault(); settle(Math.round(w.pos) + k); }
  });
  /* A plugged-in or Bluetooth mouse: click and drag works like a finger (pointer events cover both), and the
     scroll wheel turns it one number per notch. A trackpad's smooth scroll adds up to a notch at a time. */
  let scrolled = 0;
  el.addEventListener("wheel", e => {
    e.preventDefault();
    scrolled += e.deltaMode === 1 ? e.deltaY * 40 : e.deltaY;          // lines (some mice) or pixels
    const notches = Math.trunc(scrolled / 40);
    if (!notches) return;
    scrolled -= notches * 40;
    settle((w.pending ? w.pending.target : Math.round(w.pos)) + Math.max(-3, Math.min(3, notches)));
  }, { passive: false });
  w.finish = commit;
  return w;
}
const MINUTES = [...Array(12).keys()].map(i => i * 5), HOURS = [12, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11];
const hourWheel = wheel($("alHour"), (h, a) => { if (!a) return; const m = toMin(a.time); setTime(a, (h % 12 + (m >= 720 ? 12 : 0)) * 60 + m % 60); });
const minWheel = wheel($("alMin"), (mm, a) => { if (!a) return; const m = toMin(a.time); setTime(a, m - m % 60 + mm); });
minWheel.fmt = v => String(v).padStart(2, "0");
function setTime(a, m) { if (hhmm(m) === a.time || !ALARMS.includes(a)) return; a.time = hhmm(m); changed(); }
const ODD = new WeakMap();                  // an alarm's minutes or glow from before, off the usual steps: kept on offer

async function openAlarm() {
  await SAVE_CHAIN;                                         // a save still on its way: read what it saved
  let f; try { f = await api("/api/settings"); } catch (e) { return; }
  ALARMS = (f.alarms || [f.alarm]).map(a => ({ ...a, days: [...a.days] }));
  for (const a of ALARMS) ODD.set(a, { min: toMin(a.time) % 60 });
  delete $("alRemove").dataset.sure;
  MAX_ALARMS = f.max_alarms || 5; GLOWS = f.glow_choices; SOUND_CHOICES = f.sound_choices || SOUND_CHOICES;
  PICKED = 0; SLOTS = {}; $("alMsg").textContent = "";
  try { const a = await api("/api/alarm"); for (const x of a.slots || []) SLOTS[x.id] = x.next; } catch (e) {}
  drawAlarm(); show("alarmset");
}
function drawAlarm() {
  const was = document.activeElement, key = was && $("alarmset").contains(was)   // keep the keyboard where it was
    ? ["day", "glow", "sound", "slot", "slotOn", "preset", "ampm"].map(k => was.dataset[k] !== undefined ? `[data-${k.replace(/[A-Z]/g, c => "-" + c.toLowerCase())}="${was.dataset[k]}"]` : "").find(Boolean) || (was.id ? "#" + was.id : null) : null;
  drawAlarmNow();
  if (key && document.activeElement !== was) { const again = $("alarmset").querySelector(key); if (again) again.focus(); }
}
function drawAlarmNow() {
  $("alEdit").hidden = !ALARMS.length; $("alNone").hidden = !!ALARMS.length;
  $("alSlots").innerHTML = ALARMS.map((a, i) => `<div class="slot${i === PICKED ? " on-screen" : ""}${a.enabled ? "" : " off"}">
      <button type="button" class="slot-pick" data-slot="${i}" aria-pressed="${i === PICKED}" aria-label="Alarm ${clock12(a.time)}, ${daysText(a.days).toLowerCase()}"><b>${clock12(a.time).replace(/ (AM|PM)$/, "<small>$1</small>")}</b><span>${daysText(a.days)}</span></button>
      <button type="button" class="switch" data-slot-on="${i}" role="switch" aria-checked="${a.enabled}" aria-label="Alarm ${clock12(a.time)}"><i></i></button></div>`).join("")
    + (ALARMS.length < MAX_ALARMS ? `<button type="button" class="slot-new" id="alNew">+ New alarm</button>` : "");
  const a = picked(); if (!a) return;
  const m = toMin(a.time), mm = m % 60, odd = ODD.get(a) || {};
  const plus = (list, ...more) => [...new Set([...list, ...more.filter(x => typeof x === "number")])].sort((x, y) => x - y);
  hourWheel.set(HOURS, Math.floor(m / 60) % 12 || 12, a);
  minWheel.set(plus(MINUTES, mm, odd.min), mm, a);          // 6:43 from before stays on offer, even after moving off it
  for (const b of document.querySelectorAll("[data-ampm]")) b.setAttribute("aria-pressed", (b.dataset.ampm === "PM") === (m >= 720));
  $("alOn").setAttribute("aria-checked", a.enabled);
  $("alState").textContent = !a.enabled ? "Off" : !a.days.length ? "On, but no days picked" : SLOTS[a.id] ? `Rings ${fmtDay(SLOTS[a.id])} ${fmtTime(SLOTS[a.id])}` : "On";
  $("alRemove").hidden = ALARMS.length < 2;
  $("alRemove").textContent = $("alRemove").dataset.sure ? "Tap again to remove" : "Remove";
  $("alDays").innerHTML = DAY_NAMES.map(d => `<button type="button" class="opt" data-day="${d}" aria-pressed="${a.days.includes(d)}">${cap(d)}</button>`).join("");
  $("alGlow").innerHTML = plus(GLOWS, a.glow_minutes).map(g => `<button type="button" class="opt" data-glow="${g}" aria-pressed="${a.glow_minutes === g}">${g ? g + " min" : "Off"}</button>`).join("");
  $("alSound").innerHTML = SOUND_CHOICES.map(x => `<button type="button" class="opt" data-sound="${x}" aria-pressed="${a.sound === x}">${SOUND_NAMES[x] || x}</button>`).join("");
}
/* Saves a moment after the last change, so sliding across the days is one save, not seven. Saves go one at a
   time, in order, each sending everything as it is then: a later change can never be overwritten by an earlier
   save arriving last, and a new alarm learns its id before the next save sends it. */
let SAVE_CHAIN = Promise.resolve();
function changed() { delete $("alRemove").dataset.sure; $("alMsg").textContent = ""; drawAlarm(); clearTimeout(SAVING); SAVING = setTimeout(saveAlarms, 500); }
function saveAlarms() {
  clearTimeout(SAVING); SAVING = null;
  return (SAVE_CHAIN = SAVE_CHAIN.then(async () => {
    const sent = [...ALARMS];                              // these very alarms, so ids go back to the right ones
    const r = await post("/api/alarm/settings", { alarms: sent.map(a => ({ ...a })) });
    if (!r.ok) {
      $("alMsg").textContent = r.data.error || "Couldn't save. Try again.";
      if ($("alarmset").hidden) show("alarmset");          // left already: come back so the kid sees it didn't save
      return;
    }
    (r.data.alarms || []).forEach((a, i) => { if (sent[i] && sent[i].id == null) sent[i].id = a.id; });
    SLOTS = {}; for (const x of r.data.slots || []) SLOTS[x.id] = x.next;
    if (!SAVING) $("alMsg").textContent = "Saved";        // not while another change is waiting to go
    alarmButton(r.data); onAlarmSaved(); alarmAgain(0);      // a new time: look again now, and wake for it
    if (!$("alarmset").hidden) drawAlarm();
  }));
}
$("alBack").addEventListener("click", () => { hourWheel.finish(); minWheel.finish(); if (SAVING) saveAlarms(); show("home"); });

/* Days: tap one, or put a finger down and slide across to turn several on (or off) in one go. */
let PAINT = null;
$("alDays").addEventListener("pointerdown", e => {
  const b = e.target.closest("[data-day]"); if (!b || !picked()) return;
  e.preventDefault(); $("alDays").setPointerCapture(e.pointerId);
  PAINT = !picked().days.includes(b.dataset.day); paintDay(b.dataset.day);
});
$("alDays").addEventListener("pointermove", e => {
  if (PAINT === null) return;
  const b = document.elementFromPoint(e.clientX, e.clientY); if (b && b.dataset && b.dataset.day) paintDay(b.dataset.day);
});
for (const t of ["pointerup", "pointercancel"]) $("alDays").addEventListener(t, () => { PAINT = null; });
function paintDay(d) {
  const a = picked(), has = a.days.includes(d); if (has === PAINT) return;
  a.days = PAINT ? DAY_NAMES.filter(x => x === d || a.days.includes(x)) : a.days.filter(x => x !== d);
  changed();
}
$("alarmset").addEventListener("click", e => {
  const b = e.target.closest("button"); if (!b) return;
  if (b.id === "alNew") { hourWheel.finish(); minWheel.finish(); ALARMS.push({ enabled: true, time: "07:00", days: [], glow_minutes: 10, sound: "chimes" }); PICKED = ALARMS.length - 1; return changed(); }
  if (b.dataset.slot) { hourWheel.finish(); minWheel.finish(); PICKED = +b.dataset.slot; delete $("alRemove").dataset.sure; return drawAlarm(); }
  if (b.dataset.slotOn) { const a = ALARMS[+b.dataset.slotOn]; a.enabled = !a.enabled; return changed(); }
  const a = picked(); if (!a) return;
  if (b.dataset.day) { if (e.detail === 0) { PAINT = !a.days.includes(b.dataset.day); paintDay(b.dataset.day); PAINT = null; } return; }   // keyboard; touch is above
  if (b.id === "alOn") a.enabled = !a.enabled;
  else if (b.dataset.ampm) { const m = toMin(a.time); if ((b.dataset.ampm === "PM") === (m >= 720)) return; a.time = hhmm(m + 720); }
  else if (b.dataset.preset) a.days = { weekdays: DAY_NAMES.slice(0, 5), weekends: DAY_NAMES.slice(5), all: [...DAY_NAMES] }[b.dataset.preset];
  else if (b.dataset.glow) a.glow_minutes = +b.dataset.glow;
  else if (b.dataset.sound) { a.sound = b.dataset.sound; playSound(b.dataset.sound, .25, true); }   // a taste of it
  else if (b.id === "alRemove") {
    if (!b.dataset.sure) { b.dataset.sure = "1"; return drawAlarm(); }
    hourWheel.finish(); minWheel.finish();
    ALARMS.splice(PICKED, 1); PICKED = Math.max(0, PICKED - 1);
  }
  else return;
  changed();
});
function alarmButton(a) { $("alarmBtn").textContent = a && a.next ? `ALARM ${clock12(a.alarm)}` : "ALARM OFF"; }

/* ---- grown-up setup: ZIP code, time zone, outside times, runs cold or warm, a PIN ---- */
let FORM = null, KEYFOR = "zip";
const SETUP = { zip: "", pin: "", current_pin: "", timezone: null, outside_times: [], runs: "normal" };
const MAXLEN = { zip: 5, pin: 4, current_pin: 4 };
async function openSetup(full) {
  try { FORM = full || await api("/api/settings"); } catch (e) { return; }
  if (FORM.locked) { openGrownup("Enter the grown-up PIN to change setup."); return; }   // details only with the PIN
  Object.assign(SETUP, { zip: FORM.zip || "", pin: "", current_pin: "", timezone: FORM.timezone, outside_times: [...FORM.outside_times], runs: FORM.runs });
  KEYFOR = FORM.has_pin ? "current_pin" : "zip";
  $("setupCancel").hidden = !FORM.configured;
  $("setupMsg").textContent = ""; drawSetup(); show("setup");
}
function drawSetup() {
  const field = (k, label, secret) => `<button type="button" class="field${KEYFOR === k ? " on" : ""}" data-field="${k}"><span>${label}</span><b>${secret ? "•".repeat(SETUP[k].length) : esc(SETUP[k])}<i class="caret"></i></b></button>`;
  $("setupFields").innerHTML = (FORM.has_pin ? field("current_pin", "GROWN-UP PIN", true) : "") + field("zip", "ZIP CODE")
    + field("pin", FORM.has_pin ? "NEW PIN (IF CHANGING)" : "CHOOSE A 4-DIGIT PIN", true);
  $("zones").innerHTML = FORM.zones.map(z => `<button type="button" class="opt" data-zone="${esc(z.id)}" aria-pressed="${SETUP.timezone === z.id}">${esc(z.name)}</button>`).join("");
  $("outTimes").innerHTML = SETUP.outside_times.map((t, i) => `<div class="stepper"><button type="button" data-out="${i}" data-d="-15" aria-label="15 minutes earlier">−</button><b>${clock12(t)}</b><button type="button" data-out="${i}" data-d="15" aria-label="15 minutes later">+</button></div>`).join("");
  $("runs").innerHTML = ["cold", "normal", "warm"].map(r => `<button type="button" class="opt" data-runs="${r}" aria-pressed="${SETUP.runs === r}">${r === "normal" ? "Normal" : "Runs " + r}</button>`).join("");
}
$("setup").addEventListener("click", e => {
  const b = e.target.closest("button"); if (!b || !FORM) return;
  const order = [...(FORM.has_pin ? ["current_pin"] : []), "zip", "pin"];
  if (b.dataset.field) KEYFOR = b.dataset.field;
  else if (b.dataset.key === "back") SETUP[KEYFOR] = SETUP[KEYFOR].slice(0, -1);
  else if (b.dataset.key === "next") KEYFOR = order[(order.indexOf(KEYFOR) + 1) % order.length];
  else if (b.dataset.key) { if (SETUP[KEYFOR].length < MAXLEN[KEYFOR]) SETUP[KEYFOR] += b.dataset.key; }
  else if (b.dataset.zone) SETUP.timezone = b.dataset.zone;
  else if (b.dataset.out) SETUP.outside_times[+b.dataset.out] = hhmm(toMin(SETUP.outside_times[+b.dataset.out]) + +b.dataset.d);
  else if (b.dataset.runs) SETUP.runs = b.dataset.runs;
  else return;
  $("setupMsg").textContent = ""; drawSetup();
});
$("setupCancel").addEventListener("click", () => show("home"));
$("setupSave").addEventListener("click", async () => {
  const body = { zip: SETUP.zip, timezone: SETUP.timezone, outside_times: SETUP.outside_times, runs: SETUP.runs };
  if (SETUP.pin) body.pin = SETUP.pin;
  if (FORM.has_pin) body.current_pin = SETUP.current_pin;
  const r = await post("/api/setup", body);
  if (!r.ok) { $("setupMsg").textContent = r.data.error || "Couldn't save. Try again."; return; }
  FORM = r.data; tz.zone = FORM.timezone;
  show("home"); refreshAll();
});
const OPEN = { code: openCode, alarmset: openAlarm, setup: openSetup, levels: openLevels, logbook: openLogbook, grownup: openGrownup };

/* ---- sky command ---- */
let SKY = null;
async function loadSky() {
  try { SKY = await api("/api/sky"); } catch (e) { $("featureSub").textContent = e === 409 ? "A grown-up needs to finish setup" : "Sky data is loading"; return; }
  const m = SKY.moon, p = (SKY.planets || [])[0], iss = (SKY.iss || [])[0];
  $("featureBig").textContent = `Moon ${Math.round(m.illumination * 100)}%`;
  $("featureSub").textContent = [m.name, p && `${p.name} up tonight`].filter(Boolean).join(" · ");

  const a = SKY.apod;
  const img = a && a.media_type === "image" ? safeUrl(a.url) : "";
  $("apod").innerHTML = (img ? `<img src="${esc(img)}" alt="${esc(a.alt)}">` : "")
    + `<span class="cap"><span class="list-title">NASA PICTURE OF THE DAY</span><b>${esc(a ? a.title : "Today's picture hasn't arrived yet")}</b></span>`;

  const t = SKY.tonight, sa = SKY.sun_activity;
  const stats = [
    [t.sky || "--", t.at === "now" ? "SKY NOW" : "SKY AT 8 PM"],
    [sa.kp == null ? "--" : sa.kp < 4 ? "Quiet" : sa.kp < 5 ? "Active" : "Storm", `SUN · AURORA ${(sa.aurora || "--").toUpperCase()}`],
    [t.temp_f == null ? "--" : `${t.temp_f}°F`, `${t.at === "now" ? "NOW" : "8 PM"}: ${(t.gear || []).slice(0, 2).join(", ").toUpperCase() || "--"}`],
  ];
  $("skyStats").innerHTML = stats.map(([v, l]) => `<div class="stat"><b>${esc(v)}</b><span>${esc(l)}</span></div>`).join("");

  const items = [];
  if (p) items.push(`${p.name}: ${p.direction === "S" ? "south" : p.direction}, until ${fmtTime(p.to)}`);
  const launches = SKY.launches || [];
  const us = launches.find(l => l.country === "US") || launches[0];
  if (us) items.push(`Rocket launch: ${fmtDay(us.local)} ${fmtTime(us.local)}` + (us.where ? `, ${String(us.where).split(",")[0]}` : ""));
  if (iss) items.push(`Space station: ${fmtDay(iss.start)} ${fmtTime(iss.start)}, from the ${iss.from}`);
  const met = (SKY.meteors || [])[0];
  if (met) items.push(`${met.name} meteors peak ${fmtDate(met.peak)}`);
  $("skyList").innerHTML = items.slice(0, 3).map(x => `<li>${esc(x)}</li>`).join("");

  $("moonItems").innerHTML = m.row.map(r => `<span class="moon-day${r.today ? " today" : ""}">${moonSvg(r.illumination, r.waxing)}<b>${esc(r.name)}</b>${r.today ? "Today · " + Math.round(r.illumination * 100) + "%" : esc(fmtDate(r.date))}</span>`).join("");
}

function pop(title, html) { $("popTitle").textContent = title; $("popBody").innerHTML = html; $("pop").hidden = false; }
$("pop").addEventListener("click", () => { $("pop").hidden = true; });
$("apod").addEventListener("click", () => {
  const a = SKY && SKY.apod; if (!a) return;
  sawIt("apod");
  const big = a.media_type === "image" ? safeUrl(a.hdurl) || safeUrl(a.url) : "";
  const words = String(a.explanation || "").split(". ").slice(0, 2).join(". ").replace(/\.?$/, ".");
  pop("NASA PICTURE OF THE DAY", `<div class="pop-img">${big ? `<img src="${esc(big)}" alt="${esc(a.alt)}">` : ""}<span class="cap"><b>${esc(a.title)}</b><span>${esc(words)} ${a.credit ? "Credit: " + esc(a.credit) : "From NASA's Astronomy Picture of the Day."}</span></span></div>`);
});
$("moonRow").addEventListener("click", async () => {
  let c; try { c = await api("/api/calendar"); } catch (e) { return; }
  sawIt("calendar");
  const dows = ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"].map(d => `<span class="dow">${d}</span>`).join("");
  const cells = c.days.map((d, i) => {
    const [y, mo, da] = d.date.split("-").map(Number);
    const label = i === 0 || da === 1 ? `<small>${new Date(y, mo - 1, da).toLocaleDateString("en-US", { month: "short" }).toUpperCase()}</small>${da}` : da;
    const mark = SKY_MARK[d.mark] ? d.mark : "", cls = ["d", mark, d.past && "past", d.today && "today"].filter(Boolean).join(" ");
    return `<span class="${cls}">${moonSvg(d.illumination, d.waxing, "m")}<span>${label}</span><span class="evs">${mark ? `<span class="mkw" role="img" aria-label="${SKY_LABEL[mark]}">${SKY_MARK[mark]}</span>` : ""}${d.events.map(e => EV[e] || "").join("")}</span></span>`;
  }).join("");
  pop(`SKY CALENDAR · ${fmtDate(c.start).toUpperCase()} – ${fmtDate(c.end).toUpperCase()}`,
    `<div class="cal-wrap"><div class="cal">${dows}${cells}</div><div class="cal-key"><span>${SKY_MARK.best} Clear and dark: best for stars</span><span>${SKY_MARK.maybe} Dark, clouds not forecast yet</span><span>${SKY_MARK.cloudy} Dark but cloudy</span><span>${EV.meteor} Meteors</span><span>${EV.rocket} Rocket</span></div></div>`);
});

/* ---- bedside alarm: any time you set; glow and rising sound for the last 10 minutes ---- */
const GLOW = [[0, [5, 5, 10]], [.35, [42, 22, 64]], [.6, [196, 84, 58]], [.8, [246, 166, 90]], [1, [159, 211, 255]]];
const mix = t => { for (let i = 1; i < GLOW.length; i++) { const [t1, c1] = GLOW[i], [t0, c0] = GLOW[i - 1]; if (t <= t1) { const k = (t - t0) / (t1 - t0); return c0.map((v, j) => Math.round(v + (c1[j] - v) * k)); } } return GLOW.at(-1)[1]; };
/* The wake-up sounds, made here (no sound files): each is a list of notes [start s, length s, Hz, to Hz, wave].
   Morse code spells WAKE UP, the radio way: a dot is 80 ms, a dash three dots. */
const morse = (text, hz = 640, dot = .08) => {
  const code = { W: ".--", A: ".-", K: "-.-", E: ".", U: "..-", P: ".--." }, out = []; let t = 0;
  for (const word of text.split(" ")) {
    for (const ch of word) { for (const s of code[ch]) { const len = s === "." ? dot : 3 * dot; out.push([t, len, hz, hz, "sine"]); t += len + dot; } t += 2 * dot; }
    t += 4 * dot;
  }
  return out;
};
const SOUNDS = {
  chimes: [523, 659, 784, 1047, 784].map((hz, i) => [i * .38, 1.6, hz, hz, "sine"]),
  birds: [0, .16, .7, .86, 1.02, 1.7, 1.84].map((t, i) => [t, .1, 2400 + 300 * (i % 3), 3900 - 200 * (i % 2), "sine"]),
  beeper: [0, .25, .5, .75, 1.4, 1.65, 1.9, 2.15].map(t => [t, .14, 880, 880, "triangle"]),
  morse: morse("WAKE UP"),
};
function tone(vol, freq = 523, len = 1.1) {        // one soft note: reminders and cheers
  try {
    audio = audio || new AudioContext();
    if (audio.state === "suspended") audio.resume();
    const t0 = audio.currentTime, o = audio.createOscillator(), g = audio.createGain();
    o.frequency.value = freq; g.gain.setValueAtTime(0.0001, t0); g.gain.exponentialRampToValueAtTime(Math.max(.002, vol), t0 + .05);
    g.gain.exponentialRampToValueAtTime(0.0001, t0 + len); o.connect(g).connect(audio.destination); o.start(t0); o.stop(t0 + len + .1);
  } catch (e) {}
}
function hush() {                          // silenced: stop the notes already on their way, at once
  for (const o of PLAYING) { try { o.stop(); } catch (e) {} }
  PLAYING = []; soundEnds = 0;
}
const soundLength = name => Math.max(...(SOUNDS[name] || SOUNDS.chimes).map(([t, len]) => t + len));
let audio = null, soundEnds = 0, lastSound = 0, ringSince = 0, ringing = "", PLAYING = [];
function playSound(name, vol, preview = false) {   // a preview isn't the alarm: the alarm's hush leaves it be
  try {
    audio = audio || new AudioContext();
    if (audio.state === "suspended") audio.resume();
    const t0 = audio.currentTime + .02;
    for (const [at, len, hz, toHz, wave] of SOUNDS[name] || SOUNDS.chimes) {
      const o = audio.createOscillator(), g = audio.createGain(), s = t0 + at;
      o.type = wave; o.frequency.setValueAtTime(hz, s); if (toHz !== hz) o.frequency.exponentialRampToValueAtTime(toHz, s + len);
      g.gain.setValueAtTime(0.0001, s); g.gain.exponentialRampToValueAtTime(Math.max(.002, vol), s + .015);
      g.gain.setValueAtTime(Math.max(.002, vol), s + Math.min(len * .4, .06)); g.gain.exponentialRampToValueAtTime(0.0001, s + len);
      o.connect(g).connect(audio.destination); o.start(s); o.stop(s + len + .05);
      if (!preview) { PLAYING.push(o); o.onended = () => { PLAYING = PLAYING.filter(x => x !== o); }; }
    }
  } catch (e) {}
  if (!preview) { soundEnds = Date.now() + soundLength(name) * 1000; lastSound = Date.now(); }
}
/* How the sound comes in: through the glow it starts barely there, once every 40 seconds, and comes louder and
   more often as the light grows; then it rings, and gets louder still over the first minute until silenced. */
const glowSound = p => ({ vol: .01 + .17 * p * p, every: 40000 - 30000 * p });
const ringSound = secs => .2 + .25 * Math.min(1, secs / 60);
let AWAKE = null;                          // "glow" or "ring" while the bedside screen is showing an alarm
function resetBedside() {
  $("ringText").textContent = "Rise and shine!";
  $("ring").hidden = true; $("bedClock").hidden = false; $("bedSub").hidden = false; $("wakeGear").hidden = true; $("wakeNews").hidden = true;
}
function wakeAudio() { try { audio = audio || new AudioContext(); if (audio.state === "suspended") audio.resume(); } catch (e) {} }
/* How often to look: every 5 seconds while an alarm glows or rings (the light and the sound change as it goes).
   At night, once a minute (in case an alarm was changed from another screen), and right when the next glow or
   ring is due, so it starts on the minute. Alarms are set to the minute, so nothing is missed in between. */
let ALARM_TIMER = 0;
function alarmAgain(ms) { clearTimeout(ALARM_TIMER); ALARM_TIMER = setTimeout(alarmLoop, Math.max(0, ms)); }
async function alarmLoop() {
  alarmAgain(5000);                       // the next look is booked first: a slow answer never stalls the alarm
  let a; try { a = await api("/api/alarm"); } catch (e) { return; }
  alarmShow(a);
  if (a.mode !== "night") return;         // glowing or ringing: every 5 seconds, as booked
  const due = a.wakes ? new Date(a.wakes) - now() : Infinity;
  alarmAgain(due > 0 ? Math.min(60000, due + 250) : 60000);
}
function alarmShow(a) {
  alarmButton(a);
  const mode = a.mode;
  if (mode !== "ring") { ringSince = 0; ringing = ""; }   // each ring starts soft
  if (mode === "night") {                 // night: leave whatever screen is up alone, unless an alarm put us on bedside
    hush();
    if (AWAKE === "glow" || AWAKE === "ring") { AWAKE = null; resetBedside(); show("home"); }
    return;
  }
  if (AWAKE !== "glow" && AWAKE !== "ring") resetBedside();      // a new alarm: clear yesterday's report
  AWAKE = mode;
  show("bedside");
  $("bedside").style.backgroundColor = `rgb(${mix(a.progress).join(",")})`;
  $("bedClock").textContent = now().toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", timeZone: tz.zone }).replace(/ [AP]M/, "");
  $("bedSub").textContent = mode === "glow" ? `WAKING UP · ALARM ${a.alarm}` : `ALARM ${a.alarm}`;
  const light = a.progress > .55; $("bedClock").style.color = light ? "#10213A" : "#C0392B"; $("bedSub").style.color = light ? "#10213A" : "#C0392B";
  if (mode === "glow") { $("ring").hidden = true; $("bedClock").hidden = false; $("bedSub").hidden = false; }
  const quietNow = Date.now() > soundEnds;                  // never start the sound over itself
  if (mode === "glow") { const g = glowSound(a.progress); if (quietNow && Date.now() - lastSound > g.every) playSound(a.sound, g.vol); }
  if (mode === "ring") {
    if (ringing !== `${a.id}:${a.date}`) { ringing = `${a.id}:${a.date}`; ringSince = Date.now(); }   // a new alarm starts soft
    $("ring").hidden = false; $("bedClock").hidden = true; $("bedSub").hidden = true;
    if (quietNow) playSound(a.sound, ringSound((Date.now() - ringSince) / 1000));
  }
}
$("silence").addEventListener("click", async e => {
  e.stopPropagation();
  let ok = false;
  hush();
  try { ok = (await fetch("/api/alarm/silence", { method: "POST" })).ok; } catch (err) {}   // what's ringing now, nothing later
  if (!ok) { $("ringText").textContent = "Couldn't silence. Tap again!"; return; }        // keep ringing: it's still on
  AWAKE = "silenced";
  $("ring").hidden = true; $("bedClock").hidden = false; $("bedSub").hidden = false;
  $("bedClock").textContent = now().toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", timeZone: tz.zone }).replace(/ [AP]M/, "");
  $("bedSub").textContent = "GOOD MORNING · TAP FOR COMMAND CENTER";
  $("bedside").style.backgroundColor = "rgb(159,211,255)";
  $("wakeGear").hidden = !$("wakeGear").innerHTML;    // wake-up report starts with how to gear up
  wakeNews();
});
/* the wake-up report: what was earned overnight, after how to gear up. Seen once it's shown. */
async function wakeNews() {
  let p; try { p = await api("/api/progress"); } catch (e) { return; }
  if (AWAKE !== "silenced") return;                          // the kid already left the wake-up screen: nothing was shown
  PROG = p; drawTiles(1); spotlight();
  const n = (p.news || []).slice(0, 3);
  $("wakeNews").innerHTML = n.map(x => `<div>${star(true)}${esc(x.say)}</div>`).join("");
  $("wakeNews").hidden = !n.length;
  if (n.length) post("/api/news/seen", { ids: n.map(x => x.id) });   // only what was shown; the rest waits
}
$("bedside").addEventListener("click", () => {        // after the alarm, a tap anywhere goes back to Command Center
  if (AWAKE === "silenced") { AWAKE = null; resetBedside(); show("home"); loadProgress(); }
});
/* Chromium only plays sound after someone has touched the page. The first touch unlocks it for the alarm.
   The Pi's kiosk must also start Chromium with --autoplay-policy=no-user-gesture-required, so a screen nobody
   has touched since boot still rings. tools/check.py looks for that flag once the kiosk launcher exists. */
addEventListener("pointerdown", wakeAudio, { once: true });

/* ---- levels, stars and the logbook (docs/progression.md) ---- */
let PROG = null, LV_TAB = null, F = null;
const STAR_PATH = "M12 2.6l2.8 6 6.6.8-4.9 4.5 1.3 6.5L12 17.2l-5.8 3.2 1.3-6.5-4.9-4.5 6.6-.8z";
const star = (on, label = "") => `<svg class="star ${on ? "on" : "off"}" viewBox="0 0 24 24" ${label ? `role="img" aria-label="${esc(label)}"` : 'aria-hidden="true"'}><path d="${STAR_PATH}" ${on ? 'fill="currentColor"' : 'fill="none" stroke="currentColor" stroke-width="2"'}/></svg>`;
const EVIDENCE = { device: "COMMAND CENTER CHECKS IT", checked: "CHECKED AGAINST THE REAL SKY", predict: "YOUR PREDICTION, CHECKED", honor: "ON YOUR HONOR" };
const FORM_NAMES = { moonspot: "Log the moon", planet: "Log a planet", station: "Log the space station", predict: "Predict the full moon", plan: "Plan a sighting", meteors: "Log a meteor count", why: "Why?" };
const POINT = [5, 20, 42, 67, 86];                    // the arm in each pointing picture, degrees above the ground
const LOCAL_HOUR = () => +now().toLocaleString("en-US", { hour: "numeric", hourCycle: "h23", timeZone: tz.zone });
const quiet = () => { const h = LOCAL_HOUR(); return h >= 21 || h < 7; };   // nothing pops up at night

async function loadProgress() {
  try { PROG = await api("/api/progress"); } catch (e) { return; }
  drawTiles(1); spotlight(); drawNews(); drawReminder();
  if (!$("levels").hidden) drawLevels();
  if (!$("logbook").hidden) drawLogbook();
}
const mission = () => PROG && PROG.missions[0];
const currentLevel = m => m.levels.find(l => l.open && !l.star) || m.levels.filter(l => l.open).at(-1);
function starsFor(n) {
  const m = PROG && PROG.missions.find(x => x.mission === n);
  return m ? `<span class="stars" role="img" aria-label="${m.stars} of 3 stars">${m.levels.map(l => star(l.star)).join("")}</span>` : "";
}
function spotlight() {
  for (const el of document.querySelectorAll(".spot")) el.classList.remove("spot");
  const m = mission(); if (!m) return;
  const lv = currentLevel(m), t = lv && !lv.star && lv.tasks.find(x => !x.done);
  const id = t && t.panel === "skyList" ? "skyListPanel" : t && t.panel;
  if (id && $(id)) $(id).classList.add("spot");
  const n = m.stars; $("levelsBtn").innerHTML = `LEVELS ${m.levels.map(l => l.star ? "★" : "☆").join("")}`;
  $("levelsBtn").setAttribute("aria-label", `Levels: ${n} of 3 stars`);
}

function drawNews() {
  const n = PROG.news || [];
  $("news").hidden = !n.length || quiet();
  if (!$("news").hidden) $("news").innerHTML = `${star(true)}${esc(n[0].say)}${n.length > 1 ? ` <small>${n.length - 1} MORE · TAP FOR NEXT</small>` : " <small>TAP TO CLOSE</small>"}`;
}
$("news").addEventListener("click", async () => {                 // this one has been seen; the next shows
  const n = (PROG && PROG.news) || []; if (!n.length) return;
  await post("/api/news/seen", { ids: [n[0].id] });
  PROG.news = n.slice(1); drawNews(); loadProgress();
});

let REMINDED = null;
function drawReminder() {
  const r = PROG.reminder;
  $("remind").hidden = !r || !$("bedside").hidden;
  if (!r) return;
  $("remind").textContent = r.say;
  if (REMINDED !== r.at) { REMINDED = r.at; tone(.12, 660, .4); setTimeout(() => tone(.12, 880, .4), 450); }
}
function cheer(earned) {
  if (!earned || !earned.length) return;
  $("cheer").innerHTML = star(true) + earned.map(x => `<div>${esc(x)}</div>`).join("");
  $("cheer").hidden = false;
  if (!quiet()) { tone(.08, 784, .25); setTimeout(() => tone(.08, 1047, .4), 260); }   // silent at night
  clearTimeout(cheer.t); cheer.t = setTimeout(() => { $("cheer").hidden = true; }, 5000);
}
$("cheer").addEventListener("click", () => { $("cheer").hidden = true; });

/* the screen tells Command Center what it saw (the Sky Command tour) */
async function sawIt(what) { const r = await post("/api/saw", { what }); if (r.ok) { cheer(r.data.earned); loadProgress(); } }

/* ---- levels screen ---- */
async function openLevels() {
  if (!PROG) await loadProgress();                    // tapped before the first load finished: wait for it
  const m = mission(); if (!m) return;
  LV_TAB = currentLevel(m).level; drawLevels(); show("levels");
}
function drawLevels() {
  const m = mission(); if (!m) return;
  $("lvTabs").innerHTML = m.levels.map(l => {
    const got = l.tasks.filter(t => t.done).length;
    const sub = !l.open ? "LOCKED" : l.star ? "STAR EARNED" : l.level === 1 ? `${got} OF ${l.tasks.length} DONE` : `${got} OF ${l.need} FOR THE STAR`;
    return `<button type="button" role="tab" class="lv-tab${l.open ? "" : " locked"}" data-tab="${l.level}" aria-selected="${LV_TAB === l.level}">${star(l.star, l.star ? "Star earned" : "No star yet")}<b>${l.level} · ${esc(l.name)}</b><span>${sub}</span></button>`;
  }).join("");
  const l = m.levels[LV_TAB - 1];
  if (!l.open) { $("lvBody").innerHTML = `<div class="locked-note">Earn level ${l.level - 1}'s star to open this one.</div>`; return; }
  const note = l.level === 1 ? "All three on build day. Command Center checks each one." : "Any two earn the star. The third stays open, for when the sky cooperates.";
  $("lvBody").innerHTML = `<p class="lv-note">${note}</p>` + l.tasks.map(t => {
    const meta = [EVIDENCE[t.evidence], t.progress && `${t.progress[0]} OF ${t.progress[1]}`, t.marked && "MARKED DONE BY A GROWN-UP"].filter(Boolean).join(" · ");
    const acts = [];
    if (!t.done && t.form) acts.push(`<button type="button" class="t-act" data-form="${t.form}" data-task="${t.id}">${t.form === "plan" ? "Pick a pass" : t.form === "predict" ? "Predict" : "Log it"}</button>`);
    if (!t.done && !t.form && t.panel) acts.push(`<button type="button" class="t-act" data-goto="${t.panel}">Show me</button>`);
    if (t.form === "plan" && !t.done) acts.push(`<button type="button" class="t-act alt" data-form="station" data-task="${t.id}">Log it</button>`);
    if (t.why && !t.why.answered) acts.push(`<button type="button" class="t-act alt" data-form="why" data-task="${t.id}">Why?</button>`);
    return `<div class="task${t.done ? " done" : ""}" data-id="${t.id}"><span class="tick" role="img" aria-label="${t.done ? "Done" : "Not done yet"}">${t.done ? "✓" : ""}</span>
      <div><p>${esc(t.text)}</p><div class="t-meta">${esc(meta)}${t.chance ? ` · <span class="chance">${esc(t.chance.toUpperCase())}</span>` : ""}</div>${t.alt ? `<div class="t-alt">${esc(t.alt)}</div>` : ""}</div>
      <div class="t-acts">${acts.join("")}</div></div>`;
  }).join("");
}
$("levels").addEventListener("click", e => {
  const tab = e.target.closest("[data-tab]"); if (tab) { LV_TAB = +tab.dataset.tab; drawLevels(); return; }
  const f = e.target.closest("[data-form]"); if (f) openForm(f.dataset.form, f.dataset.task);
  const g = e.target.closest("[data-goto]"); if (g) { if (g.dataset.goto === "alarmBtn") openAlarm(); else show("sky"); }
});

/* ---- logging forms ---- */
const taskById = id => mission().levels.flatMap(l => l.tasks).find(t => t.id === id);
function lookedText(mins) {
  if (!mins) return "Just now";
  const t = new Date(now().getTime() - mins * 60000);
  const day = t.toLocaleDateString("en-US", { timeZone: tz.zone }) === now().toLocaleDateString("en-US", { timeZone: tz.zone }) ? "Today" : "Yesterday";
  return `${day} ${t.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", timeZone: tz.zone })}`;
}
function pointer(i) {     // a kid pointing: arm at POINT[i] degrees above the ground, a dashed sight line to the moon
  const a = POINT[i] * Math.PI / 180, at = r => [(40 + r * Math.cos(a)).toFixed(1), (64 - r * Math.sin(a)).toFixed(1)];
  const [hx, hy] = at(24), [sx, sy] = at(52), [mx, my] = at(57);
  return `<svg viewBox="0 0 150 120" aria-hidden="true"><line x1="6" y1="108" x2="144" y2="108" stroke="#3B5374" stroke-width="3"/>
    <circle cx="40" cy="44" r="9" fill="none" stroke="#D8EEFF" stroke-width="4"/><path d="M40 53v30M40 83l-10 25M40 83l10 25" stroke="#D8EEFF" stroke-width="4" stroke-linecap="round" fill="none"/>
    <line x1="40" y1="64" x2="${hx}" y2="${hy}" stroke="#FFC23C" stroke-width="5" stroke-linecap="round"/>
    <line x1="${hx}" y1="${hy}" x2="${sx}" y2="${sy}" stroke="#FFC23C" stroke-width="2" stroke-dasharray="4 5"/><circle cx="${mx}" cy="${my}" r="5" fill="#F4ECD0"/></svg>`;
}
const pressed = v => `aria-pressed="${!!v}"`;
function openForm(name, taskId) {
  F = { name, task: taskById(taskId), minutes: 0, angle: null, facing: null, planet: null, pass: null, to: null, fades: null, count: 0, choice: null, date: null, done: false };
  if (name === "predict") F.date = F.task.next_full || now().toISOString().slice(0, 10);
  $("formTitle").textContent = FORM_NAMES[name]; $("formMsg").textContent = ""; $("formSend").hidden = false;
  drawForm(); $("form").hidden = false;
}
function drawForm() {
  const t = F.task, when = `<div class="f-row"><span class="list-title">WHEN DID YOU LOOK?</span><div class="stepper big"><button type="button" data-f="-60" aria-label="An hour earlier">−1h</button><button type="button" data-f="-15" aria-label="15 minutes earlier">−</button><b>${lookedText(F.minutes)}</b><button type="button" data-f="15" aria-label="15 minutes later">+</button><button type="button" data-f="60" aria-label="An hour later">+1h</button></div></div>`;
  const DIRS = ["NW", "N", "NE", "W", "", "E", "SW", "S", "SE"];
  const facing = `<div class="f-row"><span class="list-title">WHICH WAY DID YOU FACE?</span><div class="compass">${DIRS.map(d => d ? `<button type="button" class="pick" data-facing="${d}" ${pressed(F.facing === d)}>${d}</button>` : "<i>YOU</i>").join("")}</div></div>`;
  const angles = `<div class="f-row"><span class="list-title">HOW DID YOU POINT AT IT?</span><div class="angles">${(PROG.angles || []).map((a, i) => `<button type="button" class="angle" data-angle="${i}" ${pressed(F.angle === i)}>${pointer(i)}<span>${esc(a)}</span></button>`).join("")}</div></div>`;
  let html = "", ready = false;
  if (F.name === "moonspot") { html = `<div class="f-two">${facing}${when}</div>` + angles; ready = F.angle !== null && !!F.facing; }
  else if (F.name === "planet") {
    html = `<div class="f-row"><span class="list-title">WHICH PLANET?</span><div class="picks">${["Mercury", "Venus", "Mars", "Jupiter", "Saturn"].map(p => `<button type="button" class="pick" data-planet="${p}" ${pressed(F.planet === p)}>${p}</button>`).join("")}</div></div>` + `<div class="f-two">${facing}${when}</div>` + angles;
    ready = F.angle !== null && !!F.planet && !!F.facing;
  } else if (F.name === "station") {
    const recent = t.recent || [];
    const dirs = ["NW", "N", "NE", "W", "", "E", "SW", "S", "SE"];
    html = `<div class="f-row"><span class="list-title">WHICH PASS DID YOU SEE?</span><div class="picks cols">${recent.length ? recent.map(x => `<button type="button" class="pick" data-pass="${esc(x.start)}" ${pressed(F.pass === x.start)}>${esc(x.label)}</button>`).join("") : "<p class='f-q'>No passes in the last day and a half to log. Catch the next one!</p>"}</div></div>
      <div class="f-two"><div class="f-row"><span class="list-title">WHERE DID IT DISAPPEAR?</span><div class="compass">${dirs.map(d => d ? `<button type="button" class="pick" data-to="${d}" ${pressed(F.to === d)}>${d}</button>` : "<i>YOU</i>").join("")}</div></div>
      <div class="f-row"><span class="list-title">HOW DID IT DISAPPEAR?</span><div class="picks stack"><button type="button" class="pick" data-fades="1" ${pressed(F.fades === true)}>It faded out in the middle of the sky</button><button type="button" class="pick" data-fades="0" ${pressed(F.fades === false)}>It stayed bright until the horizon</button></div></div></div>`;
    ready = !!F.pass && !!F.to && F.fades !== null;
  } else if (F.name === "plan") {
    const up = t.upcoming || [];
    html = `<div class="f-row"><span class="list-title">PICK A PASS · COMMAND CENTER CHIMES 2 MINUTES BEFORE</span><div class="picks cols">${up.length ? up.map(x => `<button type="button" class="pick" data-pass="${esc(x.start)}" ${pressed(F.pass === x.start)}>${esc(x.label)}${x.planned ? " · PLANNED" : ""}</button>`).join("") : "<p class='f-q'>No passes you can see in the next 5 days.</p>"}</div></div>`;
    ready = !!F.pass;
  } else if (F.name === "predict") {
    const d = new Date(F.date + "T12:00:00");
    html = `<p class="f-q">${t.next_full ? `The next full moon is ${esc(fmtLong(t.next_full))}. ` : ""}When will the one after that be?</p>
      <div class="stepper big"><button type="button" data-days="-7" aria-label="A week earlier">−7</button><button type="button" data-days="-1" aria-label="A day earlier">−</button><b>${d.toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" })}</b><button type="button" data-days="1" aria-label="A day later">+</button><button type="button" data-days="7" aria-label="A week later">+7</button></div>`;
    ready = true;
  } else if (F.name === "meteors") {
    html = `<p class="f-q">How many shooting stars did you count in 15 minutes?</p><div class="stepper big"><button type="button" data-count="-1" aria-label="One fewer">−</button><b>${F.count}</b><button type="button" data-count="1" aria-label="One more">+</button><button type="button" data-count="5" aria-label="Five more">+5</button></div>
      ${t.alt ? `<p class="f-q">${esc(t.alt)}</p><button type="button" class="pick" data-rocket="1">I watched a rocket launch live</button>` : ""}`;
    ready = true;
  } else if (F.name === "why") {
    html = `<p class="f-q">${esc(t.why.question)}</p><div class="picks stack">${t.why.choices.map((c, i) => `<button type="button" class="pick" data-choice="${i}" ${pressed(F.choice === i)}>${esc(c)}</button>`).join("")}</div>`;
    ready = F.choice !== null;
  }
  $("formBody").innerHTML = html; $("formSend").disabled = !ready || F.done;
}
const fmtLong = ymd => new Date(ymd + "T12:00:00").toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric" });
$("formBody").addEventListener("click", e => {
  const b = e.target.closest("button"); if (!b || F.done) return;
  const d = b.dataset;
  if (d.f) F.minutes = Math.max(0, Math.min(1080, F.minutes - +d.f));        // minutes ago: earlier is more
  else if (d.angle) F.angle = +d.angle;
  else if (d.planet) F.planet = d.planet;
  else if (d.pass) F.pass = d.pass;
  else if (d.to) F.to = d.to;
  else if (d.facing) F.facing = d.facing;
  else if (d.fades) F.fades = d.fades === "1";
  else if (d.count) F.count = Math.max(0, Math.min(500, F.count + +d.count));
  else if (d.choice) F.choice = +d.choice;
  else if (d.days) { const x = new Date(F.date + "T12:00:00"); x.setDate(x.getDate() + +d.days); F.date = x.toISOString().slice(0, 10); }
  else if (d.rocket) return send({ form: "rocket" });
  else return;
  drawForm();
});
async function send(body) {
  const mine = F;
  $("formSend").disabled = true;                              // one tap, one answer: a double tap can't spend two tries
  const r = await post("/api/log", body);
  cheer(r.data.earned); loadProgress();
  if (F !== mine) return;                                     // closed or switched forms while waiting
  $("formMsg").textContent = r.data.say || r.data.error || "";
  if (r.ok && (r.data.ok || r.data.final)) { F.done = true; $("formSend").hidden = true; }   // done, or no more goes tonight
  drawForm();
}
$("formSend").addEventListener("click", () => {
  const b = { form: F.name };
  if (F.name === "moonspot" || F.name === "planet") Object.assign(b, { minutes_ago: F.minutes, angle: F.angle, facing: F.facing, planet: F.planet || undefined });
  if (F.name === "station") Object.assign(b, { pass: F.pass, to: F.to, fades: F.fades });
  if (F.name === "plan") b.pass = F.pass;
  if (F.name === "predict") b.date = F.date;
  if (F.name === "meteors") b.count = F.count;
  if (F.name === "why") Object.assign(b, { task: F.task.id, choice: F.choice });
  send(b);
});
$("formClose").addEventListener("click", () => { $("form").hidden = true; F = null; });

/* ---- logbook ---- */
/* the task that logs a counter, once its level is open: logging carries on after the task is done */
const logTask = id => { const m = mission(); return m && m.levels.filter(l => l.open).flatMap(l => l.tasks).find(t => t.counter === id && t.form); };
for (const id of ["lbRings", "lbMore"]) $(id).addEventListener("click", e => { const f = e.target.closest("[data-form]"); if (f) openForm(f.dataset.form, f.dataset.task); });
function ringSvg(frac, count) {
  const c = 2 * Math.PI * 70, arc = frac > 0 ? `<circle cx="85" cy="85" r="70" fill="none" stroke="#3FE0C5" stroke-width="16" stroke-linecap="round" stroke-dasharray="${(c * frac).toFixed(1)} ${c.toFixed(1)}" transform="rotate(-90 85 85)"/>` : "";
  return `<svg viewBox="0 0 170 170" aria-hidden="true"><circle cx="85" cy="85" r="70" fill="none" stroke="#1B3452" stroke-width="16"/>${arc}
    <text x="85" y="100" text-anchor="middle" fill="#fff" font-size="46" font-weight="800" font-family="Chakra Petch, system-ui">${count}</text></svg>`;
}
async function openLogbook() { await loadProgress(); if (!PROG) return; drawLogbook(); show("logbook"); }
function drawLogbook() {
  const lb = PROG.logbook, rank = PROG.rank;
  $("lbRank").textContent = `LOGBOOK · RANK: ${rank.name.toUpperCase()}${rank.star ? " ★" : ""}`;
  const ringed = lb.yours.filter(c => lb.rings.includes(c.id));
  $("lbRings").innerHTML = ringed.map(c => { const t = logTask(c.id);
    return `<div class="lb-ring"><div role="img" aria-label="${esc(c.name)}: ${c.count}, next milestone ${c.next}">${ringSvg(c.ring, c.count)}</div><b>${esc(c.name)}</b><span>NEXT MILESTONE: ${c.next}</span>${t ? `<button type="button" class="t-act" data-form="${t.form}" data-task="${t.id}">Log one</button>` : ""}</div>`; }).join("");
  const rest = lb.yours.filter(c => !lb.rings.includes(c.id));
  const logBtn = c => { const t = logTask(c.id); return t ? ` <button type="button" class="t-act alt" data-form="${t.form}" data-task="${t.id}">Log one</button>` : ""; };
  $("lbMore").innerHTML = rest.map(c => `<li>${esc(c.name)}: ${c.count}${c.next ? ` · next ${c.next}` : " · every milestone!"}${logBtn(c)}</li>`).join("")
    + lb.yours.filter(c => c.reached.length).map(c => `<li>${star(true)} ${esc(c.name)}: ${c.reached.join(", ")}</li>`).join("");
  $("lbStation").innerHTML = lb.station.map(c => `<li>${esc(c.name)}: ${c.count.toLocaleString("en-US")}</li>`).join("");
  const best = lb.records.filter(r => r.value != null).map(r => `<li>${esc(r.name)}: ${esc(r.label || r.value)}</li>`)
    .concat(lb.firsts.filter(f => f.got).map(f => `<li>${star(true)} ${esc(f.name)}</li>`));
  $("lbBest").innerHTML = best.length ? `<ul class="list small">${best.join("")}</ul>` : "<p>Records and firsts start with Mission 2: the farthest plane, your first military plane, and more.</p>";
}

/* ---- grown-ups: everything here needs the PIN ---- */
let GU_PIN = "", GU_CONFIRM = false;
function openGrownup(ask) { GU_PIN = ""; GU_CONFIRM = false; GU_RESTORE = null; $("guRestore").textContent = "Restore from USB stick"; $("guMain").hidden = true; $("guGate").hidden = false; $("guGateMsg").textContent = typeof ask === "string" ? ask : ""; drawPin(); show("grownup"); }
const drawPin = () => { $("guDots").textContent = "•".repeat(GU_PIN.length) || " "; };
async function grownup(body) { return post("/api/grownup", { pin: GU_PIN, ...body }); }
$("guPad").addEventListener("click", async e => {
  const k = e.target.closest("[data-gk]"); if (!k) return;
  if (k.dataset.gk === "back") GU_PIN = GU_PIN.slice(0, -1);
  else if (k.dataset.gk === "ok") {
    const r = await grownup({ do: "summary" });
    if (r.status === 409 && r.data.setup) { $("guGateMsg").textContent = r.data.error; GU_PIN = ""; drawPin(); return openSetup(); }
    if (!r.ok) { $("guGateMsg").textContent = r.data.error; GU_PIN = ""; drawPin(); return; }
    $("guGate").hidden = true; $("guMain").hidden = false; drawSummary(r.data); return;
  } else if (GU_PIN.length < 4) GU_PIN += k.dataset.gk;
  drawPin();
});
function drawSummary(sum) {
  $("guTasks").innerHTML = sum.missions.map(m => m.levels.map(l => `<div class="gu-lv">MISSION ${m.mission} · LEVEL ${l.level} · ${esc(l.name.toUpperCase())} ${l.star ? "★" : ""}</div>`
    + l.tasks.map(t => `<div class="gu-row"><div>${t.done ? "✓" : "○"} ${esc((t.text.match(/^[^.?!]*[.?!]/) || [t.text])[0])}<br><small>${EVIDENCE[t.evidence]}${t.marked ? " · MARKED DONE" : ""}</small></div>${t.done ? "" : `<button type="button" class="opt" data-mark="${t.id}">Mark done</button>`}</div>`).join("")).join("")).join("");
  $("guIdeas").innerHTML = sum.ideas.length ? sum.ideas.map(i => `<li>${esc(i)}</li>`).join("") : "<li>None yet: they come with each star.</li>";
  $("guMsg").textContent = `Explorer ${sum.explorers}.${sum.sticks.length ? " USB stick: " + sum.sticks.join(", ") + "." : ""}`;
}
async function guDo(body) {
  const r = await grownup(body);
  $("guMsg").textContent = r.data.say || r.data.error || "";
  if (r.ok) { const s = await grownup({ do: "summary" }); if (s.ok) { const msg = $("guMsg").textContent; drawSummary(s.data); $("guMsg").textContent = msg; } loadProgress(); }
}
$("guTasks").addEventListener("click", e => { const b = e.target.closest("[data-mark]"); if (b) guDo({ do: "mark", task: b.dataset.mark }); });
$("guExport").addEventListener("click", () => guDo({ do: "export" }));
let GU_RESTORE = null;                                          // the backup a first tap found; a second tap restores it
$("guRestore").addEventListener("click", async () => {
  const r = await grownup({ do: "restore", file: GU_RESTORE || undefined });
  $("guMsg").textContent = r.data.say || r.data.error || "";
  GU_RESTORE = r.ok && r.data.confirm ? r.data.confirm : null;
  $("guRestore").textContent = GU_RESTORE ? "Tap again to restore" : "Restore from USB stick";
  if (r.ok && !r.data.confirm) loadProgress();
});
$("guExplorer").addEventListener("click", () => {
  if (!GU_CONFIRM) { GU_CONFIRM = true; $("guExplorer").textContent = "Tap again: start a new explorer"; return; }
  GU_CONFIRM = false; $("guExplorer").textContent = "New explorer"; guDo({ do: "new-explorer" });
});
$("guSetup").addEventListener("click", async () => {
  const pin = GU_PIN, r = await grownup({ do: "settings" });
  if (!r.ok) { $("guMsg").textContent = r.data.error || ""; return; }
  await openSetup(r.data); SETUP.current_pin = pin; KEYFOR = "zip"; drawSetup();
});

/* ---- start ---- */
function onAlarmSaved() {}
function refreshAll() { loadSky(); loadGear(); alarmLoop(); loadProgress(); }
(async () => {
  let configured = true;
  try {
    const s = await api("/api/status");
    if (s.demo) FROZEN = new Date(s.now).getTime(); else NOW_OFFSET = new Date(s.now) - Date.now();
    tz.zone = s.timezone; configured = s.configured;
    if (Array.isArray(s.names) && s.names.length === 12) MISSIONS = s.names;
    ACTIVATION = s.activation || {};
  } catch (e) {}
  drawTiles(1); tick(); setInterval(tick, 10000);
  refreshAll(); setInterval(loadSky, 15 * 60000); setInterval(loadGear, 30 * 60000); 
  setInterval(loadProgress, 60000);
  if (!configured) return openSetup();                 // first start: a grown-up sets it up before anything else
  const want = location.hash.slice(1);
  if (OPEN[want]) { await loadProgress(); OPEN[want](); }        // levels and the logbook need progress first
  else if (["home", "sky", "bedside"].includes(want)) show(want);
})();
