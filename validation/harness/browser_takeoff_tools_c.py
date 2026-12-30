import sys, subprocess
sys.path.insert(0, '/home/claude/bidsuite/validation/harness')
from playwright.sync_api import sync_playwright
from company import *
ppl = refresh(); e = ppl["two_a"]
q = lambda s: subprocess.run(["psql","-h","127.0.0.1","-p","5544","-U","postgres","bidsuite","-tAc",s],capture_output=True,text=True).stdout.strip()
q("delete from takeoff_viewer_choice")  # start with no saved viewer choices (T11 keeps them per person)
bid = q("select bid_id from bid where bid_no='SAMPLE-X1-2e'"); new = q(f"select replaced_by_id from takeoff_sheet where bid_id='{bid}' and replaced_by_id is not null limit 1")
other = q(f"select id from takeoff_sheet where bid_id='{bid}' and replaced_by_id is null and id <> {new} and id not in (select replaced_by_id from takeoff_sheet where replaced_by_id is not null) limit 1")
ok = []
def check(name, cond, got=""): ok.append(bool(cond)); print(("PASS " if cond else "FAIL ") + name, "|", str(got)[:200])
PIX = """(id) => { const c = document.getElementById(id), d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let red = 0, blue = 0, black = 0;
  for (let o = 0; o < d.length; o += 4) { if (d[o] > 180 && d[o+1] < 90 && d[o+2] < 90) red++; else if (d[o+2] > 180 && d[o] < 90) blue++; else if (d[o] < 60 && d[o+1] < 60 && d[o+2] < 60) black++; } return [red, blue, black]; }"""
with sync_playwright() as pw:
    br = pw.chromium.launch(executable_path="/opt/pw-browsers/chromium-1243/chrome-linux64/chrome", args=["--no-sandbox"])
    for w, h in ((1440, 900), (1000, 800), (390, 800)):
        ctx = br.new_context(ignore_https_errors=True, viewport={"width": w, "height": h}); page = ctx.new_page(); errs = []
        page.on("console", lambda m: errs.append(m.text[:160]) if m.type == "error" else None); page.on("pageerror", lambda x: errs.append("pageerror " + str(x)[:200]))
        e.get("/"); ctx.add_cookies([{"name": c.name, "value": c.value, "domain": "localhost", "path": "/", "secure": True} for c in e.h.cookies])
        page.goto(BASE + f"/bids/{bid}/takeoff/sheets/{new}/"); page.wait_for_load_state("networkidle"); page.wait_for_timeout(900)
        def shown():
            for _ in range(80):
                if page.evaluate("document.getElementById('overlay').dataset.earlier") == "shown": return
                page.wait_for_timeout(250)
        if w == 1440:
            check("the earlier revision is offered on a revised sheet", page.locator("#overlay-earlier").count() == 1)
            b0 = page.evaluate(PIX, "sheet"); check("before: the sheet is in its own colours", b0[1] == 0 and b0[2] > 0, b0)
            page.check("#overlay-earlier"); shown()
            a = page.evaluate(PIX, "sheet"); o = page.evaluate(PIX, "earlier")
            check("this sheet is drawn in blue", a[1] > 0 and a[2] == 0, a); check("the earlier revision is drawn in red on top of it", o[0] > 0 and o[2] == 0 and page.locator("#earlier").is_visible(), o)
            page.screenshot(path="/tmp/shots_after/v4_overlay.png")
            page.click("#zoom-in"); shown()
            s = page.evaluate("[document.getElementById('sheet').width, document.getElementById('earlier').width]"); check("both zoom together", abs(s[0] - s[1]) <= max(2, s[0] * 0.02), s)
            page.uncheck("#overlay-earlier"); page.wait_for_timeout(1500); b1 = page.evaluate(PIX, "sheet"); check("unticking puts the sheet back in its own colours", b1[1] == 0 and b1[2] > 0 and not page.locator("#earlier").is_visible(), b1)
            page.goto(BASE + f"/bids/{bid}/takeoff/sheets/{other}/"); page.wait_for_load_state("networkidle"); check("a sheet with no earlier revision does not offer it", page.locator("#overlay-earlier").count() == 0)
        else:
            st = page.locator("#stage").bounding_box(); over = page.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth + 1")
            check(f"at {w} px wide the page does not scroll sideways and the drawing is shown", not over and st["width"] > 250, (st["width"], over))
            page.click('[data-tool="Count"]'); page.evaluate("document.getElementById('stage').scrollIntoView({block: 'end'})"); bx = page.locator("#stage").bounding_box()
            page.mouse.click(bx["x"] + bx["width"] / 2, bx["y"] + bx["height"] / 2); check(f"at {w} px a count click registers", "1 EA" in page.inner_text("#readout"), page.inner_text("#readout")); page.screenshot(path=f"/tmp/shots_after/v4_{w}.png")
        if w == 1440:   # Full view: the drawing area is most of the window, and the choice is remembered
            page.goto(BASE + f"/bids/{bid}/takeoff/sheets/{new}/"); page.wait_for_load_state("networkidle"); page.wait_for_timeout(900)
            area = lambda: (lambda b: b["width"] * b["height"] / (w * h))(page.locator("#stage").bounding_box())
            full = area(); check("the page opens in Full view and the drawing area is over half the window", page.get_attribute("#overlay", "data-full") == "on" and full > 0.5, round(full, 2))
            page.click("#details-toggle"); page.wait_for_timeout(700); wide = area(); check("Hide details gives the drawing three quarters of the window or more", wide >= 0.75 and not page.locator("#panel").is_visible(), round(wide, 2))
            sb = page.locator("#stage").bounding_box(); ob = page.locator("#overlay").bounding_box(); check("Fit shows the whole sheet inside the drawing area", ob["width"] <= sb["width"] + 1 and ob["height"] <= sb["height"] + 1, (ob["width"], ob["height"], sb["width"], sb["height"]))
            page.click('[data-tool="Count"]'); page.mouse.click(sb["x"] + ob["width"] / 2, sb["y"] + ob["height"] / 2); check("a count click registers in Full view", "1 EA" in page.inner_text("#readout")); page.click("#clear")
            page.click("#full-view"); page.wait_for_timeout(700); small = area(); check("Exit full view brings the page back", page.get_attribute("#overlay", "data-full") == "off" and small < full and page.locator("#sheet-lines").is_visible(), round(small, 2))
            page.reload(); page.wait_for_load_state("networkidle"); page.wait_for_timeout(700); check("the choice is remembered", page.get_attribute("#overlay", "data-full") == "off")
            page.click("#full-view"); page.wait_for_timeout(500); page.click("#lists-link"); page.wait_for_timeout(700); check("Lists leaves Full view and shows the lines", page.get_attribute("#overlay", "data-full") == "off" and page.locator("#sheet-lines").is_visible())
            page.screenshot(path="/tmp/shots_after/v7_full.png")
        check(f"no script errors at {w}", not [x for x in errs if "Failed to load resource" not in x], errs[:3]); ctx.close()
    br.close()
print(sum(ok), "of", len(ok), "passed")
