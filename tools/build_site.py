"""Build the public site from kit/: the kid page and the build guide. Output goes to site/dist/.

    uv run python tools/build_site.py

Nothing here is written by hand: change kit/*.yaml and rebuild. GitHub Pages publishes site/dist.
The business pricing model is not part of this site; it stays private.
"""
from __future__ import annotations

import html
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlencode

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from theme import with_theme  # noqa: E402  (light/dark on every page; see tools/theme.py)

ROOT = Path(__file__).resolve().parents[1]
KIT, DIST = ROOT / "kit", ROOT / "site" / "dist"
REPO = "opencrates/skywave"
WHO = {"kid": "Kid", "grown-up": "Grown-up", "grown-up helps": "Kid, grown-up helps", "together": "Together"}
e = html.escape


def kit_version() -> str:
    try:
        return subprocess.run(["git", "describe", "--tags", "--always", "--dirty"], cwd=ROOT, capture_output=True, text=True).stdout.strip() or "dev"
    except OSError:
        return "dev"


def load():
    parts = yaml.safe_load((KIT / "parts.yaml").read_text())
    features = {f["id"]: f for f in yaml.safe_load((KIT / "features.yaml").read_text())["features"]}
    missions = [yaml.safe_load(p.read_text()) for p in sorted((KIT / "missions").glob("*.yaml"))]
    return parts, features, missions


def escaped(v):
    """Every string in kit data, HTML-escaped: shown through innerHTML it reads exactly as written."""
    if isinstance(v, str):
        return e(v, quote=True)
    if isinstance(v, list):
        return [escaped(x) for x in v]
    if isinstance(v, dict):
        return {k: escaped(x) for k, x in v.items()}
    return v


def prep_time(m) -> str:
    """The grown-up's prep for a box, as kit/missions says: 'about 75 min', marked as an estimate until timed."""
    p = m["prep"]
    return f"about {p['minutes']} min" + ("" if p.get("timed") else " (estimate)")


def prep_average(missions) -> int:
    """The average prep per box, to the nearest 5 minutes."""
    return 5 * round(sum(m["prep"]["minutes"] for m in missions) / len(missions) / 5)


