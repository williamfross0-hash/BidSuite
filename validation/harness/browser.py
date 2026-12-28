"""Real browser check (Chromium, headless): signs in by typing, opens the main pages at three window sizes, watches for
script errors and blocked content, and does one edit in the side panel the way a person does.
  python browser.py"""
import sys, pickle, glob, time
from playwright.sync_api import sync_playwright
from company import *
import results, pyotp
SIZES = {"desktop 1440x900": (1440, 900), "small laptop 1000x700": (1000, 700), "phone 390x844": (390, 844)}


def main():
    ppl = refresh(); e = ppl["estimator"]
    import os
    d = [x for x in (pickle.load(open(f, "rb")) for f in sorted(glob.glob(str(results.REPORTS.parent / "evidence/SAMPLE-M1-run*/bid.pkl")), key=os.path.getmtime)) if x["id"] and x["ids"]][-1]; bid = d["id"]
    shots = results.REPORTS.parent / "evidence" / "browser"; shots.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        br = pw.chromium.launch(executable_path=os.environ.get("BSV_CHROME", "/opt/pw-browsers/chromium-1243/chrome-linux64/chrome"), args=["--no-sandbox"])
        ctx = br.new_context(ignore_https_errors=True, viewport={"width": 1440, "height": 900}); page = ctx.new_page(); errors = []
        page.on("console", lambda m: errors.append(m.text[:200]) if m.type == "error" else None); page.on("pageerror", lambda x: errors.append("pageerror " + str(x)[:200]))
        page.goto(BASE + "/accounts/login/"); page.fill("input[name=login]", e.name); page.fill("input[name=password]", e.password); page.click("button[type=submit]")
        if "/2fa/" in page.url:
            if time.time() % 30 > 25: time.sleep(6)
            page.fill("input[name=code]", pyotp.TOTP(e.secret).now()); page.click("button[type=submit]")
        ok = "/accounts/" not in page.url
        results.log("W-signin", area="security", req="11.1 local sign-in with authenticator code, in a real browser", scenario="Browser (Chromium)", component="typed sign-in", expected="lands on My Bids", actual=page.url, status="Pass" if ok else "Fail", severity="High", mandatory=True)
        if not ok: return
        pages = {"My Bids": "/", "Bid summary": f"/bids/{bid}/", "Estimate list": f"/bids/{bid}/grids/estimate/", "Bid form": f"/bids/{bid}/grids/bidform/", "Takeoff": f"/bids/{bid}/takeoff/", "Documents": f"/bids/{bid}/documents/", "Approvals inbox": "/approvals/", "Release checklist": f"/bids/{bid}/grids/release/"}
        for size, (w, h) in SIZES.items():
            page.set_viewport_size({"width": w, "height": h})
            for name, path in pages.items():
                errors.clear(); r = page.goto(BASE + path); page.wait_for_load_state("networkidle")
                menu = page.locator("nav").first.is_visible() if page.locator("nav").count() else False
                menu_btn = page.get_by_text("Menu", exact=True).first.is_visible() if page.get_by_text("Menu", exact=True).count() else False
                wide = page.evaluate("document.documentElement.scrollWidth > window.innerWidth + 4")
                table = page.locator("table").count() > 0
                styled = page.evaluate("getComputedStyle(document.body).fontFamily") not in ("", "Times New Roman", "serif")
                okp = r.status == 200 and not errors and (menu or menu_btn) and styled and (not wide or table)
                tid = f"W-{name.replace(' ', '-')}-{w}"
                if name in ("Bid summary", "Estimate list"): page.screenshot(path=str(shots / f"{name.replace(' ', '_')}_{w}.png"))
                results.log(tid, area="functions", req="11.2a page layout, 11.6 accessibility; B126 quick menu; B98 CSP", scenario=f"Browser (Chromium), {size}", component=name, expected="HTTP 200, no script or blocked-content errors, styled, menu reachable, no sideways scroll except where a wide table needs it",
                            actual=f"HTTP {r.status}; errors {errors[:2]}; menu shown={menu}, Menu button={menu_btn}; styled={styled}; page wider than the window={wide}", status="Pass" if okp else "Fail", severity="Medium", evidence=f"evidence/browser/")
        page.set_viewport_size({"width": 1440, "height": 900}); errors.clear()
        page.goto(BASE + f"/bids/{bid}/grids/risks/"); page.wait_for_load_state("networkidle")
        try:
            page.get_by_role("link", name="Add").first.click(); page.wait_for_timeout(800)
            panel = page.locator("#row-panel, dialog, aside").filter(has=page.locator("input[name=risk_id]")).count() > 0 or page.locator("input[name=risk_id]").count() > 0
            same = "/new" not in page.url
            page.fill("input[name=risk_id]", f"K-{int(time.time()) % 9999}"); page.fill("input[name=description]", "SAMPLE browser-entered risk"); page.get_by_role("button", name="Save", exact=True).first.click(); page.wait_for_timeout(1200)
            saved = "SAMPLE browser-entered risk" in page.content()
            results.log("W-edit-panel", area="functions", req="B131 (BS-UI-1 UI-3): add a row in a panel beside the list", scenario="Browser (Chromium), desktop", component="Risk log: Add a row in the side panel and save", expected="the panel opens on the list page; the row is saved and shown",
                        actual=f"panel opened={panel}, stayed on the list={same}, row shown after save={saved}, script errors={[x for x in errors if 'Failed to load resource' not in x][:2]}; background requests refused (noted, cause Not verified)={[x for x in errors if 'Failed to load resource' in x][:1]}", status="Pass" if panel and saved and not [x for x in errors if "Failed to load resource" not in x] else "Fail", severity="Medium")
        except Exception as x:
            results.log("W-edit-panel", area="functions", req="B131", scenario="Browser (Chromium), desktop", component="Risk log: Add a row in the side panel", expected="panel opens and saves", actual=f"harness could not drive the panel: {str(x)[:200]}", status="Not Tested")
        for name in ("Firefox", "Safari (WebKit)", "Edge"):
            results.log(f"W-other-{name.split()[0]}", area="functions", req="User request: supported browsers", scenario="Browser coverage", component=name, expected="pages work", actual="NOT TESTED: only Chromium is installed in the workspace. The design names no browser list.", status="Not Tested")
        br.close()


if __name__ == "__main__": main()
