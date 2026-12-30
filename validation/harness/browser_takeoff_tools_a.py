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
    # Ruler: 180 points = 10 LF, nothing saved
    n = lines(); page.click('[data-tool="Ruler"]'); click(100, 300); click(280, 300)
    check("Ruler reads 10.00 LF and saves nothing", near(t("readout").split("total:")[1], 10, "LF") and "not saved" in t("readout") and lines() == n, t("readout"))
    # Length with a closed loop (perimeter): 90 x 90 point square = 4 x 5 ft = 20 LF
    page.click('[data-tool="Length"]'); [click(*p) for p in ((100, 300), (190, 300), (190, 390), (100, 390))]
    check("Close the loop is offered after 3 points", page.locator("#close-loop").is_enabled()); page.click("#close-loop")
    check("perimeter readout 20.00 LF", near(t("readout").split("total:")[1], 20, "LF"), t("readout"))
    page.fill("#description", "SAMPLE perimeter"); page.click("#finish"); page.wait_for_timeout(900)
    check("perimeter saved as 20 LF", near(t("message"), 20, "LF") and lines() == n + 1, t("message"))
    # Length with drops and risers: 180 points = 10 LF + 4 x 9.5 = 48 LF
    page.click('[data-tool="Length"]'); click(100, 420); click(280, 420); page.fill("#vertical-count", "4"); page.fill("#vertical-each", "9.5")
    check("readout shows the drops", near(t("readout").split("total:")[1], 48, "LF"), t("readout"))
    page.fill("#description", "SAMPLE pipe with drops"); page.click("#finish"); page.wait_for_timeout(900)
    check("length with drops saved as 48 LF", near(t("message"), 48, "LF"), t("message"))
    page.click('[data-tool="Length"]'); click(100, 440); click(280, 440); page.fill("#vertical-count", "2.5"); page.click("#finish"); page.wait_for_timeout(700)
    check("a wrong drop count is refused with the reason", "Not saved" in t("message") and "whole number" in t("message"), t("message"))
    page.fill("#vertical-count", ""); page.fill("#vertical-each", ""); page.click("#clear")
    # Rectangle area: 180 x 90 points = 10 x 5 ft = 50 SF
    page.click('[data-tool="Area"]'); page.check("#rect"); click(300, 300); click(480, 390)
    check("rectangle readout 50.00 SF", near(t("readout"), 50, "SF"), t("readout"))
    page.fill("#description", "SAMPLE rectangle"); page.click("#finish"); page.wait_for_timeout(900)
    check("rectangle saved as 50 SF", near(t("message"), 50, "SF"), t("message")); page.uncheck("#rect")
    # Markups
    m0 = marks(); n2 = lines()
    page.click('[data-tool="Note"]'); click(500, 150)
    check("a note with no text asks for the text", "Type the note" in t("message") and marks() == m0, t("message"))
    page.fill("#markup-text", "SAMPLE verify valve size"); click(500, 150); page.wait_for_timeout(700)
    for kind, a, b in (("Arrow", (520, 200), (600, 240)), ("Cloud", (300, 440), (480, 520)), ("Highlight", (100, 460), (260, 520)), ("Dimension", (300, 550), (480, 550))):
        page.click(f'[data-tool="{kind}"]'); page.fill("#markup-text", f"SAMPLE {kind.lower()}"); click(*a); click(*b); page.wait_for_timeout(700); print("   ", kind, t("message"))
    check("five markups saved and listed", marks() == m0 + 5, marks())
    check("markups made no takeoff line", lines() == n2, lines())
    check("markups are drawn", page.locator("#overlay g.markup").count() >= 5, page.locator("#overlay g.markup").count())
    check("the dimension shows 10.00 LF", near(page.text_content("#overlay"), 10, "LF"), "")
    page.uncheck("#show-markups"); check("Show markups hides them", page.locator("#overlay g.markup").count() == 0); page.check("#show-markups")
    load(); check("markups are still there after a reload", marks() == m0 + 5 and page.locator("#overlay g.markup").count() >= 5, marks())
    page.screenshot(path="/tmp/shots_after/v_tools.png")
    page.click("#lists-link"); page.wait_for_timeout(600); page.locator(".remove-markup").first.click(); page.wait_for_timeout(700)
    check("Remove takes one markup off", marks() == m0 + 4 and "removed" in t("message").lower(), t("message"))
    # Move the sheet
    page.click("#zoom-in"); page.click("#zoom-in"); page.wait_for_timeout(600); page.click('[data-tool="Move"]'); page.evaluate("document.getElementById('stage').scrollIntoView({block: 'end'})")
    s0 = page.evaluate("[stage.scrollLeft, stage.scrollTop]".replace("stage", "document.getElementById('stage')"))
    page.evaluate("document.getElementById('stage').scrollIntoView({block: 'end'})"); bx = page.locator("#stage").bounding_box(); page.mouse.move(bx["x"] + 400, bx["y"] + 200); page.mouse.down(); page.mouse.move(bx["x"] + 250, bx["y"] + 120, steps=5); page.mouse.up()
    s1 = page.evaluate("[document.getElementById('stage').scrollLeft, document.getElementById('stage').scrollTop]")
    check("dragging with Move the sheet scrolls the drawing", s1[0] > s0[0] or s1[1] > s0[1], (s0, s1))
    check("Move adds no point and saves nothing", lines() == n2)
    page.click("#finish"); check("Save under a look-only tool explains itself", "nothing to save" in t("message"), t("message"))
    page.emulate_media(media="print"); vis = page.evaluate("[...document.querySelectorAll('#bar, #palette, #panel, #quick-menu, #sheet-lines')].filter(e => e.offsetParent !== null).length")
    check("print view shows only the sheet", vis == 0 and page.locator("#stage").is_visible(), vis); page.pdf(path="/tmp/shots_after/sheet_print.pdf", landscape=True); page.emulate_media(media="screen")
    check("no script errors", not [x for x in errs if "Failed to load resource" not in x], errs[:3]); br.close()
print(sum(ok), "of", len(ok), "passed")
