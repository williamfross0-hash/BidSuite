import sys, os, subprocess, json
sys.path.insert(0, '/home/claude/bidsuite/validation/harness')
from playwright.sync_api import sync_playwright
from company import *
ppl = refresh(); e = ppl["two_a"]
q = lambda s: subprocess.run(["psql","-h","127.0.0.1","-p","5544","-U","postgres","bidsuite","-tAc",s],capture_output=True,text=True).stdout.strip()
q("delete from takeoff_viewer_choice")  # start with no saved viewer choices (T11 keeps them per person)
bid = q("select bid_id from bid where bid_no='SAMPLE-M2-2e'"); sheet = q(f"select id from takeoff_sheet where bid_id='{bid}' order by id limit 1")
U = BASE + f"/bids/{bid}/takeoff/sheets/{sheet}/"; ok = []
def check(name, cond, got=""): ok.append(bool(cond)); print(("PASS " if cond else "FAIL ") + name, "|", str(got)[:150])
with sync_playwright() as pw:
    br = pw.chromium.launch(executable_path="/opt/pw-browsers/chromium-1243/chrome-linux64/chrome", args=["--no-sandbox"])
    ctx = br.new_context(ignore_https_errors=True, viewport={"width": 1440, "height": 900}); page = ctx.new_page(); errs = []
    page.on("console", lambda m: errs.append(m.text[:160]) if m.type == "error" else None); page.on("pageerror", lambda x: errs.append("pageerror " + str(x)[:200]))
    e.get("/"); ctx.add_cookies([{"name": c.name, "value": c.value, "domain": "localhost", "path": "/", "secure": True} for c in e.h.cookies])
    def load():   # Full view is the default; zoom in so one screen pixel is a small part of a measurement
        page.goto(U); page.wait_for_load_state("networkidle"); page.wait_for_timeout(700)
        while float(page.get_attribute("#overlay", "data-zoom")) < 1.9: page.click("#zoom-in"); page.wait_for_timeout(400)
    load(); t = lambda i: page.inner_text("#" + i)
    if page.locator("#hold-reasons").count():   # record a passing scale check: 180 points at 1/4 in = 1 ft is 10 ft
        r = page.evaluate("""async (u) => { const c = document.querySelector('[name=csrfmiddlewaretoken]').value;
            const a = await fetch(u + 'scale-check/', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-CSRFToken': c}, body: JSON.stringify({first: ['100', '100'], second: ['280', '100'], stated_scale: '1/4" = 1\\'-0"', written_value: "10'-0\\""})}); return [a.status, await a.text()]; }""", U)
        print("scale check", r); load()
    check("scaled tools open after the scale check", page.locator('[data-tool="Length"]').is_enabled())
    z = float(page.get_attribute("#overlay", "data-zoom"))
    def P(x, y):   # sheet points (from the top-left) to the screen, scrolling it into view first
        page.evaluate("([x, y]) => { const s = document.getElementById('stage'); s.scrollIntoView({block: 'end'}); s.scrollTop = Math.max(0, y - s.clientHeight / 2); s.scrollLeft = Math.max(0, x - s.clientWidth / 2); }", [x * z, y * z])
        box = page.locator("#overlay").bounding_box(); return (box["x"] + x * z, box["y"] + y * z)
    click = lambda x, y, **k: page.mouse.click(*P(x, y), **k)
    import re as _re
    def near(text, want, unit):   # the mouse lands on whole screen pixels, so a browser reading is within 0.5 % of the drawn size
        return any(abs(float(v) - want) <= want * (0.012 if unit in ("SF", "M2") else 0.005) for v in _re.findall(r"([0-9]+\.[0-9]+) " + unit, text))
    lines = lambda: int(t("line-count")); marks = lambda: int(t("markup-count"))
    msg = lambda: t("message")
    def save(desc): page.fill("#description", desc); page.click("#finish"); page.wait_for_timeout(900); return msg()
    # 1. each tool shows only its own options
    vis = lambda sel: page.locator(sel).is_visible()
    page.click('[data-tool="Count"]'); check("Count shows no length or area options", not vis("#close-loop") and not vis("#rect") and not vis("#markup-text") and not vis("#vertical") and not vis("#depth"))
    page.click('[data-tool="Length"]'); check("Length shows Close the loop, Curve, bends, drops, slope", vis("#close-loop") and vis("#curve") and vis("#bends") and vis("#vertical") and vis("#slope") and not vis("#rect"))
    page.click('[data-tool="Volume"]'); check("Volume shows Rectangle, Add deduction, Depth; no slope", vis("#rect") and vis("#deduct") and vis("#depth") and not vis("#slope"))
    page.click('[data-tool="Note"]'); check("Note shows the Text box only", vis("#markup-text") and not vis("#rect") and not vis("#close-loop"))
    st = page.locator("#stage").bounding_box(); check("the drawing starts in the top half of a 900 px screen", st["y"] <= 450, st["y"])
    # 2. Wall area: 180 points = 10 LF run x 8 ft = 80 SF
    n = lines(); page.click('[data-tool="Wall"]'); click(100, 300); click(280, 300)
    page.click("#finish"); check("Wall area with no height asks for it", "Height" in msg() and lines() == n, msg())
    page.fill("#wall-height", "8"); check("wall readout 80 SF", near(t("readout"), 80, "SF"), t("readout"))
    m = save("SAMPLE duct wrap"); check("wall area saved as 80 SF", near(m, 80, "SF") and lines() == n + 1, m)
    page.fill("#wall-height", "")
    # 3. Slope: 10 LF in plan at 6 in 12 = 11.18 LF; 50 SF at 6 in 12 = 55.90 SF
    page.click('[data-tool="Length"]'); click(100, 330); click(280, 330); page.fill("#slope-rise", "6"); page.fill("#slope-run", "12")
    check("sloped length readout 11.18 LF", near(t("readout").split("total:")[1], 11.18, "LF"), t("readout"))
    m = save("SAMPLE sloped pipe"); check("sloped length saved as 11.18 LF", near(m, 11.1803, "LF"), m)
    page.click('[data-tool="Area"]'); page.check("#rect"); click(300, 300); click(480, 390)
    m = save("SAMPLE sloped roof"); check("sloped area saved as 55.90 SF", near(m, 55.9017, "SF"), m); page.uncheck("#rect")
    page.click('[data-tool="Length"]'); click(100, 345); click(280, 345); page.fill("#slope-run", "0"); m = save("SAMPLE bad slope")
    check("a slope with a run of 0 is refused with the reason", "Not saved" in m and "run" in m, m); page.fill("#slope-rise", ""); page.fill("#slope-run", ""); page.click("#clear")
    # 4. Curve: a half circle of radius 90 points (5 ft) is pi x 5 = 15.71 LF
    page.click('[data-tool="Length"]'); click(100, 500); page.click("#curve"); click(190, 410); click(280, 500)
    check("curve readout about 15.71 LF", abs(float(t("readout").split("total:")[1].split()[0]) - 15.708) < 0.16, t("readout"))   # half a pixel on the middle click moves a half circle by up to 1 %
    page.click("#undo"); check("Undo takes the whole curve back", "–" in t("readout").split("total:")[1], t("readout"))
    click(190, 410); click(280, 500); page.click("#curve"); m = save("SAMPLE curved pipe"); import json as _j; cg = [(float(x), float(y)) for x, y in _j.loads(q(f"select geometry from takeoff_measurement where bid_id='{bid}' and description='SAMPLE curved pipe' order by id desc limit 1"))["points"]]
    (ax, ay), (bx_, by_), (cx, cy) = cg[0], cg[len(cg) // 2], cg[-1]; dd = 2 * (ax * (by_ - cy) + bx_ * (cy - ay) + cx * (ay - by_)); sq = lambda x, y: x * x + y * y
    ux = (sq(ax, ay) * (by_ - cy) + sq(bx_, by_) * (cy - ay) + sq(cx, cy) * (ay - by_)) / dd; uy = (sq(ax, ay) * (cx - bx_) + sq(bx_, by_) * (ax - cx) + sq(cx, cy) * (bx_ - ax)) / dd
    rad = [((x - ux) ** 2 + (y - uy) ** 2) ** 0.5 for x, y in cg]; path = sum(((cg[i][0] - cg[i - 1][0]) ** 2 + (cg[i][1] - cg[i - 1][1]) ** 2) ** 0.5 for i in range(1, len(cg))) / 18
    saved = float(m.split(": ")[1].split()[0]); check("every point of the curve lies on one circle", max(rad) - min(rad) < 0.01 and len(cg) > 20, (len(cg), min(rad), max(rad)))
    check("the server's length is the length of those points", abs(saved - path) < 0.0002, (saved, path)); check("curved run saved as about 15.71 LF", abs(saved - 15.708) < 0.16, m)
    # 5. A count at each bend: 4 points = 2 bends
    n = lines(); page.click('[data-tool="Length"]'); page.check("#bends"); page.fill("#bend-name", "Elbow"); [click(*p) for p in ((100, 520), (190, 520), (190, 560), (280, 560))]
    m = save("SAMPLE pipe with elbows"); check("the run and its 2 elbows are saved as two lines", lines() == n + 2 and "2.0000 EA" in m and "Elbow" in m, m); page.uncheck("#bends")
    check("the elbow line names the run", "Elbow on " in t("line-rows"), "")
    # 6. Drag a point before saving: 10 LF becomes 15 LF
    page.click('[data-tool="Length"]'); click(300, 420); click(480, 420); a = P(480, 420); b = P(570, 420)
    page.mouse.move(*a); page.mouse.down(); page.mouse.move(*b, steps=6); page.mouse.up(); page.wait_for_timeout(200)
    check("dragging the end point changes the length to 15 LF", near(t("readout").split("total:")[1], 15, "LF"), t("readout")); page.click("#clear")
    # 7. Snap: near-misses land on the ends of a saved run, and on a drawn line of the sheet
    import json as _json
    gs = [_json.loads(r)["points"] for r in q(f"select geometry from takeoff_measurement where bid_id='{bid}' and description='SAMPLE curved pipe'").splitlines()]
    d18 = lambda a, b: ((float(a[0]) - float(b[0])) ** 2 + (float(a[1]) - float(b[1])) ** 2) ** 0.5 / 18
    wants = {f"{d18(a[0], b[-1]):.2f} LF" for a in gs for b in gs}   # earlier runs left curves at nearly the same place: any saved start to any saved end
    page.click('[data-tool="Ruler"]'); x, y = P(100, 500); x2, y2 = P(280, 500); page.mouse.click(x + 4, y + 3); raw = t("readout")
    x2, y2 = P(280, 500); page.mouse.click(x2 - 4, y2 + 3); raw = t("readout").split("total:")[1]; page.click("#clear")
    page.check("#snap"); x, y = P(100, 500); page.mouse.click(x + 4, y + 3); x2, y2 = P(280, 500); page.mouse.click(x2 - 4, y2 + 3); got = t("readout").split("total:")[1]
    check("with Snap on, two near-misses land exactly on saved ends", any(w in got for w in wants) and got != raw, (sorted(wants)[:4], got, raw))
    page.uncheck("#show-taken"); page.click('[data-tool="Count"]'); page.evaluate("document.getElementById('stage').scrollIntoView({block: 'end'})")
    spot = page.evaluate("""(() => { const c = document.getElementById('sheet'), x = c.getContext('2d'), d = x.getImageData(0, 0, c.width, c.height).data;
        const dark = (i, j) => { const o = 4 * (j * c.width + i); return (d[o] + d[o + 1] + d[o + 2]) / 3 < 150; };
        for (let j = 40; j < c.height - 40; j += 3) for (let i = 40; i < c.width - 40; i++) { if (!dark(i, j)) continue;
            let clear = true; for (let a = -9; a <= -3 && clear; a++) for (let b = -9; b <= 9 && clear; b++) if (dark(i + a, j + b)) clear = false;
            if (clear) return [i, j]; } return null; })()""")
    page.evaluate("([x, y]) => { const s = document.getElementById('stage'); s.scrollTop = Math.max(0, y - s.clientHeight / 2); s.scrollLeft = Math.max(0, x - s.clientWidth / 2); }", spot)
    bx = page.locator("#overlay").bounding_box(); page.mouse.click(bx["x"] + spot[0] - 6, bx["y"] + spot[1])
    on = page.evaluate("""(() => { const h = document.querySelector('#overlay g.drawing circle'), c = document.getElementById('sheet'), x = c.getContext('2d');
        const cx = Math.floor(h.getAttribute('cx')), cy = Math.floor(h.getAttribute('cy')), d = x.getImageData(cx, cy, 1, 1).data; return [(d[0] + d[1] + d[2]) / 3 < 150, cx, cy]; })()""")
    check("with Snap on, a click on white 6 px beside a drawn line lands on the line", on[0], (spot, on)); page.uncheck("#snap"); page.check("#show-taken"); page.click("#clear")
    # 8. Rotate: the sheet turns and a saved 10 LF measurement still reads 10 LF
    w0 = page.locator("#overlay").bounding_box(); page.click("#rotate"); page.wait_for_timeout(900); w1 = page.locator("#overlay").bounding_box()
    check("Rotate turns the sheet a quarter turn", page.get_attribute("#overlay", "data-turn") == "90" and abs(w1["width"] / w1["height"] - w0["height"] / w0["width"]) < 0.02, (w0["width"], w0["height"], w1["width"], w1["height"]))
    r = page.evaluate("""(() => { const g = [...document.querySelectorAll('#overlay g.saved polyline')].at(0).getAttribute('points').split(' ').map(p => p.split(',').map(Number)); return Math.abs(g[0][0] - g[1][0]) < 1 && Math.abs(g[0][1] - g[1][1]) > 20; })()""")
    check("a saved horizontal run is drawn vertical after the turn", r)
    load(); check("the turn is remembered for this sheet", page.get_attribute("#overlay", "data-turn") == "90")
    [page.click("#rotate") or page.wait_for_timeout(500) for _ in range(3)]; check("four turns bring it back", page.get_attribute("#overlay", "data-turn") == "0"); z = float(page.get_attribute("#overlay", "data-zoom"))
    # 9. Detail scale: a detail at 1/2 in = 1 ft (24 points per foot); the sheet stays at 1/4 in
    r = page.evaluate("""async (u) => { const c = document.querySelector('[name=csrfmiddlewaretoken]').value;
        const a = await fetch(u + 'scale-check/', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-CSRFToken': c}, body: JSON.stringify({first: ['300', '100'], second: ['480', '100'], stated_scale: '1/2" = 1\\'-0"', written_value: "5'-0\\"", view: 'SAMPLE Detail 3'})}); return [a.status, await a.text()]; }""", U)
    check("a detail scale check is recorded", r[0] == 201 and "Pass" in r[1], r); load(); z = float(page.get_attribute("#overlay", "data-zoom"))
    check("the sheet's own scale is still its latest check", "1/4" in page.text_content("#last-check") and "SAMPLE Detail 3" in page.text_content("#detail-checks"), page.text_content("#last-check"))
    page.click('[data-tool="Length"]'); check("Scale used is offered", vis("#scale-used")); click(300, 200); click(480, 200)
    check("at the sheet scale 180 points read 10 LF", near(t("readout").split("total:")[1], 10, "LF"), t("readout"))
    page.select_option("#scale-used", "SAMPLE Detail 3"); check("at the detail scale they read 5.00 LF", near(t("readout").split("total:")[1], 5, "LF"), t("readout"))
    m = save("SAMPLE detail pipe"); check("saved at the detail scale as 5 LF", near(m, 5, "LF"), m); page.select_option("#scale-used", "")
    f = q(f"select formula from takeoff_detail_line where bid_id='{bid}' and description='SAMPLE detail pipe' order by id desc limit 1"); check("the line's formula names the detail scale", "SAMPLE Detail 3" in f, f)
    # 10. Measure again: the old line is superseded, the new one has a new Item ID
    old = q(f"select item_id from takeoff_detail_line where bid_id='{bid}' and description='SAMPLE detail pipe' order by id desc limit 1"); n = lines()
    page.click("#lists-link"); page.wait_for_timeout(600); page.click(f'.redo[data-item="{old}"]'); page.wait_for_timeout(900); z = float(page.get_attribute("#overlay", "data-zoom")); check("Measure again loads the old points and says what will happen", "superseded" in msg() and near(t("readout").split("total:")[1], 5, "LF"), msg()[:120])
    a = P(480, 200); b = P(570, 200); page.mouse.move(*a); page.mouse.down(); page.mouse.move(*b, steps=6); page.mouse.up()
    page.click("#finish"); page.wait_for_timeout(2500); z = float(page.get_attribute("#overlay", "data-zoom"))
    rows = q(f"select l.item_id || ':' || (s.line_id is not null) || ':' || l.raw_quantity from takeoff_detail_line l left join takeoff_superseded_line s on s.line_id = l.id where l.bid_id='{bid}' and l.description='SAMPLE detail pipe' order by l.id desc limit 2").split()[::-1]
    check("old line superseded and kept, new line 7.5 LF with a new Item ID", len(rows) == 2 and rows[0].startswith(old + ":true") and near(rows[1].split(":")[2] + " LF", 7.5, "LF") and ":false:" in rows[1] and not rows[1].startswith(old), rows)
    check("the sheet's list shows the new line, not the old one", lines() == n and old not in t("line-rows"), lines())
    check("the old shape is no longer drawn", page.locator(f'#overlay g[data-item="{old}"]').count() == 0)
    page.screenshot(path="/tmp/shots_after/v3_end.png"); check("no script errors", not [x for x in errs if "Failed to load resource" not in x], errs[:3]); br.close()
print(sum(ok), "of", len(ok), "passed")