def kid_page(missions, parts_doc=None) -> str:
    powers = [{"n": m["mission"], "name": m["name"], "icon": m["icon"], "color": m["color"], "val": m["page"]["tile"],
               "doit": m["page"]["pitch"], "mins": m["build_minutes"], "build": m["page"]["build"],
               "items": m["page"]["box_items"], "bonus": m["page"].get("bonus"), "fact": m["page"]["fact"], "freq": m["freq"],
               "label": m["page"].get("label"), "prep": prep_time(m),
               "levels": [{"n": lv["level"], "name": lv["name"], "summary": lv["summary"]} for lv in m.get("levels") or []]}
              for m in missions]
    tpl = (ROOT / "site/templates/kid.html").read_text()
    # the page shows kit text as HTML; check.py keeps it plain words, and this makes sure even if it's skipped
    powers = escaped(powers)
    # "</" can't appear inside a <script>, or kit text could end the script early
    data = json.dumps(powers, ensure_ascii=False).replace("</", "<\\/").replace("<!--", "<\\!--")
    page = tpl.replace("/*POWERS*/[]", data)
    # the grown-up numbers come from the same parts list as the crate guide, so the two pages always agree
    parts_doc = parts_doc or load()[0]
    cost = {m["mission"]: box_cost(box_rows(parts_doc, m["mission"])) for m in missions}
    later = sorted(v for n, v in cost.items() if n != 1)
    big = max(cost, key=cost.get)
    name = {m["mission"]: m["name"] for m in missions}
    for k, v in {"YEAR": usd(sum(cost.values()), False), "BOX1": usd(cost.get(1, 0), False),
                 "BIGGEST": e(f"Box {big} ({name[big]}): {usd(cost[big], False)}"),
                 "TYPICAL": usd(later[len(later) // 2] if later else 0, False)}.items():
        page = page.replace(f"<!--{k}-->", v)
    return page


CSS = """
:root{color-scheme:light;--bg:#F4F8FC;--card:#fff;--ink:#10213A;--muted:#4E6180;--line:#D5E0EC;--accent:#B83E0C;--accent-bg:#B83E0C;--ok:#17754A;--warn:#8A5A0B;--soft:#EAF1F8}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){color-scheme:dark;--bg:#0B1626;--card:#11233A;--ink:#E6F0FA;--muted:#9FB4CC;--line:#22384F;--soft:#162B44;--accent:#FF7A45;--ok:#4FD39A;--warn:#F2B84B}}
:root[data-theme=dark]{color-scheme:dark;--bg:#0B1626;--card:#11233A;--ink:#E6F0FA;--muted:#9FB4CC;--line:#22384F;--soft:#162B44;--accent:#FF7A45;--ok:#4FD39A;--warn:#F2B84B}
.nav{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}.prep{color:var(--muted);font-size:15px;font-weight:700;margin:0 0 8px}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:17px/1.55 Nunito,system-ui,sans-serif}
.wrap{max-width:860px;margin:0 auto;padding:32px 16px 64px}a{color:var(--accent)}
h1,h2,h3{font-family:"Chakra Petch",system-ui,sans-serif;line-height:1.15;margin:0}h1{font-size:40px}h2{font-size:28px;margin-top:40px}h3{font-size:21px}
.eyebrow{font:700 13px/1 "JetBrains Mono",monospace;letter-spacing:.12em;text-transform:uppercase;color:var(--accent)}
.lede{color:var(--muted);font-size:19px}.top{display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;align-items:baseline;margin-bottom:24px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:18px 20px;margin:14px 0}
.missions{display:grid;gap:10px;padding:0;list-style:none}.missions li{display:flex;justify-content:space-between;gap:12px;background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 16px}
.badge{display:inline-block;font:700 12px/1 "JetBrains Mono",monospace;letter-spacing:.04em;border-radius:999px;padding:5px 9px;border:1px solid currentColor;white-space:nowrap}
.b-ok{color:var(--ok)}.b-warn{color:var(--warn)}.b-muted{color:var(--muted)}
  .scroll{overflow-x:auto}table{width:100%;border-collapse:collapse;font-size:15px}th,td{text-align:left;padding:8px 6px;border-bottom:1px solid var(--line);vertical-align:top}th{font:700 12px "JetBrains Mono",monospace;color:var(--muted);text-transform:uppercase}
td.num{text-align:right;white-space:nowrap}.step{display:grid;grid-template-columns:48px 1fr;gap:14px}
.num-circle{width:40px;height:40px;border-radius:50%;background:var(--accent-bg);color:#fff;display:grid;place-items:center;font:700 18px "Chakra Petch",sans-serif}
.meta{color:var(--muted);font-size:14px;margin:2px 0 8px}.check{background:var(--soft);border-radius:10px;padding:10px 12px;margin:10px 0}
.badges{display:flex;gap:6px;flex-wrap:wrap;margin-top:8px}.badges .badge{white-space:normal;line-height:1.35;text-align:left}.chips{display:flex;gap:6px;flex-wrap:wrap;margin:6px 0}.chip{background:var(--soft);border-radius:8px;padding:2px 8px;font-size:14px}
.feedback{font-size:14px}.photo{border:2px dashed var(--line);border-radius:10px;padding:18px;color:var(--muted);text-align:center;font-size:14px;margin:10px 0}
@media print{:root{--bg:#fff;--card:#fff;--ink:#000;--muted:#333;--line:#999;--soft:#eee;--accent:#000}.feedback,.nav,.photo,.noprint,.badges{display:none!important}.card{break-inside:avoid;border-color:#999}body{background:#fff;color:#000;font-size:11pt}.wrap{max-width:none;padding:0}a{color:#000;text-decoration:none}h2{break-after:avoid}}
"""


def page(title: str, body: str, depth: int = 1) -> str:
    up = "../" * depth
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(title)}</title><link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Chakra+Petch:wght@600;700&family=Nunito:wght@400;700;800&family=JetBrains+Mono:wght@500;700&display=swap">
<style>{CSS}</style></head><body><div class="wrap"><p class="nav"><span><a href="{up}">Skywave</a> · <a href="{up}guide/">Build guide</a></span><!--THEME--></p>{body}</div></body></html>"""


def issue_link(step_id: str, title: str, version: str, worked: bool) -> str:
    label = "worked" if worked else "stuck"
    q = {"title": f"[{step_id}] {'Worked' if worked else 'Stuck'}: {title}", "labels": f"feedback,{label}",
         "body": f"Step: {step_id}\nKit version: {version}\n\nWhat happened:\n\nPhoto (optional, drag it here):\n"}
    return f"https://github.com/{REPO}/issues/new?{urlencode(q)}"


def guide_index(missions, version) -> str:
    rows = []
    for m in missions:
        g = m.get("guide", {})
        st = g.get("status", "not-written")
        badge = {"ready": '<span class="badge b-ok">Family-tested</span>', "draft": '<span class="badge b-warn">Draft: help us test it</span>'}.get(st, '<span class="badge b-muted">Coming</span>')
        name = f'<a href="m{m["mission"]:02d}.html">Mission {m["mission"]}: {e(m["name"])}</a>' if g.get("steps") else f'Mission {m["mission"]}: {e(m["name"])}'
        rows.append(f"<li><span>{name}<br><span class='meta'>Grown-up prep {e(prep_time(m))}</span></span>{badge}</li>")
    body = f"""<div class="top"><div><span class="eyebrow">Skywave build guide · kit {e(version)}</span><h1>Build it with your kid</h1></div></div>
<p class="lede">Every step, every part and where to buy it. Each family orders its own parts. This guide is being tested by a few families now: if a step works or trips you up, the buttons under it tell us, and that's how a step earns its Family-tested badge.</p>
<ul class="missions">{''.join(rows)}</ul>
<p class="meta">Built from the kit's source files, so the parts lists here always match the guide steps and the Command Center software.</p>"""
    return page("Skywave build guide", body)


def part_row(r: dict) -> str:
    price = f"${r['price']:.2f}" if r["price"] else "optional"
    if r.get("price_status") == "test":
        price += '<br><span class="badge b-warn">fit being tested</span>'
    elif r.get("price_status") == "est":
        price += '<br><span class="badge b-muted">estimate</span>'
    buy = f'<a href="{e(r["link"])}">Buy</a>' if r.get("link") else ""
    return (f"<tr><td><b>{e(r['name'])}</b><br><span class='meta'>{e(r['model'])}</span></td>"
            f"<td>{e(r['job'])}</td><td class='num'>{price}</td><td>{buy}</td></tr>")


def mission_page(m, parts, features, version) -> str:
    n = m["mission"]
    rows = [r for pm in parts["missions"] if pm["mission"] == n for r in pm["rows"] if "id" in r and r.get("kind") != "shipping"]
    by_id = {r["id"]: r for r in rows}
    total = sum(r["price"] for r in rows if r.get("kind") == "part")
    trs = "".join(part_row(r) for r in rows)
    g = m["guide"]
    steps = []
    for i, st in enumerate(g["steps"], 1):
        chips = "".join(f'<span class="chip">{e(by_id[p]["name"])}</span>' for p in st.get("parts", []) if p in by_id)
        badges = []
        if st.get("bench"):
            badges.append('<span class="badge b-ok">Software bench-tested</span>')
        if st.get("verify"):
            badges.append(f'<span class="badge b-warn">To verify: {e(st["verify"])}</span>')
        coming = [features[f]["title"] for f in st.get("features", []) if features.get(f, {}).get("status") == "planned"]
        if coming:
            badges.append(f'<span class="badge b-warn">Software coming: {e("; ".join(coming))}</span>')
        steps.append(f"""<div class="card step" id="{st['id']}"><div class="num-circle">{i}</div><div>
<h3>{e(st['title'])}</h3><div class="meta">{e(WHO.get(st['who'], st['who']))} · about {st['minutes']} min · step {e(st['id'])}</div>
{f'<div class="chips">{chips}</div>' if chips else ''}<p>{e(st['text'])}</p>
<div class="photo">Photo from the test build goes here</div>
<div class="check"><b>Check it works:</b> {e(st['check'])}</div>
<div class="badges">{''.join(badges)}</div>
<p class="feedback"><a href="{e(issue_link(st['id'], st['title'], version, True))}">This step worked</a> · <a href="{e(issue_link(st['id'], st['title'], version, False))}">I got stuck</a></p>
</div></div>""")
    mins = sum(s["minutes"] for s in g["steps"])
    body = f"""<div class="top"><div><span class="eyebrow">Mission {n} · {e(m['freq'])} · kit {e(version)}</span><h1>{e(m['name'])}</h1></div>
<span class="badge {'b-ok' if g['status'] == 'ready' else 'b-warn'}">{'Family-tested' if g['status'] == 'ready' else 'Draft: help us test it'}</span></div>
<p class="lede">{e(m['page']['pitch'])}</p>
<p class="noprint"><a href="m{n:02d}-book.html">Print the kid's mission book</a> (build steps, levels and field notes, folded into a booklet) · <button type="button" onclick="print()">Print this guide</button></p>
<h2>What to buy</h2><div class="card"><div class="scroll"><table><thead><tr><th>Part</th><th>What it does</th><th>Price</th><th></th></tr></thead><tbody>{trs}</tbody></table></div>
<p class="meta">About ${total:,.0f} in parts before shipping. Prices are US retail at quantity 1, checked at the store; shipping depends on your address.</p></div>
<h2>Before build day</h2><div class="card"><p class="prep">Grown-up prep: {e(prep_time(m))}. {e(m['prep']['what'])}</p>{e(g.get('grown_up_prep', ''))}</div>
<h2>Build it · about {mins} minutes</h2>{''.join(steps)}{levels_section(m) if m.get("levels") else ""}"""
    return page(f"Mission {n}: {m['name']} · Skywave guide", body).replace("</style>", LEVEL_CSS + "</style>")


EVIDENCE = {"device": "Command Center checks it", "checked": "Checked against the real sky",
            "predict": "The kid predicts first, then the sky is checked", "honor": "On the kid's honor"}
STAR = ('<svg class="star" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2.6l2.8 6 6.6.8-4.9 4.5 1.3 6.5L12 17.2l-5.8 '
        '3.2 1.3-6.5-4.9-4.5 6.6-.8z" fill="none" stroke="currentColor" stroke-width="1.4"/></svg>')


NEEDS = {"sky": " · needs a clear sky", "event": " · needs the right night"}


def task_item(t: dict) -> str:
    alt = f"<br><span class='meta'>{e(t['alt'])}</span>" if t.get("alt") else ""
    return f"<li><b>{e(t['text'])}</b><br><span class='meta'>{EVIDENCE[t['evidence']]}{NEEDS.get(t.get('needs'), '')}</span>{alt}</li>"


def levels_section(m) -> str:
    """The guide's levels: what each task asks and how Command Center checks it."""
    n, out = m["mission"], []
    for lv in m["levels"]:
        rule = "All of these on build day." if lv["level"] == 1 else "Any two earn the star; the third stays open for when the sky cooperates."
        tasks = "".join(task_item(t) for t in lv["tasks"])
        out.append(f"""<div class="card level"><div class="lv-head">{STAR}<div><span class="eyebrow">Level {lv['level']}</span><h3>{e(lv['name'])}</h3></div></div>
<p>{e(lv['summary'])} <span class="meta">{rule}</span></p><ul class="tasks">{tasks}</ul></div>""")
    return (f"""<h2>Three levels</h2><p class="lede">After the build, each mission has three levels that go deeper: get it working, figure it out, push it further. Each one opens the next, and stars show on the Command Center tile. <a href="m{n:02d}-book.html">Print the mission book</a> for your kid to color in each star and write the date.</p>"""
            + "".join(out))


def icons() -> dict[str, str]:
    """The mission icons, taken from the kid page's own SVG symbols, so the book and page always match."""
    tpl = (ROOT / "site/templates/kid.html").read_text()
    return {name: f'<svg width="24" height="24" viewBox="{vb}"{attrs}>{body}</svg>'
            for name, vb, attrs, body in re.findall(r'<symbol id="i-([\w-]+)" viewBox="([^"]+)"([^>]*)>(.*?)</symbol>', tpl, re.S)}


def patch_svg(m, size: str = "100%", colour: bool = True) -> str:
    """A round mission patch: icon, name and number, to color in or cut out."""
    icon = icons().get(m["icon"], "")
    fill = m["color"] if colour else "none"
    return f"""<svg class="patch" viewBox="0 0 200 200" width="{size}" height="{size}" aria-hidden="true">
<circle cx="100" cy="100" r="92" fill="{fill}" fill-opacity="{.18 if colour else 0}" stroke="currentColor" stroke-width="3"/>
<circle cx="100" cy="100" r="80" fill="none" stroke="currentColor" stroke-width="1.5" stroke-dasharray="4 5"/>
<g transform="translate(64 44) scale(3)" color="currentColor">{icon}</g>
<text x="100" y="142" text-anchor="middle" font-family="Chakra Petch, sans-serif" font-weight="700" font-size="17" fill="currentColor">{e(m['name'].upper())}</text>
<text x="100" y="162" text-anchor="middle" font-family="JetBrains Mono, monospace" font-size="11" fill="currentColor">MISSION {m['mission']}</text></svg>"""


def chunk(items: list, size, budget: int) -> list[list]:
    """Group items into pages so each page's text stays under a budget (a half-letter page holds about 1,300
    characters of step text at the book's type size)."""
    pages, cur, used = [], [], 0
    for it in items:
        n = size(it)
        if cur and used + n > budget:
            pages.append(cur)
            cur, used = [], 0
        cur.append(it)
        used += n
    return pages + ([cur] if cur else [])


def book_pages(m, parts, all_missions) -> list[str]:
    """The mission book's pages in reading order, each one half a sheet of letter paper (5.5 x 8.5 in)."""
    n, g = m["mission"], m["guide"]
    box = [r for pm in parts["missions"] if pm["mission"] == n for r in pm["rows"] if r.get("kind") == "part"]
    pages = [f"""<div class="cover"><span class="eyebrow">Skywave · Mission {n} · {e(m['freq'])}</span><h1>{e(m['name'])}</h1>
<p class="lede">My mission book</p><div class="cover-patch">{patch_svg(m)}</div><p class="who">This book belongs to: ____________________</p></div>""",
             f"""<h2>Before build day</h2><p class="small"><b>For your grown-up ({e(prep_time(m))}).</b> {e(g.get('grown_up_prep', ''))}</p>
<h2>What's in the box</h2><ul class="boxes">{''.join(f'<li>{e(r["name"])}</li>' for r in box)}</ul>
<p class="small">Tick each one off as you lay it on the table.</p>"""]
    if m.get("unlock"):
        pages.append(unlock_page(m))
    steps = list(enumerate(g["steps"], 1))
    for group in chunk(steps, lambda st: len(st[1]["text"]) + len(st[1]["check"]) + 160, 1300):
        pages.append("".join(f"""<div class="bstep"><b class="num">{i}</b><div><h3>{e(st['title'])}</h3>
<p class="meta">{e(WHO.get(st['who'], st['who']))} · about {st['minutes']} min</p><p>{e(st['text'])}</p>
<p class="check">☐ <b>Check it works:</b> {e(st['check'])}</p></div></div>""" for i, st in group))
    for lv in m.get("levels") or []:
        pages.append(f"""<div class="b-level"><div class="lv-top">{STAR}<div><span class="eyebrow">Level {lv['level']}</span><h2>{e(lv['name'])}</h2></div></div>
<p>{e(lv['summary'])}</p><p class="date">Date I earned this star: ______________</p>
<ul class="boxes">{''.join(f'<li>{e(t["text"])}</li>' for t in lv['tasks'])}</ul>
<p class="small">{'All three on build day.' if lv['level'] == 1 else 'Any two earn the star.'} Color in the star when Command Center lights it up.</p></div>""")
    rows = "".join("<tr><td></td><td></td><td></td><td class='pts'>ground · low · half · high · up</td></tr>" for _ in range(9))
    notes = f"""<h2>Field notes</h2><p class="small">Take this outside. Write down when you looked, then log it on Command Center tonight or tomorrow morning. The sun sets in the west.</p>
<table><thead><tr><th>Date</th><th>Time</th><th>What I saw</th><th>How high (circle)</th></tr></thead><tbody>{rows}</tbody></table>"""
    pages += [notes, notes]
    if n == 1:
        # Mission 1's inside back cover collects every mission's patch; its own is printed there, to color in
        slots = "".join(f'<div class="slot">{slot(x)}</div>' for x in all_missions)
        end = [f'<h2>My patch collection</h2><p class="small">Each mission book ends with its patch. Cut it out and glue it here.</p><div class="slots">{slots}</div>',
               f'<div class="cover back"><h2>Skywave</h2><p class="small">A radio lab that levels up. Twelve missions, one Command Center.</p></div>']
    else:
        # the patch is on the back cover; the page behind it is the patch's back, so cutting it out loses nothing
        # the patch is a collection slot's size, at the same height on both pages, so its back lines up with it
        end = [f'<h2>Mission {n} complete</h2><p class="small">The circle below is the back of your patch.</p>'
               f'<div class="patch-spot back"><p>Mission {n}<br>Earned<br>______</p></div>',
               f'<div class="cover back"><h2>{e(m["name"])}</h2><p class="small">Cut out your patch along the dashed line and glue it '
               f'into the patch collection at the back of your Mission 1 book.</p></div><div class="patch-spot">{patch_svg(m, "100%")}</div>']
    while (len(pages) + len(end)) % 4:
        pages.append('<h2>Notes</h2><div class="lines"></div>')            # a booklet needs a multiple of 4 pages
    return pages + end


def unlock_page(m) -> str:
    """The end of the book's first chapter: the mission's unlock code. Typing it into Command Center wakes the mission up
    BEFORE the hardware goes on; it waits, asleep, until the kid says the module is plugged in."""
    u = m["unlock"]
    digits = "".join(f"<b>{e(d)}</b>" for d in u["code"])
    return (f"""<h2>Your mission code</h2><p>You've read the plan. Now wake up Mission {m['mission']}.</p>
<div class="unlock-code" aria-label="Mission {m['mission']} unlock code">{digits}</div>
<p class="small">Where the number comes from: {e(u['why'])}.</p>
<ol class="small"><li>On Command Center, tap <b>Mission code</b> and type the number on the pad.</li>
<li>The {e(m['name'])} tile wakes up, then waits. It won't look for anything yet.</li>
<li>Build. When you reach the plug-in step, tap <b>Plugged in</b> on the tile and Command Center checks for your hardware.</li></ol>""")


def slot(x) -> str:
    """One circle in Mission 1's patch collection: its own patch printed to color in, the rest to glue."""
    if x["mission"] == 1:
        return patch_svg(x, colour=False)
    return f"<span>Glue your Mission {x['mission']} patch here</span>"


def booklet_order(n: int) -> list[tuple[int, int]]:
    """The page pairs for each printed side, so a double-sided stack folds into a book (saddle stitch).
    Side 1 of sheet k: last-but-2k on the left, 2k+1 on the right; side 2: 2k+2 left, last-1-2k right (1-based)."""
    out = []
    for k in range(n // 4):
        out += [(n - 2 * k, 2 * k + 1), (2 * k + 2, n - 1 - 2 * k)]
    return out


def book_page(m, parts=None, all_missions=None) -> str:
    """The mission book, printed at home. On screen the pages read in order; printed, they come out in booklet
    order (fold the stack in half) or two to a sheet in reading order (cut and stack)."""
    parts = parts or load()[0]
    all_missions = all_missions or load()[2]
    pages = book_pages(m, parts, all_missions)
    n = len(pages)
    page = lambda i: f'<section class="page" data-page="{i}">{pages[i - 1]}<span class="folio">{i}</span></section>'
    screen = "".join(page(i) for i in range(1, n + 1))
    booklet = "".join(f'<div class="side">{page(a)}{page(b)}</div>' for a, b in booklet_order(n))
    single = "".join(f'<div class="side">{page(i)}{page(i + 1)}</div>' for i in range(1, n + 1, 2))
    how = f"""<div class="howto noprint"><span class="eyebrow">Skywave · Mission {m['mission']}</span><h1>{e(m['name'])}: mission book</h1>
<p class="lede">{n} pages, half the size of a sheet of letter paper. Print it at home: no phone or computer needed at the build table.</p>
<div class="modes" role="radiogroup" aria-label="How to print">
<label><input type="radio" name="mode" value="booklet" checked> <b>As a booklet</b>: print double-sided, flipping on the short edge, on {n // 4} sheets. Fold the stack in half. Staple the fold twice, or punch two holes on the fold and tie them with string, kite string or dental floss.</label>
<label><input type="radio" name="mode" value="single"> <b>One side only</b>: {n // 2} sheets, two pages each in reading order. Cut each sheet in half, stack the pages, and staple the top corner.</label></div>
<p><button type="button" onclick="print()">Print</button></p></div>"""
    script = """<script>for (const r of document.querySelectorAll('[name=mode]')) r.addEventListener('change', () => { document.body.dataset.mode = r.value; });</script>"""
    body = f'{how}<div class="screen-pages noprint">{screen}</div><div class="print-booklet">{booklet}</div><div class="print-single">{single}</div>{script}'
    return page_html(f"Mission {m['mission']}: {m['name']} mission book · Skywave", body)


def page_html(title, body):
    return page(title, body).replace("</style>", BOOK_CSS + "</style>").replace('<div class="wrap">', '<div class="wrap book">', 1)


BOOK_CSS = """
.book .page{--ink:#10213A;--muted:#4E6180;--accent:#B83E0C;--soft:#EEF3F8;--line:#CCD;color-scheme:light}  /* paper stays paper in dark mode */
.book .page{width:5.5in;height:8.5in;box-sizing:border-box;padding:.42in .45in .5in;position:relative;overflow:hidden;background:#fff;color:#10213A;font-size:10.5pt;line-height:1.4}
.book .page h1{font-size:30pt;margin:.1in 0}.book .page h2{font-size:15pt;margin:.12in 0 .06in}.book .page h3{font-size:12pt;margin:0}.book .page p{margin:.05in 0}
.book .page .eyebrow{color:#B83E0C}.book .page .meta,.book .page .small{font-size:9pt;color:#334}.book .folio{position:absolute;bottom:.22in;left:0;right:0;text-align:center;font:9pt "JetBrains Mono",monospace;color:#556}
.screen-pages{display:grid;gap:18px;justify-items:center}.screen-pages .page{box-shadow:0 2px 10px rgba(0,0,0,.25);border-radius:4px;max-width:100%;height:auto;aspect-ratio:5.5/8.5;overflow:hidden}
@media (max-width:600px){.screen-pages .page{width:100%;font-size:9pt;overflow:visible;min-width:0}.screen-pages .cover{grid-template-columns:minmax(0,1fr)}.screen-pages .cover-patch{max-width:100%}.screen-pages .slots{grid-template-columns:repeat(3,minmax(0,1fr))}.screen-pages .slot .patch{max-width:100%;height:auto}}
.cover{display:grid;justify-items:center;text-align:center;gap:.08in;padding-top:.3in}.cover-patch{width:3.2in;color:#10213A}.cover .who{margin-top:.25in}.cover.back{padding-top:2.5in}
.bstep{display:grid;grid-template-columns:.38in 1fr;gap:.1in;margin-bottom:.14in}.bstep .num{width:.32in;height:.32in;border-radius:50%;background:#10213A;color:#fff;display:grid;place-items:center;font:700 12pt "Chakra Petch",sans-serif}
.bstep .check{background:#EEF3F8;border-radius:6px;padding:.05in .08in}
.unlock-code{display:flex;gap:.1in;justify-content:center;margin:.2in 0}.unlock-code b{font:700 .5in monospace;border:2px solid #10213A;border-radius:6px;padding:.05in .12in}.boxes{margin:.06in 0;padding:0;list-style:none}.boxes li{padding-left:.26in;position:relative;margin:.05in 0}.boxes li::before{content:"";position:absolute;left:0;top:.03in;width:.14in;height:.14in;border:1.5px solid #10213A;border-radius:2px}
.lv-top{display:flex;gap:.12in;align-items:center}.b-level .star{width:.9in;height:.9in;color:#10213A}.date{font-weight:700}
.book table{width:100%;border-collapse:collapse;font-size:8.5pt}.book th,.book td{border:1px solid #889;padding:.03in}.book td{height:.42in}.book td.pts{font-size:7pt;color:#556}
.slots{display:grid;grid-template-columns:repeat(3,1fr);gap:.1in;margin-top:.1in}.slot{aspect-ratio:1;border:1.5px dashed #889;border-radius:50%;display:grid;place-items:center;text-align:center;font-size:7.5pt;color:#556;padding:.08in;color:#10213A}
.patch-spot{position:absolute;top:4.6in;left:calc(50% - .7in);width:1.4in;height:1.4in;color:#10213A}
.patch-spot.back{border:1.5px dashed #889;border-radius:50%;display:grid;place-items:center;text-align:center;font-size:9pt;font-weight:700}
.slot .patch{width:1.3in;height:1.3in}
.lines{height:6.6in;background:repeating-linear-gradient(#fff 0 .32in,#BBC 0 calc(.32in + 1px))}
.print-booklet,.print-single{display:none}
.howto .modes{display:grid;gap:8px;margin:12px 0}.howto label{display:block;background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 12px}
@media print{
  @page{size:letter landscape;margin:0}
  body{background:#fff}.book{padding:0;max-width:none;margin:0}.noprint,.nav{display:none!important}
  body:not([data-mode=single]) .print-booklet{display:block}body[data-mode=single] .print-single{display:block}
  .side{display:flex;width:11in;height:8.5in;break-after:page;page-break-after:always}.side:last-child{break-after:auto}
  .page{box-shadow:none;border-radius:0}
}
"""
LEVEL_CSS = """
.level .lv-head{display:flex;gap:12px;align-items:center}.level .star{width:40px;height:40px;color:var(--accent)}.tasks{padding-left:20px;margin:8px 0 0}.tasks li{margin:8px 0}
"""



# ---------- the crate guide: a grown-up's page for running the boxes at home ----------

LOCAL = {"hardware", "print", "home", "fees"}                 # nothing to order ahead
GENERIC = {"hardware", "online", "home", "print"}             # stuff a family may already have, or can buy anywhere
STATUS_TAG = {"test": '<span class="st test">fit being tested</span>', "est": '<span class="st est">estimate</span>'}


def first_sentence(text: str) -> str:
    return re.split(r"(?<=[.!?])\s", text.strip(), maxsplit=1)[0]


def usd(v: float, cents: bool = True) -> str:
    return f"${v:,.2f}" if cents and v != int(v) else f"${v:,.0f}"


def box_rows(parts_doc, n: int) -> list[dict]:
    """What box n's orders hold: its own parts, less any bought with an earlier box, plus later boxes' parts that
    are bought with this one (marked for_box), so each box's total is what its orders really cost."""
    own = [r for pm in parts_doc["missions"] if pm["mission"] == n for r in pm["rows"] if "id" in r and r.get("buy_with", n) == n]
    early = [dict(r, for_box=pm["mission"]) for pm in parts_doc["missions"] if pm["mission"] != n
             for r in pm["rows"] if "id" in r and r.get("buy_with") == n]
    return own + early


def bought_earlier(parts_doc, n: int) -> list[dict]:
    return [r for pm in parts_doc["missions"] if pm["mission"] == n for r in pm["rows"] if "id" in r and r.get("buy_with", n) != n]


def box_cost(rows) -> float:
    return sum(r["price"] for r in rows if r.get("kind") in ("part", "shipping"))


def lead_days(r, stores) -> int:
    return (r.get("days") or stores[r["store"]]["days"])[1]


def box_lead(rows, stores) -> int:
    return max([lead_days(r, stores) for r in rows if r.get("kind") in ("part", "shipping")] or [0])


def ahead(days: int) -> str:
    if days <= 0:
        return "nothing to order ahead"
    weeks = -(-days // 7)
    return "order a week ahead" if weeks == 1 else f"order {weeks} weeks ahead"


def order_table(rows, stores) -> str:
    """The box's parts as one order per store, in the order the stores first come up, each with its subtotal."""
    buy = [r for r in rows if r.get("kind") in ("part", "shipping")]
    out = []
    for key in dict.fromkeys(r["store"] for r in buy):
        st, mine = stores[key], [r for r in buy if r["store"] == key]
        lo, hi = mine[0].get("days") or st["days"]
        hi = max(lead_days(r, stores) for r in mine)
        when = "" if key in LOCAL else f" · usually {lo}–{hi} days"
        name = f'<a href="{e(st["url"])}">{e(st["name"])}</a>' if st.get("url") else e(st["name"])
        out.append(f'<tr class="store"><th>{name}<span>{when}</span></th><th class="num">{usd(box_cost(mine))}</th></tr>')
        for r in mine:
            title = f'<a href="{e(r["link"])}">{e(r["name"])}</a>' if r.get("link") and r.get("kind") != "shipping" else e(r["name"])
            why = r.get("job") or ""
            if r.get("for_box"):
                title += f" <b>(for Box {r['for_box']})</b>"
            stock = r.get("note") if "stock" in (r.get("note") or "").lower() else ""
            out.append(f'<tr><td>{title}<span class="model">{e(r["model"])}</span>'
                       f'{f"<span class=why>{e(why)}</span>" if why else ""}{f"<span class=stock>{e(stock)}</span>" if stock else ""}</td>'
                       f'<td class="num">{usd(r["price"]) if r["price"] else "free"}<br>{STATUS_TAG.get(r.get("price_status"), "")}</td></tr>')
    return f'<div class="order"><table><tbody>{"".join(out)}</tbody></table></div>'


def disclaimer_html() -> str:
    """The fine print beside the shopping lists, from kit/disclaimer.yaml (the one place its words live)."""
    d = yaml.safe_load((KIT / "disclaimer.yaml").read_text())
    return f'<p class="fine">{e(d["text"].format(age=d["age"]))}</p>'


def crate_page(parts_doc, features, missions, books: set[int] | None = None) -> str:
    """The grown-up's guide to running Skywave at home: the year, the monthly rhythm, each box as one order per
    store with how early to order, the cost trade-offs, and how to help. Every number comes from parts.yaml."""
    stores, books = parts_doc["stores"], books or set()
    by_n = {m["mission"]: m for m in missions}
    boxes = [(m, box_rows(parts_doc, m["mission"])) for m in missions]
    cost = {m["mission"]: box_cost(rows) for m, rows in boxes}
    year = sum(cost.values())
    top = max(cost.values())
    later = sorted(cost[n] for n in cost if n != 1)
    typical = later[len(later) // 2]
    real_stores = {r["store"] for _, rows in boxes for r in rows if r.get("kind") in ("part", "shipping") and r["store"] not in GENERIC | LOCAL}
    longest = max(box_lead(rows, stores) for _, rows in boxes)
    slowest = next(m["mission"] for m, rows in boxes if box_lead(rows, stores) == longest)
    ship = sum(r["price"] for _, rows in boxes for r in rows if r.get("kind") == "shipping")

    crates = "".join(
        f'<a class="crate" role="listitem" href="#box-{m["mission"]}" aria-label="Box {m["mission"]}, {e(m["name"])}, {usd(cost[m["mission"]], False)}">'
        f'<i style="height:{max(10, round(cost[m["mission"]] / top * 100))}%"></i><b>{m["mission"]}</b></a>' for m, _ in boxes)
    tiles = "".join(f'<div class="tile"><b>{b}</b><span>{t}</span></div>' for b, t in [
        (usd(year, False), "parts for the whole year, shipping included"),
        (usd(cost[1], False), "Box 1, the Command Center every other box plugs into"),
        (usd(top, False), f"the biggest: Box {max(cost, key=cost.get)}, {by_n[max(cost, key=cost.get)]['name']}"),
        (usd(typical, False), "a typical box after Box 1 (the middle of boxes 2–12)"),
        (f"{-(-longest // 7)} weeks", f"the furthest ahead you'll order (Box {slowest}); most boxes need 1–3"),
        (f"{prep_average(missions)} min", "your prep for a typical box: order, print, pack (an estimate)"),
    ])

    cards = []
    for m, rows in boxes:
        n = m["mission"]
        optional = [r for r in rows if r.get("kind") == "optional"]
        used = [k for k in dict.fromkeys(r["store"] for r in rows if r.get("kind") in ("part", "shipping")) if k not in ("print", "home", "fees")]
        facts = [m["page"].get("label") or f"about {m['build_minutes']} min to build", ahead(box_lead(rows, stores))] + ([f"{len(used)} stores" if len(used) > 1 else "1 store"] if used else [])
        extra = ""
        earlier = bought_earlier(parts_doc, n)
        if earlier:
            extra += ('<div class="extra"><h4>Already bought with an earlier box</h4><ul>'
                      + "".join(f'<li>{e(r["name"])} <span class="model">(with Box {r["buy_with"]})</span></li>' for r in earlier) + "</ul></div>")
        if optional:
            def item(r):
                bare = r["name"].removeprefix("Optional: ").removeprefix("Optional upgrade: ")
                name = e(bare[:1].upper() + bare[1:])
                name = f'<a href="{e(r["link"])}">{name}</a>' if r.get("link") else name
                why = (r.get("note") or r.get("job") or "").removeprefix("Not in the box; ").removeprefix("Not in the box. ")
                return f'<li>{name} <span class="model">{e(why[:1].upper() + why[1:])}</span></li>'
            items = "".join(item(r) for r in optional)
            extra += f'<div class="extra"><h4>Not in the box: optional extras</h4><ul>{items}</ul></div>'
        prints = (f'<a href="guide/m{n:02d}-book.html">Mission book and patch</a><a href="guide/m{n:02d}.html">Grown-up build guide</a>'
                  if n in books else "<span>Mission book: still being written. The parts list here is final enough to order from.</span>")
        cards.append(f"""<details class="box" id="box-{n}"><summary>
<span class="badge-n" style="background:{e(m['color'])}">{n}</span>
<span class="sum-t"><h3>{e(m['name'])}</h3><span>{e(first_sentence(m['page']['build']))}</span></span>
<span class="sum-r"><b>{usd(cost[n], False)}</b><span class="ahead">{ahead(box_lead(rows, stores))}</span><span class="prep">{e(prep_time(m).removesuffix(" (estimate)"))} of prep</span></span></summary>
<div class="box-body"><p class="pitch">{e(m['page']['pitch'])}</p>
<div class="facts">{''.join(f'<span class="fact">{e(f)}</span>' for f in facts)}</div>
<p class="prep-what"><b>Grown-up prep, {e(prep_time(m))}:</b> {e(m['prep']['what'])}</p>
{order_table(rows, stores)}{extra}
<div class="printlist"><b>Print:</b> {prints}</div></div></details>""")

    allrows = [(m["mission"], r) for m, rows in boxes for r in rows]
    generic_rows = [r for _, r in allrows if r.get("kind") == "part" and r.get("generic")]
    generic = sum(r["price"] for r in generic_rows)
    ext = [(n, r) for n, r in allrows if r.get("buy_with") == 1]
    rak_ship = sum(r["price"] for _, r in allrows if r.get("kind") == "shipping" and r["store"] == "rak")
    outpost = sum(cost[n] for n in (7, 8, 9) if n in cost)
    opts = [r for _, r in allrows if r.get("kind") == "optional"]
    save = [
        ("Use what you already have", usd(generic, False),
         "of the year is odds and ends any store sells: " + ", ".join(r["name"].lower() for r in generic_rows)
         + ". Some of it is probably in the garage already, and the rest is cheapest wherever you usually shop."),
        ("Buy the little things early", f"{len(ext)} cables",
         f"The short USB cables for boxes {', '.join(str(n) for n, _ in ext[:-1])} and {ext[-1][0]} cost "
         f"{usd(ext[0][1]['price'])} each, but several times that to ship on their own, so Box 1's PiShop order already "
         "includes them." if len(ext) > 1 else ""),
        ("Cheaper, or sooner", usd(rak_ship, False),
         "is what RAK charges to ship its radio parts from China over the year, tariffs included, in 15–21 days. Rokland "
         "sells many of the same parts from the US with free shipping, at higher prices per part: for Box 5 it comes to "
         "under a dollar more, delivered in days. Check both for the box you're ordering."),
        ("Spread the big boxes", usd(cost[1] + outpost, False),
         f"is Box 1 plus the three outpost boxes (7–9). Nothing says one box a month: give a big one two months, "
         "or order its slow parts while you pack the box before."),
        ("Optional means optional", f"{len(opts)} extras",
         "Weather-station upgrades, a pocket radio for another family member, a speaker you already own: each box lists "
         "them separately, so the box itself never needs them."),
    ]
    save_html = "".join(f'<div class="card"><h3>{e(t)}</h3><span class="big">{e(b)}</span><p>{e(x)}</p></div>' for t, b, x in save if x)

    feats = {}
    for f in features.values():
        feats.setdefault(f["mission"], []).append(f)
    ready_feats = lambda n: sum(f.get("status") != "planned" for f in feats.get(n, []))
    with_code = [n for n in sorted(feats) if ready_feats(n)]
    parts_only = [m["mission"] for m, _ in boxes if m["mission"] not in books]
    status = " ".join(
        [f"Box {n} is ready to build: parts, mission book, and {ready_feats(n)} of its {len(feats.get(n, []))} software features."
         for n in sorted(books)]
        + ([f"Boxes {parts_only[0]}–{parts_only[-1]} have their parts lists; their software and mission books are still being "
            "written, so order each box once its software is ready."] if parts_only else []))
    tests = "".join(f'<li><b>{e(r["name"])}</b> <span class="model">(box {n}): {e(r.get("note") or r.get("job") or "")}</span></li>'
                    for n, r in allrows if r.get("price_status") == "test" and r.get("kind") == "part")
    planned = "".join(f'<li>Box {n}, {e(by_n[n]["name"])}: <span class="model">{sum(f.get("status") == "planned" for f in fs)} '
                      f'of {len(fs)} feature{"s" if len(fs) != 1 else ""} to write</span></li>'
                      for n, fs in sorted(feats.items()) if n in by_n and any(f.get("status") == "planned" for f in fs))
    ready = sorted(books)
    books_txt = (f"Box {', '.join(str(n) for n in ready)} has its mission book ready to print; the other boxes' books are still being written."
                 if ready else "The mission books are still being written.")

    tpl = (ROOT / "site/templates/crate.html").read_text()
    for k, v in {"STATUS": e(status), "YEAR": crates, "TILES": tiles, "PREP": str(prep_average(missions)), "BOXES": "".join(cards), "DISCLAIMER": disclaimer_html(), "SAVE": save_html, "TESTS": tests,
                 "PLANNED": planned or "<li>None right now.</li>", "BOOKS": e(books_txt), "SHIP": usd(ship, False)}.items():
        tpl = tpl.replace(f"<!--{k}-->", v)
    return tpl

# Review mode ("Review mode" in the opencrates.github.io README): every page carries this small loader. It does
# nothing unless someone opened a page with ?edit, which turns review mode on in that browser; only then does it
# load the hub's review.js, which lets the owner queue notes on words or blocks and file them as one GitHub issue.
# It tells review.js which kit file a page's words come from, so fixes land in kit/ and never in site/dist.
REVIEW_JS = "https://opencrates.org/review.js"
REVIEW_REPO = "opencrates/skywave"
REVIEW_IDS = [["^box-(\\d+)$", "kit/parts.yaml, box $1 (its mission words: kit/missions/$01-*.yaml)"],
              ["^m(\\d+)-s(\\d+)$", "kit/missions/$1-*.yaml, guide step $2"]]
REVIEW_LOADER = ('<script>(function(){try{var q=new URLSearchParams(location.search),k="oc-review";'
                 'if(q.has("edit")){if(/^(off|0|false|no)$/i.test(q.get("edit")))localStorage.removeItem(k);'
                 'else localStorage.setItem(k,"1")}'
                 'if(localStorage.getItem(k)!=="1")return;var c=CONFIG,s=document.createElement("script");'
                 's.src=c.src;s.dataset.ocReview="";s.dataset.repo=c.repo;s.dataset.kit=c.kit;s.dataset.kitIds=c.ids;'
                 'document.head.appendChild(s)}catch(e){}})()</script>')


def review_source(rel: str) -> str:
    """Where the words on a generated page come from, for review notes."""
    m = re.fullmatch(r"guide/m(\d\d)(-book)?\.html", rel)
    if m:
        found = sorted(KIT.glob(f"missions/{m[1]}-*.yaml"))
        return (found[0].relative_to(ROOT).as_posix() if found else "kit/missions/") + (", levels (its parts list: kit/parts.yaml)" if m[2] else ", guide")
    return {"index.html": "kit/missions/ and kit/features.yaml; page words in site/templates/kid.html",
            "crate.html": "kit/parts.yaml; page words in site/templates/crate.html",
            "guide/index.html": "kit/missions/; page words in tools/build_site.py"}.get(rel, "kit/")


def with_review_loader(rel: str, page: str) -> str:
    """The page with the review-mode loader just before its last </body> (or </html>)."""
    cfg = json.dumps({"src": REVIEW_JS, "repo": REVIEW_REPO, "kit": review_source(rel), "ids": json.dumps(REVIEW_IDS)})
    tag = REVIEW_LOADER.replace("CONFIG", cfg.replace("<", "\\u003c"))
    for end in ("</body>", "</html>"):
        head, sep, tail = page.rpartition(end)
        if sep:
            return head + tag + sep + tail
    return page + tag


GENERATED = {".nojekyll", "index.html", "crate.html", "guide"}
IGNORED = {".DS_Store", "Thumbs.db"}                     # left by the computer's file browser; safe to remove


def build(out: Path) -> None:
    """Write the whole site into `out`, removing what an earlier build left (a withdrawn guide page)."""
    if out.exists():
        def ours(p: Path) -> bool:
            rel = p.relative_to(out)
            if p.name in IGNORED or p.is_dir():
                return True
            return str(rel) in (".nojekyll", "index.html", "crate.html") or (rel.parts[0] == "guide" and len(rel.parts) == 2 and p.suffix == ".html")
        unexpected = sorted(str(p.relative_to(out)) for p in out.rglob("*") if not ours(p))
        if unexpected:
            raise SystemExit(f"{out} has files this script didn't make ({', '.join(unexpected)}); not wiping it")
    # make every page first: a broken kit raises here and leaves the old site alone
    parts, features, missions = load()
    version = kit_version()
    books = {m["mission"] for m in missions if m.get("guide", {}).get("steps") and m.get("levels")}
    pages = {"index.html": kid_page(missions, parts), "crate.html": crate_page(parts, features, missions, books=books),
             "guide/index.html": guide_index(missions, version), ".nojekyll": ""}
    for m in missions:
        if m.get("guide", {}).get("steps"):
            pages[f"guide/m{m['mission']:02d}.html"] = mission_page(m, parts, features, version)
            if m.get("levels"):
                pages[f"guide/m{m['mission']:02d}-book.html"] = book_page(m, parts, missions)
    pages = {rel: with_theme(text) if rel.endswith(".html") else text for rel, text in pages.items()}
    if out.exists():
        shutil.rmtree(out)
    (out / "guide").mkdir(parents=True)
    for rel, text in pages.items():
        (out / rel).write_text(with_review_loader(rel, text) if rel.endswith(".html") else text)


def main():
    import sys
    build(DIST)
    print("built", sorted(str(p.relative_to(DIST)) for p in DIST.rglob("*.html")))


if __name__ == "__main__":
    main()
