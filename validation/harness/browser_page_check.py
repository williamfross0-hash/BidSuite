"""Opens one page of every kind a signed-in estimator can reach, read-only, at several window widths. Reports pages that do not
answer 200, script errors, and pages wider than the window. Usage: BSV_RUN=1228e python browser_page_check.py [bid number] [widths]"""
import re, sys
from playwright.sync_api import sync_playwright
from company import *
from bs4 import BeautifulSoup
import warnings; warnings.filterwarnings("ignore")
widths = [int(w) for w in (sys.argv[2] if len(sys.argv) > 2 else "1440,1024,800,572").split(",")]
e = refresh()["two_a"]; start = "/"
shape = lambda u: re.sub(r"\d+", "N", re.sub(r"[A-Z]{2,5}-\d+", "ITEM", re.sub(r"[0-9a-f]{8}-[0-9a-f-]{27}", "B", u.split("?")[0])))
want = sys.argv[1] if len(sys.argv) > 1 else "SAMPLE-M2-2e"
home = BeautifulSoup(e.h.get(BASE + "/", verify=False).text, "html.parser")
seen, queue, pages, bad = {}, ["/"], [], []
import subprocess
bid = subprocess.run(["psql", "-h", "127.0.0.1", "-p", "5544", "-U", "postgres", "bidsuite", "-tAc", f"select bid_id from bid where bid_no='{want}'"], capture_output=True, text=True).stdout.strip()
queue.append(f"/bids/{bid}/")
while queue:
    u = queue.pop(0)
    r = e.h.get(BASE + u, verify=False)
    if r.status_code != 200: bad.append((r.status_code, u)); continue
    if "html" not in r.headers.get("content-type", ""): continue
    pages.append(u)
    for a in BeautifulSoup(r.text, "html.parser").find_all("a", href=True):
        from urllib.parse import urljoin, urlparse
        x = urlparse(urljoin(BASE + u, a["href"])); p = x.path + ("?" + x.query if x.query else "")
        if not (BASE.endswith(x.netloc)) or re.search(r"logout|sign-?out|export|download|/static/|workbook|raw-data", p): continue
        if "/bids/" in p and re.search(r"[0-9a-f]{8}-[0-9a-f-]{27}", p) and bid not in p: continue
        if shape(p) in seen: continue
        seen[shape(p)] = p; queue.append(p)
print(len(pages), "kinds of page answered 200; others:", bad)
total = 0
with sync_playwright() as pw:
    br = pw.chromium.launch(executable_path="/opt/pw-browsers/chromium-1243/chrome-linux64/chrome", args=["--no-sandbox"])
    for w in widths:
        ctx = br.new_context(ignore_https_errors=True, viewport={"width": w, "height": 860}); page = ctx.new_page(); errs = []
        page.on("pageerror", lambda x: errs.append(str(x)[:160])); page.on("console", lambda m: errs.append(m.text[:160]) if m.type == "error" else None)
        ctx.add_cookies([{"name": c.name, "value": c.value, "domain": "localhost", "path": "/", "secure": True} for c in e.h.cookies])
        wide = []
        for u in pages:
            errs.clear(); page.goto(BASE + u, wait_until="load"); 
            over = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
            if over > 1: wide.append((over, u.replace(bid, "B")))
            if errs: print("SCRIPT", w, u, errs[:2])
        total += len(wide); print(w, "px:", len(wide), "pages wider than the window", sorted(wide, reverse=True)[:30]); ctx.close()
    br.close()
print("PASS" if not bad and not total else "CHECK")
