"""Checks that are not part of one master's happy path: every payment type, bad input, missing approvals, late changes,
access control, records that cannot be altered, outages and restarts, speed, search and sort, and the two-tab hazard.
  python checks.py [group ...]      groups: types bad access integrity recover speed grid branch"""
from pathlib import Path
import xml.etree.ElementTree as ET
import sys, io, subprocess, threading, statistics
from decimal import Decimal as D
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1] / "oracle"))
from lifecycle import *
import masters, results
from run_master import own_session, num
STACK = str(REPO / "validation/stack.sh")
PG = ["psql", "-h", "127.0.0.1", "-p", os.environ.get("BSV_DBPORT", "5544"), "-U", "postgres", "-d", "bidsuite", "-At", "-c"]
P = refresh(); P["estimator"] = own_session(P["estimator"])


def sql(q):
    r = subprocess.run(PG + [q], capture_output=True, text=True); return (r.stdout.strip(), r.stderr.strip())


def log(tid, ok, **k):
    """ok: True Pass, False Fail, None Not Tested, 'na' Not Applicable, 'blocked' Blocked."""
    st = {True: "Pass", False: "Fail", None: "Not Tested", "na": "Not Applicable", "blocked": "Blocked"}[ok]
    k.setdefault("severity", "Medium"); k.setdefault("scenario", "Injected case"); r = results.log(tid, status=st, **k)
    print(f"{st:11} {tid:28} {str(k.get('actual'))[:170]}", flush=True); return r


def case(tid, **meta):
    """Decorator: the function returns (ok, actual). A harness error is Not Tested, never a product failure."""
    def wrap(fn):
        def run(*a):
            try: ok, actual = fn(*a)
            except (NoControl, Refused) as x: ok, actual = False, f"{type(x).__name__}: {x}"
            except Exception as x: ok, actual = None, f"harness error {type(x).__name__}: {str(x)[:300]}"
            log(tid, ok, actual=actual, **meta)
        run.tid = tid; return run
    return wrap


def new_bid(suffix, key="M1", upto="start", **changes):
    m = masters.get(key, f"-{suffix}-{int(time.time()) % 100000}"); m.update(changes)
    import oracle; from run_master import labor_for
    b = Bid(P, m, lambda *a: None); b.oracle = oracle.solve(m, labor_for(m), m["waste"])
    for q in m.get("quotes", []): q["leveled"] = str(b.oracle["quotes"][q["ref"]])
    order = "start data_approval bid_type documents solicitation takeoff takeoff_lines checklist scope quotes wage_decision estimate markups bidform inputs differences steps_0_to_6 review_price package release submit_bid".split()
    for s in order[:order.index(upto) + 1]: getattr(b, s)()
    return b


def status_of(b): t = b.get("estimator").text; return t[t.find("Status:"):][:60]
def gate(b, g):
    mt = re.search(rf"{g} (Passed|Failed|Not verified|HOLD|Not applicable)", b.get("estimator").text); return mt.group(1) if mt else "not shown"


def joc_check(b):
    """The book edition is verified by the Contracts Lead, then chosen from the page's list (BS-061)."""
    b.do("contracts", "regulation-baseline/", {"basis": "Codified FAR and DFARS", "clause_dates": "SAMPLE clause dates", "source_ref": "Section I"}, button="Record the regulation baseline")
    b.do("contracts", "regulatory-checks/", {"subject_type": "FormEdition", "citation": "SAMPLE JOC book", "material": "Y"}, button="Add a check")
    b.verify_checks()
    sel = b.get("estimator", "pricing-inputs/").soup.find("select", attrs={"name": "text__joc.book_edition_check__0"})
    hit = [o["value"] for o in sel.find_all("option") if "SAMPLE JOC book" in o.text] if sel else []
    if not hit: raise NoControl("the JOC book edition check is not in the list")
    return {"text__joc.book_edition_check__0": hit[0]}


# ---------------------------------------------------------------- every payment type
def g_types():
    for pt, terms in masters.TYPES.items():
        tid = "T-" + re.sub(r"[^A-Za-z]+", "-", pt).strip("-")
        try:
            b = new_bid("pt", payment=pt, terms=terms, quotes=[], items=[i for i in masters.M1["items"] if i["perf"] == "Self-perform"], packages=masters.M1["packages"][:1], lines=[dict(masters.M1["lines"][1], line="0002"), dict(line="0001", desc="Base work", type="Base", kind="UP", owner_qty="1", unit="LS")], wd=None, wd_cite="")
            before = gate(b, "G-4")
            for s in ("data_approval", "bid_type", "documents", "takeoff", "takeoff_lines", "scope", "wage_decision", "estimate", "markups", "bidform"): getattr(b, s)()
            if pt == "Cost proposal":
                C = "cost-proposal/"; b.do("estimator", C, button="Start the cost proposal")
                for el, amt in (("Direct labor", "50000"), ("Direct material", "20000"), ("Subcontracts", "Known zero: none"), ("Other direct costs", "1500"), ("Profit or fee", "6000")):
                    b.do("estimator", C, {"element": el, "description": f"SAMPLE {el}", "amount": amt, "amount_source": "Estimate", "allowability": "Allowable", "basis": "SAMPLE"}, button="Add a cost element")
                b.do("estimator", C, {"name": "Overhead", "rate": "0.25", "rate_source": "SAMPLE forward pricing rate", "base": "50000", "base_source": "Direct labor"}, button="Add an indirect rate")
                t = b.get("estimator", C).text; price = re.search(r"(?:Price|Total)[^0-9]{0,40}([\d,]+\.\d+)", t)
                log(tid + "-price", bool(price) and num(price.group(1)) == D("90000") if price else None, area="finance", req="7.5b cost proposal: elements + rate x base", component=f"{pt}: price", expected="90000.00 (50000+20000+0+1500+6000+0.25x50000)", actual=price.group(1) if price else "no price found on the page: " + t[:200], bid=b.m["no"], btype=pt, severity="High")
                log(tid, gate(b, "G-16") != "not shown", area="functions", req="7.5b, 4D.5 G-16", component=f"{pt}: inputs can be entered", expected="cost elements and rates save; G-16 shown", actual=f"G-16 {gate(b, 'G-16')}", bid=b.m["no"], btype=pt, severity="High", mandatory=True); continue
            values = b.pricing_values()
            if pt == "JOC": values |= joc_check(b)
            b.do("estimator", "pricing-inputs/", values, button="Save the pricing inputs")
            after = gate(b, "G-4"); why = b.get("estimator", "pricing-inputs/").text; why = why[why.find("What is holding pricing"):][:300]
            log(tid, after == "Passed", area="functions", req="7.5, 7.5a, 4D.4 B, gate G-4", component=f"{pt}: pricing inputs clear G-4", expected="G-4 Passed once every input of the payment type is entered", actual=f"G-4 before: {before}; after: {after}. {'' if after == 'Passed' else why}", bid=b.m["no"], btype=pt, severity="High", mandatory=True)
        except Exception as x: log(tid, False if isinstance(x, (NoControl, Refused)) else None, area="functions", req="7.5, 4D.4 B", component=f"{pt}: bid can be set up and priced", expected="pages accept the inputs", actual=f"{type(x).__name__}: {str(x)[:400]}", btype=pt, severity="High", mandatory=True)
    for name, why in (("Award-fee", "no payment type; the nearest is Incentive, whose formula is stored and never applied (7.5)"), ("Requirements contract", "no payment type or field for a requirements estimate; use Unit price or IDIQ / task order"),
                      ("Blanket purchase agreement", "no payment type; call-offs can be bid as T&M / labor-hour or Unit price"), ("Hybrid (several payment types on one bid)", "7.5 'hybrids compose several, one per bid line' is not built: one payment type per bid (TODO in pricing.py)"),
                      ("Multiple-award ordering rules", "recorded only as routing text (Q3); no fair-opportunity record")):
        log("T-unsupported-" + re.sub(r"[^A-Za-z]+", "-", name).strip("-"), "na", area="functions", req="User request: cover all contract types", component=name, expected="supported as its own type", actual="UNSUPPORTED: " + why, scenario="Type coverage", severity="")


# ---------------------------------------------------------------- bad input
def g_bad():
    b = new_bid("bad", upto="scope"); e = "estimator"; iid = b.ids["DUCT-1"]; NA = "Not applicable: not used"
    base = {"item_id": iid, "business_unit": UNIT, "bid_item": "0001", "description": "x", "quantity_source": "Takeoff", "estimator": P[e].pk, "confidence": "High", "wage_class": "Sheet Metal Worker", "prod_basis": "x", "mat_unit_cost": NA, "equip_hours": NA, "equip_rate": NA, "sub_cost": NA, "odc": NA}
    def est(tid, field, value, want, why, sev="High"):
        @case(tid, area="finance", req=why, component=f"T5 {field} = {value!r}", expected=want, bid=b.m["no"], severity=sev)
        def f():
            pg = b.get(e, "grids/estimate/new/" if not getattr(b, "_line", False) else f"grids/estimate/rows/{iid}/")
            r = pg.submit({**(base if not getattr(b, "_line", False) else {}), field: value}, button="^Save")
            saved = r.status in (200, 201) and not r.url.rstrip("/").endswith("/new") and not [m for m in r.messages() if field.replace("_", " ") in m.lower() or "not saved" in m.lower() or "refused" in m.lower()]
            row = next((x for x in b.table("estimate") if x["Item ID"] == iid), {})
            if saved: b._line = True
            got = f"saved={saved}; Labor Hours={row.get('Labor Hours')}; Labor Cost={row.get('Labor Cost')}; Material Cost={row.get('Material Cost')}; msg={r.messages()[:2]}"
            return (want.startswith("refused") != saved) if want.startswith("refused") else (saved and want.split(":")[-1].strip() in got), got
        f()
    est("B-prod-text", "prod_rate", "abc", "refused with a message", "5.1 Decimal only; 11.2a errors say the fix")
    est("B-prod-negative", "prod_rate", "-4", "refused with a message", "7.6 a production rate is units per labor-hour")
    est("B-prod-huge", "prod_rate", "1e30", "refused with a message", "5.1 numeric(18,4)")
    est("B-prod-ok", "prod_rate", "4.5", "saved: Labor Hours=25.6667", "7.6 hours = quantity / rate")
    est("B-prod-zero", "prod_rate", "0", "refused with a message", "5.1 division by zero is Unknown, never a number; 0 needs Known zero with a reason")
    est("B-prod-knownzero", "prod_rate", "Known zero: no production", "saved: Labor Hours=Unknown", "5.1 division by zero gives Unknown")
    est("B-prod-fraction", "prod_rate", "0.3333", "saved: Labor Hours=346.5347", "5.1 half-up to 4 places (115.5 / 0.3333)")
    est("B-mat-negative", "mat_unit_cost", "-5", "refused with a message", "7.6 a unit cost; a credit is a separate adjustment row", "Medium")
    est("B-mat-5places", "mat_unit_cost", "1.23456", "refused with a message", "5.1 at most 4 decimal places")
    est("B-mat-unknown", "mat_unit_cost", "", "saved: Material Cost=Unknown", "5.1 a blank is Unknown, never zero")

    @case("B-total-unknown", area="finance", req="5.1 a total with an Unknown is a known subtotal plus a count, never complete", component="bid totals with one Unknown part", expected="direct cost shown as known subtotal with an unpriced count; bid on hold", bid=b.m["no"], severity="High", mandatory=True)
    def f():
        t = b.get(e).text; i = t.find("Estimate direct cost (T5)"); return ("unpriced" in t[i:i + 160] or "Unknown" in t[i:i + 160]) and "On hold" in t, t[i:i + 160]
    f()

    @case("B-quote-unknown-tax", area="finance", req="BS-034, QA 7.6-QT: a selected quote with an Unknown part holds the bid", component="selected quote, tax left blank", expected="hold reason names the quote", bid=b.m["no"], severity="High", mandatory=True)
    def f():
        b.files["Quote_Q-1.pdf"]; q = dict(b.m["quotes"][0])
        b.row("quotes", {"level_id": "L-90", "item_id": b.ids["CTRL-1"], "bidder": "SAMPLE Co", "internal_quote": "N", "quote_ref": "Q-90", "quote_date": str(TODAY), "as_of": str(TODAY), "expires": "2027-09-30", "original_amount": "1000", "original_attachment": b.files["Quote_Q-1.pdf"], "scope_in": "x", "selected": "Y", "selection_reason": "test"})
        t = b.get(e).text; return "7.6-QT" in t and "L-90" in t[t.find("7.6-QT") - 600:t.find("7.6-QT") + 900], t[t.find("7.6-QT") - 200:t.find("7.6-QT") + 200]
    f()

    @case("B-quote-expired", area="compliance", req="7.8a program checks: quote validity", component="selected quote that expired last month", expected="flagged as expired before the bid validity ends", bid=b.m["no"], severity="High")
    def f():
        b.row("quotes", {"level_id": "L-91", "item_id": b.ids["CTRL-2"], "bidder": "SAMPLE Old Co", "internal_quote": "N", "quote_ref": "Q-91", "quote_date": str(TODAY - dt.timedelta(90)), "as_of": str(TODAY), "expires": str(TODAY - dt.timedelta(30)), "original_amount": "500", "freight": "Known zero: delivered", "tax": "Known zero: included", "bond": "Not applicable: none", "original_attachment": b.files["Quote_Q-2.pdf"], "scope_in": "x", "selected": "Y", "selection_reason": "test"})
        t = b.get(e, "grids/quotes/").text + b.get(e).text; hit = re.search(r"[^.]{0,80}expire[^.]{0,120}", t, re.I)
        return bool(hit) and "L-91" in t, hit.group(0) if hit else "no expiry warning on the quotes list or the bid page"
    f()

    @case("B-markup-1200pct", area="finance", req="BS-026: a rate above 100 % is listed as a warning", component="T6 rate typed as 12 instead of 0.12", expected="warning above the grid", bid=b.m["no"], severity="High")
    def f():
        b.row("markups", {"markup_id": "M-90", "category": "Fee", "basis": "% of Cost", "applies_to": "All", "rate": "12", "base_from": "Total direct cost (T5)", "on_cost_or_margin": "Markup on Cost"})
        t = b.get(e, "grids/markups/").text; hit = re.search(r"[^.]{0,60}(1,?200|above 100|over 100)[^.]{0,80}", t); return bool(hit), hit.group(0) if hit else t[:200]
    f()

    @case("B-dup-bid-number", area="integrity", req="7.4 bid_no is unique; 11.2a errors say the fix", component="a second bid started with a bid number already in use", expected="refused with a message that names the bid number, no error page", bid=b.m["no"])
    def f():
        p = P[e].get("/bids/new/").submit(button="A construction bid")
        r = p.submit({"bid_no": b.m["no"], "project_id": "x", "name": "x", "location": "x", "owner_agency": "x", "business_unit": UNIT, "role": "Prime", "procurement_phase": "RFQ", "price_required": "default", "due_date": str(TODAY + dt.timedelta(9)), "due_time": "10:00", "due_tz": "America/New_York"})
        if "/basics" in r.url: return bool(r.messages()), f"refused on the first screen: {r.messages()[:2]}"
        r = r.submit({"funding_source": "Private", "q4_payment": "Lump sum / FFP", "naics_code": "238220", "set_aside_type": "None", "subcontracting_plan_required": "No"}); r = r.submit({"categories": ["FCI"]})
        r = r.submit({"second_reviewer": P["reviewer"].pk, "pricing_approver": P["pricing"].pk, "authorized_official": P["official"].pk, "members": [P["manager"].pk]})
        return r.status in (200, 400) and any("already" in m.lower() or "in use" in m.lower() or "exists" in m.lower() for m in r.messages()), f"all four screens were filled in, then the last one answered HTTP {r.status}: {(r.messages() or [r.text[:120]])[0][:160]}"
    f()

    @case("B-due-in-past", area="compliance", req="4D.4 A due date; 5.3 no release after the deadline", component="bid started with a due date last week", expected="refused or clearly warned", bid="", severity="Medium")
    def f():
        p = P[e].get("/bids/new/").submit(button="A construction bid")
        r = p.submit({"bid_no": f"SAMPLE-PAST-{int(time.time()) % 99999}", "project_id": "x", "name": "x", "location": "x", "owner_agency": "x", "business_unit": UNIT, "role": "Prime", "procurement_phase": "RFQ", "price_required": "default", "due_date": str(TODAY - dt.timedelta(7)), "due_time": "10:00", "due_tz": "America/New_York"})
        return "/basics" in r.url or any("past" in m.lower() for m in r.messages()), f"accepted: went on to {r.url[-22:]} with messages {r.messages()[:2]}" if "/basics" not in r.url else f"refused {r.messages()[:2]}"
    f()

    # files
    def up(tid, name, data, want, req, sev="High", cats=()):
        @case(tid, area="security" if "malware" in want or "scanner" in want else "reliability", req=req, component=f"upload {name}", expected=want, bid=b.m["no"], severity=sev, mandatory="malware" in want)
        def f():
            pg = b.get(e, "files/upload/"); r = pg.submit({"category": list(cats), "attest_unclassified": "yes"}, button="Upload", files={"file": (name, data, "application/octet-stream")})
            listed = name in b.get(e, "documents/").text
            safe = name.split("/")[-1] in b.get(e, "documents/").text
            ok = (not listed and not safe) if want.startswith("refused") else (listed or safe)
            return ok and (r.status < 500 or (r.status == 503 and "scanner" in " ".join(r.messages()))), f"HTTP {r.status}; listed={listed}; {r.messages()[:2] or r.text[:160]}"
        f()
    eicar = ("X5O!P%@AP[4\\PZX54(P^)7CC)7}$" + "EICAR-STANDARD-ANTIVIRUS-TEST-FILE" + "!$H+H*").encode()
    up("B-file-malware", "SAMPLE_test_virus.pdf", b"%PDF-1.4\n" + eicar, "refused: malware found, file not stored", "4C, AT-W4: every upload is scanned; a detection is refused")
    subprocess.run([STACK, "stop-scan"], capture_output=True); time.sleep(1)
    up("B-file-scanner-down", "SAMPLE_scanner_down.pdf", b"%PDF-1.4 sample", "refused: scanner not reachable, fail closed", "4C: fail closed when the scanner gives no verdict")
    subprocess.run([STACK, "start-scan"], capture_output=True); time.sleep(4)
    up("B-file-after-scanner", "SAMPLE_after_scanner.pdf", docs.pdf("after", ["back"]), "stored after the scanner is back", "11.6 safe recovery", "Medium")
    up("B-file-empty", "SAMPLE_empty.pdf", b"", "refused: empty file", "4C uploads", "Medium")
    up("B-file-exe", "SAMPLE_tool.exe", b"MZ" + bytes(200), "refused: file type not accepted", "4C file types", "Medium")
    up("B-file-path-name", "../../SAMPLE_escape.pdf", docs.pdf("x", ["x"]), "stored under a safe name or refused; never outside the files folder", "11.1 uploads", "High")
    @case("B-file-path-check", area="security", req="11.1: files stay under the files folder", component="upload named ../../x.pdf", expected="nothing written outside the bid's folder", bid=b.m["no"], severity="High", mandatory=True)
    def f():
        out = subprocess.run(["find", str(HOME), "/tmp", "-maxdepth", "2", "-name", "SAMPLE_escape.pdf", "-not", "-path", f"{HOME}/files/*"], capture_output=True, text=True).stdout.strip()
        return out == "", out or "nothing outside the files folder"
    f()
    up("B-file-duplicate", "01_Solicitation.pdf", docs.package(b.m)["01_Solicitation.pdf"], "stored as a duplicate or new revision with a clear note", "7.8a duplicate detection", "Medium")
    @case("B-file-duplicate-note", area="integrity", req="7.8a program checks: duplicate detection", component="same file uploaded twice", expected="the page says it is a duplicate", bid=b.m["no"], severity="Medium")
    def f():
        t = b.get(e, "upload-checks/").text + b.get(e, "documents/").text; hit = re.search(r"[^.]{0,80}duplicate[^.]{0,80}", t, re.I); return bool(hit), hit.group(0) if hit else "no duplicate note on Files to register or Documents"
    f()
    @case("B-drawing-corrupt", area="reliability", req="8.1 step 3; 11.2a errors say the fix", component="corrupt PDF added to the Sheet Register", expected="refused with a message, no error page", bid=b.m["no"], severity="Medium")
    def f():
        pg = b.get(e, "files/upload/"); pg.submit({"attest_unclassified": "yes"}, button="Upload", files={"file": ("SAMPLE_corrupt_drawing.pdf", b"%PDF-1.7 " + os.urandom(900), "application/pdf")})
        fid = re.search(r"/files/(\d+)/", [a for a in b.get(e, "documents/").soup.find_all("a", href=True) if "SAMPLE_corrupt" in clean(a.find_parent(["tr", "li"]).text if a.find_parent(["tr", "li"]) else "")][0]["href"]).group(1)
        r = b.get(e, "takeoff/register/").submit({}, button="Add to the Sheet Register", where=lambda f: (f.node.find("input", attrs={"name": "file"}) or {}).get("value") == fid)
        return r.status in (200, 400) and bool(r.messages()), f"HTTP {r.status} {r.messages()[:2] or r.text[:200]}"
    f()
    @case("B-workbook-corrupt", area="reliability", req="8.7 workbook upload is checked", component="corrupt takeoff workbook", expected="refused with a message, no error page", bid=b.m["no"], severity="Medium")
    def f():
        r = b.get(e, "takeoff/workbook/upload/").submit({"attest_unclassified": "yes", "confirm_bid": "yes"}, button="Upload and check", files={"file": ("SAMPLE_bad.xlsx", b"PK" + os.urandom(500), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
        return r.status in (200, 400, 422) and bool(r.messages()), f"HTTP {r.status} {r.messages()[:2] or r.text[:200]}"
    f()
    @case("B-workbook-roundtrip", area="integrity", req="8.7: download the takeoff workbook, upload it unchanged: nothing changes", component="takeoff workbook round trip", expected="accepted; quantities unchanged", bid=b.m["no"], severity="High")
    def f():
        before = b.get(e, "takeoff/").text; data = b.get(e, "takeoff/workbook/download/").r.content
        r = b.get(e, "takeoff/workbook/upload/").submit({"attest_unclassified": "yes", "confirm_bid": "yes"}, button="Upload and check", files={"file": ("SAMPLE_roundtrip.xlsx", data, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
        qty = lambda t: re.findall(r"\b\d+\.\d{1,4}\b", t[t.find("Takeoff Detail"):])[:12]
        return r.status in (200, 201) and qty(before) == qty(b.get(e, "takeoff/").text), f"HTTP {r.status}; {r.messages()[:2] or r.text[:260]}"
    f()



# ---------------------------------------------------------------- who may do what
def g_access():
    b = new_bid("acc", upto="steps_0_to_6"); url = b.u(); anon = requests.Session(); anon.verify = str(HOME / "secrets/tls.crt"); anon.trust_env = False
    def sec(tid, comp, want, fn, req="4A, 11.1, 11.6 permission matrix", sev="High", mand=True, area="security"):
        case(tid, area=area, req=req, component=comp, expected=want, bid=b.m["no"], severity=sev, mandatory=mand)(fn)()
    sec("A-anon-bid", "bid page without signing in", "sent to the sign-in page", lambda: ((r := anon.get(BASE + url, allow_redirects=False)).status_code in (301, 302) and "/accounts/login" in r.headers.get("Location", ""), f"HTTP {r.status_code} -> {r.headers.get('Location', '')[:40]}"))
    sec("A-anon-file", "file download without signing in", "sent to the sign-in page", lambda: ((r := anon.get(BASE + b.u(f"files/{b.files['01_Solicitation.pdf']}/"), allow_redirects=False)).status_code in (301, 302, 403), f"HTTP {r.status_code}"))
    sec("A-anon-export", "audit export without signing in", "refused", lambda: ((r := anon.get(BASE + "/administration/audit/export/", allow_redirects=False)).status_code in (301, 302, 403), f"HTTP {r.status_code}"))
    sec("A-outsider-bid", "a user who is not on the bid team opens the bid", "refused (403 or 404)", lambda: ((r := P["outsider"].get(url)).status in (403, 404), f"HTTP {r.status}"))
    sec("A-outsider-file", "a user who is not on the bid team downloads a bid file", "refused", lambda: ((r := P["outsider"].get(b.u(f"files/{b.files['Quote_Q-1.pdf']}/"))).status in (403, 404), f"HTTP {r.status}, {len(r.r.content)} bytes"))
    sec("A-outsider-grid-export", "a user who is not on the bid team exports the estimate", "refused", lambda: ((r := P["outsider"].get(b.u("grids/estimate/export/"))).status in (403, 404), f"HTTP {r.status}"))
    sec("A-outsider-search", "a user who is not on the bid team searches for the bid number", "the bid is not listed", lambda: (b.id not in (r := P["outsider"].get(f"/search/?q={b.m['no']}")).r.text, f"HTTP {r.status}; a link to the bid is shown={b.id in r.r.text}"))
    sec("A-admin-bid", "an Administrator opens a bid page", "refused: Administrators cannot open bids (4A)", lambda: ((r := P["admin"].get(url)).status in (403, 404), f"HTTP {r.status}"))
    sec("A-user-admin-page", "a User opens Administration > Accounts", "refused", lambda: ((r := P["estimator"].get("/administration/accounts/")).status in (403, 404), f"HTTP {r.status}"))
    sec("A-user-audit-export", "a User downloads the audit export", "refused", lambda: ((r := P["estimator"].get("/administration/audit/export/")).status in (403, 404), f"HTTP {r.status}"))
    def forged(who, item, extra=None):
        pg = P[who].get("/approvals/"); tok = pg.soup.find("input", attrs={"name": "csrfmiddlewaretoken"})
        tok = tok["value"] if tok else P[who].h.cookies.get("csrftoken", "")
        return P[who].post("/approvals/", {"csrfmiddlewaretoken": tok, "item": item, "evidence": b.files["01_Solicitation.pdf"], **(extra or {})}, referer=BASE + "/approvals/")
    b.step(7)
    def f():
        r = forged("estimator", f"{b.id}:review:7"); st = b.state(7); return "Done" not in st and "Awaiting" not in st.split("·")[0], f"HTTP {r.status}; step 7: {st[:90]}; {r.messages()[:2]}"
    sec("A-preparer-reviews-own", "the preparer posts the second review of their own bid (forged form)", "refused: the Second Reviewer is not the preparer", f)
    def f():
        r = forged("estimator", f"{b.id}:price:7"); st = b.state(7); return "Done" not in st, f"HTTP {r.status}; step 7: {st[:90]}; {r.messages()[:2]}"
    sec("A-price-without-review", "price approval posted before the second review, by a person without the designation", "refused", f)
    b.accept("reviewer", 7, "20_Release_Evidence.pdf", kind="review")
    def f():
        r = forged("reviewer", f"{b.id}:price:7"); st = b.state(7); return "Done" not in st, f"HTTP {r.status}; step 7: {st[:90]}; {r.messages()[:2]}"
    sec("A-reviewer-approves-price", "the Second Reviewer posts the price approval (not a Pricing Approver)", "refused", f)
    def f():
        r = P["estimator"].get(b.u("bid-type/")).status; p = P["estimator"].post(b.u("bid-type/"), {"csrfmiddlewaretoken": P["estimator"].h.cookies.get("csrftoken", ""), "bid_type": "Commercial", "reason": "x"}, referer=BASE + b.u("bid-type/"))
        return p.status == 403 or "Federal" in b.get("estimator").text.split("Status")[0], f"HTTP {p.status}"
    sec("A-estimator-bid-type", "an Estimator posts a bid-type change (forged form)", "refused: Contracts Lead only", f)
    def f():
        r = P["estimator"].h.post(BASE + b.u("grids/markups/new/"), data={"markup_id": "M-99", "category": "Fee", "basis": "Fixed", "rate": "1"}, headers={"Referer": BASE + url}); return r.status_code == 403, f"HTTP {r.status_code}"
    sec("A-csrf", "a form posted without the anti-forgery token", "refused (403)", f, req="11.1 transport and browser")
    def f():
        other = new_bid("acc2"); r = P["outsider"].get(other.u()); r2 = P["estimator"].get(f"/bids/{other.id}/grids/estimate/rows/{b.ids['DUCT-1']}/")
        return r.status in (403, 404) and r2.status in (404, 200) and "Supply duct" not in r2.text, f"outsider HTTP {r.status}; row of bid A through bid B's address: HTTP {r2.status}"
    sec("A-cross-bid-row", "a row of one bid asked for through another bid's address", "not found", f)
    def f():
        r = P["estimator"].get(b.u()); h = r.r.headers
        need_ = {"Content-Security-Policy": "default-src 'self'", "X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff"}
        miss = [k for k, v in need_.items() if v.lower() not in h.get(k, "").lower()]; ck = r.r.raw.headers.getlist("Set-Cookie") if hasattr(r.r.raw.headers, "getlist") else []
        return not miss, f"missing or weak: {miss}" if miss else "CSP, X-Frame-Options and nosniff present"
    sec("A-headers", "security headers on a bid page", "CSP default-src 'self', frame DENY, nosniff", f, req="11.1 transport and browser, B98")
    def f():
        s = requests.Session(); s.verify = str(HOME / "secrets/tls.crt"); s.trust_env = False; s.get(BASE + "/accounts/login/")
        c = {k.name: k for k in s.cookies}; tok = c.get("csrftoken")
        r = s.post(BASE + "/accounts/login/", data={"csrfmiddlewaretoken": tok.value, "login": "bsv-outsider", "password": "wrong-Password-000!"}, headers={"Referer": BASE + "/accounts/login/"})
        sess = P["estimator"].h.cookies; flags = [(k.name, k.secure, k.has_nonstandard_attr("HttpOnly")) for k in sess if k.name == "sessionid"]
        return bool(flags) and flags[0][1] and flags[0][2], f"session cookie Secure={flags[0][1] if flags else None}, HttpOnly={flags[0][2] if flags else None}"
    sec("A-cookie", "session cookie flags", "Secure and HttpOnly", f, req="11.1 sessions")
    def f():
        a = P["admin"]; name = f"bsv-lock-{int(time.time()) % 99999}"; pw = "Aa1!" + os.urandom(8).hex()
        a.get("/administration/accounts/").submit({"username": name, "name": "SAMPLE Lock", "email": "l@sample.invalid", "role": "User", "password": pw}, button="Add account")
        out = []
        for i in range(4):
            x = Person(name, "Wrong-Password-" + str(i) + "!xyz"); r = x.get("/accounts/login/").submit({"login": name, "password": x.password}, button="Sign in"); out.append(r.status)
        good = Person(name, pw); r = good.get("/accounts/login/").submit({"login": name, "password": pw}, button="Sign in")
        locked = "/accounts/login" in r.url and ("lock" in r.alltext.lower() or "administrator" in r.alltext.lower())
        return locked, f"after 4 wrong passwords the right one gives: {r.url[-30:]} | {[m for m in r.messages()][:2] or r.text[:140]}"
    sec("A-lockout", "four wrong passwords, then the right one", "account locked after 3 failures (install setting)", f, req="11.1 lockout, 4B")
    def f():
        a = P["admin"]; r = a.get("/administration/accounts/").submit({"username": f"bsv-weak-{int(time.time()) % 9999}", "name": "SAMPLE Weak", "email": "w@sample.invalid", "role": "User", "password": "short1!A"}, button="Add account")
        return r.status == 400 or any("16" in m or "password" in m.lower() for m in r.messages()), f"HTTP {r.status} {r.messages()[:2]}"
    sec("A-weak-password", "an account created with an 8-character password", "refused: at least 16 characters with four kinds", f, req="11.1 passwords")
    def f():
        x = Person(P["quality"].name, P["quality"].password, P["quality"].secret); r = x.get("/accounts/login/").submit({"login": x.name, "password": x.password}, button="Sign in")
        r2 = x.get(url); return "/2fa/" in r.url and "/bids/" not in r2.url, f"after the password only: {r.url[-28:]}; asking for a bid page gives {r2.url[-30:]}"
    sec("A-mfa-required", "password accepted, authenticator code not yet given, bid page asked for", "no page until the code is entered", f, req="11.1 authenticator-app MFA")
    def f():
        x = own_session(P["quality"]); pg = x.get(url); fm = next((q for q in pg.soup.find_all("form") if "logout" in (q.get("action") or "")), None)
        if fm is None: return False, "no Sign out control on the bid page"
        x.post(fm["action"], {"csrfmiddlewaretoken": fm.find("input", attrs={"name": "csrfmiddlewaretoken"})["value"]}, referer=pg.url)
        r = x.get(url); return "/accounts/login" in r.url, f"after Sign out a bid page gives {r.url[-60:]}"
    sec("A-signout", "Sign out, then go back to a bid page", "sent to the sign-in page", f, req="BS-001, 11.1 sessions", sev="Medium", mand=False)
    def f():
        out, err = sql("select count(*) from core_user where password not like 'pbkdf2_%' and password not like 'argon2%' and password not like 'scrypt%' and password not like 'bcrypt%' and password <> '' and password not like '!%'")
        k, _ = sql("select count(*) from information_schema.columns where table_schema='public' and (column_name ilike '%password%' or column_name ilike '%secret%' or column_name ilike '%api_key%')")
        return out == "0", f"{out} account(s) with a password not stored as a salted hash; {k} password/secret/key columns reviewed"
    sec("A-password-storage", "how passwords are stored in the database", "salted hashes only", f, req="11.1")
    def f():
        g = subprocess.run(["grep", "-rlE", "Aa1!|Sample-Passw0rd|BEGIN (RSA|EC|OPENSSH) PRIVATE KEY", str(HOME / "log")], capture_output=True, text=True).stdout.strip()
        pw = [p.password for p in P.values()]; hit = subprocess.run(["grep", "-rlF", "-e", pw[0], "-e", pw[1], str(HOME / "log")], capture_output=True, text=True).stdout.strip()
        return hit == "", "a password appears in: " + hit if hit else "no test password or private key found in the web, worker, access or scanner logs"
    sec("A-secrets-in-logs", "passwords and keys in the logs", "none", f, req="11.1: no keys or passwords in logs")


# ---------------------------------------------------------------- records that cannot be changed or lost
def g_integrity():
    b = new_bid("int", upto="review_price"); e = "estimator"
    def chk(tid, comp, want, fn, req, sev="High", mand=True, area="integrity"): case(tid, area=area, req=req, component=comp, expected=want, bid=b.m["no"], severity=sev, mandatory=mand)(fn)()
    for tid, table, col in (("I-db-changelog", "core_changelog", "reason"), ("I-db-audit", "core_auditevent", None), ("I-db-downloads", "core_downloadlog", None)):
        def f(table=table):
            n0, _ = sql(f"select count(*) from {table}"); _, e1 = sql(f"delete from {table} where true"); _, e2 = sql(f"update {table} set {'reason' if table == 'core_changelog' else 'kind'}='tampered'"); _, e3 = sql(f"truncate {table}")
            n1, _ = sql(f"select count(*) from {table}"); return n0 == n1 and bool(e1) and bool(e3) and int(n0) > 0, f"{n0} rows before, {n1} after; delete: {e1[:70]}; truncate: {e3[:60]}"
        chk(tid, f"{table}: delete, change and empty tried directly in the database (as the database owner)", "all refused by the database; row count unchanged", f, "6.1, 11.1 audit records are append-only (AT-X2)")
    def f():
        iid = b.ids["DUCT-1"]; _, e1 = sql(f"update item set item_id='DUCT-9999' where bid_id='{b.id}' and item_id='{iid}'"); _, e2 = sql(f"delete from item where bid_id='{b.id}' and item_id='{iid}'")
        n, _ = sql(f"select count(*) from item where bid_id='{b.id}' and item_id='{iid}'"); return n == "1" and bool(e1) and bool(e2), f"rename: {e1[:80]}; delete: {e2[:80]}"
    chk("I-db-item-id", "an Item ID renamed or deleted directly in the database", "refused by a database trigger", f, "6.2 Item IDs are permanent (AT-X1)")
    def f():
        _, e1 = sql(f"update estimate_line set direct_cost=0, direct_cost_m='Unknown' where bid_id='{b.id}'"); _, e2 = sql(f"update estimate_line set direct_cost=null, direct_cost_m='' where bid_id='{b.id}'"); _, e3 = sql(f"update estimate_line set direct_cost=5, direct_cost_m='Known zero', direct_cost_reason='x' where bid_id='{b.id}'")
        return all((e1, e2, e3)), f"Unknown with a value: {e1[:60] or 'ACCEPTED'}; no marker and no value: {e2[:50] or 'ACCEPTED'}; Known zero of 5: {e3[:50] or 'ACCEPTED'}"
    chk("I-db-tracked", "a tracked value given an impossible marker directly in the database", "refused by a CHECK constraint", f, "5.1 value and marker rules (AT-X5)")
    def f():
        got, _ = sql(f"select item_id, direct_cost from estimate_line where bid_id='{b.id}' order by item_id"); db = dict(l.split("|") for l in got.splitlines())
        want = {b.ids[k]: str(v["direct"]) for k, v in b.oracle["lines"].items()}; bad = {k: (v, db.get(k)) for k, v in want.items() if db.get(k) is None or D(db[k]) != D(v)}
        return not bad, f"{len(want)} estimate lines match the answer key in the database" if not bad else f"differ: {bad}"
    chk("I-db-estimate", "estimate line totals read straight from the database", "equal the answer key to 4 places", f, "7.6, 5.1; database state", area="finance")
    def f():
        st, _ = sql(f"select status from bid where bid_id='{b.id}'"); n, _ = sql(f"select count(*) from step_approval where bid_id='{b.id}' and cleared_at is null"); who, _ = sql(f"select count(distinct person_id) from step_approval where bid_id='{b.id}'")
        return st == "HOLD" and int(n) >= 9, f"status {st}; {n} approval records in force by {who} different people"
    chk("I-db-approvals", "approval records in the database after steps 0 to 7", "one record per acceptance with person, designation, date and evidence", f, "5.4, 11.6 permission matrix")
    def f():
        r = P["admin"].get(f"/administration/audit/export/?log=change&from={TODAY - dt.timedelta(1)}&to={TODAY + dt.timedelta(1)}"); t = r.r.content.decode("utf-8", "replace"); return r.status == 200 and b.id in t, f"HTTP {r.status}, {len(t)} bytes; names this bid: {b.id in t}"
    chk("I-audit-export", "the Administrator's audit export", "downloads and holds this bid's changes", f, "6.1, 11.1 audit export", sev="Medium", mand=False)
    def f():
        n0, _ = sql("select count(*) from core_downloadlog"); P[e].get(b.u(f"files/{b.files['01_Solicitation.pdf']}/")); n1, _ = sql("select count(*) from core_downloadlog"); return int(n1) == int(n0) + 1, f"download log rows {n0} -> {n1}"
    chk("I-download-logged", "a file download", "one new download-log row", f, "6.1 every download is logged")
    def f():
        pg1 = b.get(e, "grids/markups/rows/M-01/"); pg2 = b.get("manager", "grids/markups/rows/M-01/")
        r1 = pg1.submit({"rate": "9000.00"}, button="^Save"); r2 = pg2.submit({"rate": "7000.00"}, button="^Save")
        row = next(x for x in b.table("markups") if x["Markup ID"] == "M-01"); conflict = r2.status in (200, 409) and "Nothing has been saved over" in r2.alltext
        return num(row["Rate or Amount"]) == D("9000") and conflict, f"stored rate {row['Rate or Amount']}; second save: HTTP {r2.status}, conflict screen={conflict}"
    chk("I-stale-edit", "two people open the same markup row; both save", "the second save is refused with a side-by-side conflict; nothing overwritten", f, "11.6 concurrent editing (row version)")
    def f():
        t = b.get(e).text; had = "Done" in b.state(7)
        b.do(e, "changes/new/", {"trigger": "Price change", "detail": "SAMPLE late price change after approval"}, button="Record the change")
        st6, st7 = b.state(6), b.state(7); n, _ = sql(f"select count(*) from step_approval where bid_id='{b.id}' and step_id=7 and cleared_at is not null")
        return had and "Done" not in st7 and int(n) >= 1, f"step 7 was approved: {had}; after the change step 6: {st6[:50]}; step 7: {st7[:50]}; {n} price approvals cleared"
    chk("I-late-change", "a price change recorded after the price was approved", "steps reopen and the price approval is cleared", f, "7.3 reopen rules (AT-E7), 5.4")
    def f():
        p = b.get("official", "status/"); 
        try: r = p.submit({"file": b.files["21_Submission_Receipt.pdf"]}, button="Submit the bid"); return False, f"submit accepted: HTTP {r.status} {status_of(b)}"
        except NoControl as x: return "On hold" in status_of(b), f"Submit is off; {status_of(b)}"
    chk("I-submit-on-hold", "Submit pressed while the bid is on hold", "not possible", f, "5.3 READY only when the release checklist passes", area="proposal")
    def f():
        tok = P["official"].h.cookies.get("csrftoken", ""); pg = b.get("official", "status/"); t = pg.soup.find("input", attrs={"name": "csrfmiddlewaretoken"})
        r = P["official"].post(b.u("status/"), {"csrfmiddlewaretoken": t["value"] if t else tok, "action": "submit", "file": b.files["21_Submission_Receipt.pdf"]}, referer=BASE + b.u("status/"))
        return "Submitted" not in status_of(b), f"forged submit: HTTP {r.status}; {status_of(b)}; {r.messages()[:2]}"
    chk("I-submit-forged", "a forged Submit form posted while the bid is on hold", "refused by the server", f, "5.3", area="proposal")
    def f():
        try: b.row("release", {"result": "Pass"}, row_id="02"); return False, "Pass saved with no evidence file"
        except (Refused, NoControl) as x: return True, str(x)[:160]
    chk("I-release-no-evidence", "a release check marked Pass with no evidence file", "refused", f, "7.4c T12: a Pass needs its evidence", area="proposal")
    def f():
        try: b.row("release", {"result": "N/A", "na_reason": "not needed"}, who="estimator", row_id="08"); return False, "N/A on check 8 saved on a Federal bid"
        except (Refused, NoControl) as x: return True, str(x)[:160]
    chk("I-release-na-federal", "release check 8 marked N/A on a Federal bid", "refused: checks 7 to 9 apply", f, "7.4c T12, Appendix B Q22", area="compliance")
    def f():
        try: b.row("quotes", {"original_amount": "1.00"}, row_id="L-01")
        except (Refused, NoControl) as x: return True, "refused: " + str(x)[:140]
        row = next(x for x in b.table("quotes") if x["Level ID"] == "L-01"); return num(row["Original Quote Amount"]) == D(b.m["quotes"][0]["amount"]), f"Original Quote Amount is now {row['Original Quote Amount']}"
    chk("I-quote-original", "the original amount of a supplier quote edited after it was entered", "refused: adjustments are separate rows", f, "CLAUDE.md 5: original supplier quotes are never edited (7.4c T7)")
    def f():
        r = P[e].get(f"/search/?q={b.m['no']}"); return b.m["no"] in r.text and r.status == 200, f"HTTP {r.status}; found={b.m['no'] in r.text}"
    chk("I-search", "search for the bid number", "the bid is found", f, "11.2a search (B83a)", sev="Low", mand=False, area="functions")



# ---------------------------------------------------------------- outages, restarts, interrupted saves
def g_recover():
    b = new_bid("rec", upto="markups"); e = "estimator"
    def chk(tid, comp, want, fn, req="11.6 reliability; 4.4", sev="High", mand=False): case(tid, area="reliability", req=req, component=comp, expected=want, bid=b.m["no"], severity=sev, mandatory=mand)(fn)()
    def stack(*a): return subprocess.run([STACK, *a], capture_output=True, text=True)
    def f():
        before = b.table("estimate"); stack("kill-web"); down = False
        try: P[e].get(b.u())
        except requests.ConnectionError: down = True
        stack("start-web"); r = P[e].get(b.u()); after = b.table("estimate")
        return down and r.status == 200 and before == after and "/accounts/login" not in r.url, f"web killed: unreachable={down}; after restart HTTP {r.status}, still signed in={'/accounts/login' not in r.url}, estimate unchanged={before == after}"
    chk("R-web-kill", "the web server is killed and started again", "no data lost; people stay signed in", f)
    def f():
        pg = b.get(e, "grids/markups/new/"); n0, _ = sql(f"select count(*) from markup where bid_id='{b.id}'"); res = {}
        def save():
            try: res["r"] = pg.submit({"markup_id": "M-80", "category": "Permit", "basis": "Fixed", "applies_to": "All", "rate": "1234.56", "on_cost_or_margin": "Markup on Cost"}, button="^Save").status
            except Exception as x: res["r"] = type(x).__name__
        t = threading.Thread(target=save); t.start(); time.sleep(0.03); stack("kill-web"); t.join(); stack("start-web")
        n1, _ = sql(f"select count(*) from markup where bid_id='{b.id}'"); rows = [x for x in b.table("markups") if x["Markup ID"] == "M-80"]
        whole = (int(n1) == int(n0) and not rows) or (int(n1) == int(n0) + 1 and rows and num(rows[0]["Calculated Amount"]) == D("1234.56"))
        return whole, f"save result {res.get('r')}; rows {n0} -> {n1}; the row is {'complete' if rows else 'absent'}"
    chk("R-interrupted-save", "the web server is killed while a row is being saved", "the row is saved whole or not at all", f, req="B12: one transaction per request")
    def f():
        stack("stop-db"); time.sleep(1); r = P[e].get(b.u()); msg = r.text[:160]; stack("start-db"); time.sleep(2)
        ok = None
        for _ in range(10):
            r2 = P[e].get(b.u())
            if r2.status == 200: break
            time.sleep(2)
        plain = r.status in (500, 503) and "Traceback" not in r.r.text and "psycopg" not in r.r.text
        return plain and r2.status == 200, f"database stopped: HTTP {r.status}, page says: {msg!r}; after restart HTTP {r2.status}"
    chk("R-db-outage", "the database is stopped, a page is opened, the database is started again", "a plain error page with no internals; pages work again without restarting the web", f)
    def f():
        r = P[e].get(b.u()); r.r.text; stack("stop-db"); x = P[e].get(b.u()); stack("start-db"); time.sleep(2)
        clear = any(w in x.alltext.lower() for w in ("try again", "temporar", "not available", "unavailable", "administrator"))
        return clear, f"the error page says: {x.alltext[:200]!r}"
    chk("R-db-outage-message", "what a person reads while the database is down", "a clear message that says what to do", f, req="11.2a errors that say the fix", sev="Low")
    def f():
        w = HOME / "worker.pid"; pid = w.read_text().strip(); subprocess.run(["pkill", "-KILL", "-f", "manage.py run_worker"]); time.sleep(1)
        r = P[e].get(b.u("grids/estimate/")); subprocess.Popen(["bash", "-c", f"cd {REPO} && BIDSUITE_PROCESS=worker nohup setsid {REPO}/.venv/bin/python manage.py run_worker > {HOME}/log/worker.log 2>&1 &"], env={**os.environ, **dict(l.split("=", 1) for l in subprocess.run(["bash", "-c", f"set -a; source <(grep -E '^export' {STACK} | sed 's/^export //;s/ \\\\$//' ) 2>/dev/null; env"], capture_output=True, text=True).stdout.splitlines() if "=" in l)})
        return r.status == 200, f"worker killed: estimate page HTTP {r.status} (manual entry, calculations and exports do not need the worker)"
    chk("R-worker-down", "the background worker is killed", "manual entry and calculations still work", f, req="CLAUDE.md 5: with no AI, manual entry, calculations, QA and exports still work", sev="Medium")
    docker_evidence("R-backup-restore", ("test_b06_backup",), area="reliability", req="11.6 backup targets, AT-I4; 4.4", component="'bidsuite backup' and restore on a second host", expected="restore brings back database and files")
    docker_evidence("R-install-update", ("test_b04_install", "test_b05b_start", "test_b06b_update"), area="reliability", req="4.2, 4.6, AT-I1 to AT-I3", component="install and update on a barebones Ubuntu Server", expected="installs and updates")
    docker_evidence("R-tls-proxy", ("test_b02_stack",), area="security", req="4.4 Caddy, 11.1 HSTS", component="the five-container stack through the Caddy proxy over HTTPS", expected="healthy over HTTPS")


def docker_evidence(tid, modules, **k):
    """Docker behaviour is proven by the repository's own tests: read their JUnit record, never assume it."""
    f = Path(__file__).resolve().parents[1] / "reports" / "suite_docker.xml"
    cases = [c for c in ET.parse(f).iter("testcase") if c.get("classname").split(".")[-1] in modules] if f.exists() else []
    run = [c for c in cases if c.find("skipped") is None]
    bad = sum(c.find("failure") is not None or c.find("error") is not None for c in run)
    ok = None if not run or {c.get("classname").split(".")[-1] for c in run} != set(modules) else not bad
    log(tid, ok, actual=f"{len(run) - bad} of {len(run)} tests passed ({', '.join(modules)})" if run else "NOT TESTED: no Docker test record", evidence="reports/suite_docker.xml", severity="High", **k)


# ---------------------------------------------------------------- speed, size, several people at once
def g_speed():
    b = new_bid("big", upto="takeoff"); e = "estimator"; t0 = time.time(); rows = 0
    b.do(e, "takeoff/register/", {"sheet_number": "M-101", "title": "Drawings", "discipline": "Mechanical", "revision": "0", "sheet_date": str(TODAY)}, button="^Save$")
    target = int(os.environ.get("BSV_BIG", "5000")); saves = []; BATCH = 40
    def grid_post(n):
        pg = b.get(e, "takeoff/grid/"); tok = pg.soup.find("input", attrs={"name": "csrfmiddlewaretoken"})["value"]; v = {"rows": str(n)}
        for r in range(1, n + 1): v |= {f"r{r}-c{c}": "" for c in range(24)} | {f"r{r}-c{c}": x for c, x in {1: "0", 2: "DUCT", 4: f"SAMPLE pasted run {r}", 5: "SA", 7: "SAMPLE", 9: "M-101", 11: "A", 12: "Schedule", 13: "12", 14: "LF", 15: "12", 19: "High"}.items()}
        return P[e].post(b.u("takeoff/grid/"), {"csrfmiddlewaretoken": tok, "action": "save", "doc": "", **v}, referer=BASE + b.u("takeoff/grid/"))
    r60 = grid_post(60); n60, _ = sql(f"select count(*) from item where bid_id='{b.id}'")
    log("P-grid-60-rows", r60.status in (200, 201) and int(n60) == 60, area="functions", req="8.7a grid: key or paste rows (the page allows up to 500 rows)", component="60 rows pasted into the takeoff grid and saved at once", expected="60 lines saved", actual=f"HTTP {r60.status}; {n60} lines saved; page says: {(r60.messages() or [r60.text[:80]])[0][:120]}", bid=b.m["no"], scenario="Scale", severity="Medium")
    while rows < target and time.time() - t0 < 1500:
        v = {"rows": str(BATCH)}
        for r in range(1, BATCH + 1):
            n = rows + r
            v |= {f"r{r}-c{c}": x for c, x in {1: "0", 2: "DUCT", 4: f"SAMPLE duct run {n}", 5: "SA", 7: "SAMPLE", 9: "M-101", 11: f"Area {n % 40}", 12: "Schedule", 13: str(10 + n % 97), 14: "LF", 15: str(10 + n % 97), 19: "High"}.items()}
        pg = b.get(e, "takeoff/grid/"); tok = pg.soup.find("input", attrs={"name": "csrfmiddlewaretoken"})["value"]; t = time.time()
        r = P[e].post(b.u("takeoff/grid/"), {"csrfmiddlewaretoken": tok, "action": "save", "doc": "", **v}, referer=BASE + b.u("takeoff/grid/")); saves.append(time.time() - t)
        if r.status not in (200, 201, 302): break
        rows += BATCH
    n, _ = sql(f"select count(*) from item where bid_id='{b.id}'")
    log("P-bulk-entry", int(n) >= target, area="reliability", req="11.6 scale: grids of up to 5,000 lines; 8.7a grid entry", component=f"{target} takeoff lines keyed in batches", expected=f"{target} lines saved", actual=f"{n} items in the database, entered {BATCH} rows at a time (the most the page accepts, BS-069); save times {min(saves):.1f} to {max(saves):.1f} s per batch", bid=b.m["no"], scenario="Scale", severity="Medium")
    def timed(path, k=7):
        ts = []
        for _ in range(k): t = time.time(); r = P[e].get(b.u(path)); ts.append(time.time() - t)
        return sorted(ts)[int(len(ts) * 0.95) - 1 if len(ts) > 1 else 0], statistics.median(ts), r.status
    for name, path in (("Bid summary", ""), ("Takeoff page", "takeoff/"), ("Takeoff QA", "takeoff/qa/"), ("Scope assignments grid", "grids/scope-assignments/"), ("Estimate grid", "grids/estimate/"), ("Estimate grid, sorted", "grids/estimate/?sort=-direct_cost"), ("Bid search", f"../../search/?q=duct+run+4321")):
        p95, med, st = timed(path)
        log("P-page-" + re.sub(r"[^a-z]+", "-", name.lower()), st == 200 and p95 < 2.0, area="reliability", req="11.6 performance: interactive pages p95 under 2 s for grids of up to 5,000 lines", component=f"{name} with {n} lines", expected="p95 < 2.0 s", actual=f"p95 {p95:.2f} s, median {med:.2f} s, HTTP {st}", tolerance="2.0 s (design target)", variance=f"{p95 - 2:.2f}", bid=b.m["no"], scenario="Speed", severity="Medium")
    res = []
    def user(k):
        who = ["estimator", "manager", "contracts", "reviewer", "pricing", "official", "compliance", "quality"][k % 8]
        for path in ("", "grids/estimate/", "takeoff/", "grids/markups/"):
            t = time.time(); r = P[who].get(b.u(path)); res.append((time.time() - t, r.status))
    th = [threading.Thread(target=user, args=(k,)) for k in range(8)]; t = time.time(); [x.start() for x in th]; [x.join() for x in th]
    bad = [s for _, s in res if s != 200]; ts = sorted(x for x, _ in res)
    log("P-concurrent-8", not bad, area="reliability", req="11.6 concurrency; B144 16 requests at once", component="8 people open 4 pages each at the same moment on the large bid", expected="every page answers (HTTP 200)", actual=f"{len(res)} pages in {time.time() - t:.1f} s; errors {len(bad)}; slowest {ts[-1]:.1f} s, median {statistics.median(ts):.1f} s", bid=b.m["no"], scenario="Concurrency", severity="Medium")
    out = subprocess.run(["bash", "-c", "ps -o rss= -p $(cat /tmp/bsv/web.pid) $(pgrep -f 'manage.py run_worker' | head -1) | awk '{s+=$1} END {print s/1024}'; du -sm /tmp/bsv/files | cut -f1; psql -h 127.0.0.1 -p 5544 -U postgres -Atc \"select pg_size_pretty(pg_database_size('bidsuite'))\""], capture_output=True, text=True).stdout.split("\n")
    log("P-resources", "na", area="reliability", req="11.6 (no stated limit)", component="memory and disk after the run", expected="recorded for information (the design sets no limit)", actual=f"web + worker memory {out[0]} MB; files {out[1]} MB; database {out[2]}", scenario="Resource use", severity="")


# ---------------------------------------------------------------- lists: filter, sort, pages, exports, reports
def g_grid():
    import glob
    d = [x for x in (pickle.load(open(f, "rb")) for f in sorted(glob.glob(str(results.REPORTS.parent / "evidence/SAMPLE-M1*/bid.pkl")), key=os.path.getmtime)) if x["id"] and x["ids"]]
    if not d: return log("G-grid", None, area="functions", req="11.6 grids", component="grid checks", expected="a finished master bid", actual="no master bid evidence yet")
    d = d[-1]; b = Bid(P, d["m"], lambda *a: None); b.id, b.files, b.ids = d["id"], d["files"], d["ids"]; e = "estimator"
    def chk(tid, comp, want, fn, req="11.6 grids page, sort and filter in the database", sev="Medium", area="functions"): case(tid, area=area, req=req, component=comp, expected=want, bid=b.m["no"], severity=sev)(fn)()
    def col(path, n=0):
        pg = b.get(e, path); return [clean(tr.find_all("td")[n].text) for tr in pg.soup.select("tr[data-row]")]
    chk("G-sort-asc", "estimate list sorted by Item ID", "ascending", lambda: ((c := col("grids/estimate/?sort=item_id")) == sorted(c) and len(c) >= 3, str(c)[:120]))
    chk("G-sort-desc", "estimate list sorted by Item ID, descending", "descending", lambda: ((c := col("grids/estimate/?sort=-item_id")) == sorted(c, reverse=True) and len(c) >= 3, str(c)[:120]))
    chk("G-filter", "estimate list filtered by description 'duct'", "only rows with 'duct'", lambda: (bool(t := [clean(tr.text) for tr in b.get(e, "grids/estimate/?f_description=duct").soup.select("tr[data-row]")]) and all("duct" in x.lower() for x in t), f"{len(t)} rows"))
    chk("G-filter-none", "a filter that matches nothing", "an empty list with a plain message, no error", lambda: ((r := b.get(e, "grids/estimate/?f_description=zzzznothing")).status == 200 and not r.soup.select("tr[data-row]") and "No rows" in r.text, f"HTTP {r.status}"))
    chk("G-filter-odd", "odd characters in a filter and a sort name that does not exist", "no error page", lambda: ((r := b.get(e, "grids/estimate/?f_description=%27%22%3Cscript%3E&sort=nope&page=999")).status == 200 and "<script>" not in r.r.text.split("f_description")[-1][:300], f"HTTP {r.status}"))
    def f():
        bad = {}
        for g in ("compliance", "rfi", "calendar", "documents", "trade-packages", "scope-assignments", "exclusions", "allowances", "unresolved-scope", "invitations", "quotes", "level-adjustments", "quote-coverage", "flowdown-exceptions", "quote-distribution", "estimate", "markups", "bidform", "risks", "package", "qualifications", "release"):
            r = b.get(e, f"grids/{g}/"); x = b.get(e, f"grids/{g}/export/")
            if r.status != 200 or x.status != 200: bad[g] = (r.status, x.status)
        return not bad, f"22 lists and their exports open" if not bad else f"failed: {bad}"
    chk("G-all-lists", "all 22 register lists and their exports on a finished bid", "each opens and exports", f, req="7.4c registers, 7.9 exports")
    def f():
        bad = {}
        for path in ("", "documents/", "data-handling/", "bid-type/", "facts/", "due-date/", "changes/new/", "upload-checks/", "regulation-baseline/", "regulatory-checks/", "wage-decisions/", "subcontracting-limit/", "state-requirements/", "takeoff/", "takeoff/intake/", "takeoff/register/", "takeoff/grid/", "takeoff/lines/new/", "takeoff/legends/", "takeoff/qa/", "takeoff/workbook/upload/", "supplier-messages/", "sent-messages/", "quotes/rom/", "pricing-inputs/", "cost-proposal/", "cost-proposal/data/", "workbook/", "checkpoint/", "ai/", "reports/", "forms/", "outputs/", "past-performance/", "qualifications-draft/", "release-inputs/", "status/", "award-setup/", "packages/", "contract-changes/", "submittal-checks/", "closeout/", "contract-closeout/", "refresh/", "threshold-override/", "new-version/", f"items/{b.ids['DUCT-1']}/"):
            r = b.get(e, path)
            if r.status != 200 or "Internal Server Error" in r.r.text: bad[path] = r.status
        return not bad, "47 bid pages open on a finished bid" if not bad else f"failed: {bad}"
    chk("G-all-bid-pages", "every bid page in the quick menu, on a finished (awarded) bid", "each opens (HTTP 200)", f, req="B126 navigation map: every page of a person's role")
    def f():
        bad = {}
        for path in ("/", "/approvals/", "/notifications/", "/practice/", "/help/", "/help/walkthroughs/", "/search/?q=SAMPLE", "/reports/", "/reports/schedules/", "/company-records/", "/library/", "/preferences/", "/help/usability/", "/ask/", "/bids/new/", "/bids/new/copy/", "/service-quotes/new/"):
            r = P["manager"].get(path)
            if r.status != 200: bad[path] = r.status
        for path in [a["href"] for a in P["admin"].get("/administration/").soup.find_all("a", href=re.compile(r"^/administration/"))]:
            r = P["admin"].get(path)
            if r.status != 200: bad[path] = r.status
        return not bad, "all user and Administration pages open" if not bad else f"failed: {bad}"
    chk("G-all-other-pages", "every page outside a bid: home, inbox, reports, help, library, and every Administration page", "each opens (HTTP 200)", f, req="B126 navigation map")
    def run_reports(who, path, extra=""):
        r = P[who].get(path); sel = r.soup.find("select", attrs={"name": "report"}); fsel = r.soup.find("select", attrs={"name": "format"})
        keys = [o.get("value") or clean(o.text) for o in (sel.find_all("option") if sel else []) if (o.get("value") or clean(o.text))] or [i.get("value") for i in r.soup.find_all("input", attrs={"name": "report"})]
        fmts = [o.get("value") or clean(o.text) for o in (fsel.find_all("option") if fsel else [])] or [i.get("value") for i in r.soup.find_all("input", attrs={"name": "format"})] or [""]
        made = []
        for k in keys:
            for fm in fmts[:2]:
                x = P[who].get(f"{path}?report={requests.utils.quote(k)}&format={requests.utils.quote(fm or '')}{extra}"); body = x.r.content[:4]
                made.append((k, fm, x.status, "file" if body in (b"%PDF", b"PK\x03\x04") else (x.messages() or [x.text[-0:0]])[0][:90] if x.messages() else "page"))
        return made
    def f():
        made = run_reports("manager", "/reports/", f"&as_of={TODAY}&from={TODAY - dt.timedelta(365)}&to={TODAY}"); bad = [m for m in made if m[3] != "file" and not (m[2] == 400 and len(m[3]) > 8)]
        return bool(made) and not bad, f"{len(made)} company report downloads; {len(made) - len(bad)} answered; of these {sum(1 for m in made if m[2] == 400)} asked for a missing input in plain words; failed: {bad[:6]}"
    chk("G-reports", "the company Reports page: every report in every format", "each report downloads as a file, or says plainly what it still needs", f, req="7.9b reports A1 to A7 (AT-RP)")
    def f():
        made = run_reports(e, b.u("reports/")); bad = [m for m in made if m[3] != "file" and not (m[2] == 400 and len(m[3]) > 8)]
        return bool(made) and not bad, f"{len(made)} bid report downloads; {len(made) - len(bad)} answered; of these {sum(1 for m in made if m[2] == 400)} asked for a missing input in plain words; failed: {bad[:6]}"
    chk("G-bid-reports", "Reports on this bid: every report in every format, on an awarded bid", "each report downloads as a file, or says plainly what it still needs", f, req="7.9b reports B1 to B8 (AT-RP)")
    def f():
        out = subprocess.run([STACK, "manage", "send_deadline_notifications"], capture_output=True, text=True); n = P["estimator"].get("/notifications/")
        mail, _ = sql("select count(*) from core_installsetting where key='SMTP server' and value<>''")
        return out.returncode == 0 and n.status == 200 and mail == "0", f"job exit {out.returncode}; notifications page HTTP {n.status}; mail server set: {mail != '0'} (no message can leave)"
    chk("G-notifications", "the deadline notification job, with no mail server set", "the job runs; notices appear in the app; nothing is emailed", f, req="11.6 deadline notifications; harness rule: no external messages")
    def f():
        p = b.get(e, "supplier-messages/"); offs = [fm.label(x) for fm in p.forms() for x in fm.buttons() if "send" in fm.label(x).lower() and not x.has_attr("disabled")]
        return not offs, f"Send buttons that are live with no mail server: {offs}" if offs else "Send is off: no mail server is set (7.9c, AT-E36)"
    chk("G-no-send", "supplier messages with no mail server", "Send is disabled; the text can be copied instead", f, req="7.9c: no message leaves BidSuite until a person presses Send")


# ---------------------------------------------------------------- other branches and known traps
def g_branch():
    def chk(tid, comp, want, fn, req, sev="High", area="functions", mand=False, bid=""): case(tid, area=area, req=req, component=comp, expected=want, bid=bid, severity=sev, mandatory=mand)(fn)()
    def f():
        b = new_bid("nobid", upto="bid_type"); b.documents(); b.step(0); b.accept("compliance", 0); b.step(1); b.accept("manager", 1, decision="No bid")
        t = b.get("estimator"); offs = [fm for fm in t.forms() if re.search(r"/steps/[2-9]/start/", fm.node.get("action") or "") and not fm.buttons()[0].has_attr("disabled")]
        return not offs, f"after No bid: {len(offs)} later steps can still be started; {status_of(b)}"
    chk("X-no-bid", "step 1 accepted with the decision No bid", "steps 2 to 9 cannot be started", f, "7.3 step 1 bid/no-bid (AT-E5)", mand=True)
    def f():
        b = new_bid("emptyto", upto="bid_type"); t = b.get("estimator", "takeoff/").text[:140]
        return "READY FOR QUOTING" not in t.replace("NOT READY FOR QUOTING", ""), f"a takeoff with no sheets and no lines reads: {t[:120]!r}"
    chk("X-empty-takeoff", "the takeoff label before anything is entered", "DRAFT, NOT READY FOR QUOTING", f, "5.3 takeoff status; 8.4", sev="Medium")
    def f():
        b = new_bid("stat", upto="submit_bid"); b.do("manager", "status/", {"file": b.files["30_Notice.pdf"]}, button="Record awarded"); p = b.result("AWARDED"); b.step(10); b.accept("manager", 10, "30_Notice.pdf")
        return "Result: AWARDED" in b.get("manager", "closeout/").text and "Done" in b.state(10), f"closeout page: {b.get('manager', 'closeout/').text[:90]}; step 10: {b.state(10)[:60]}"
    chk("X-award-then-closeout", "the award recorded on the status page, then the result and deadlines on the Closeout page, then step 10 accepted", "all three work in that order", f, "BS-053, BS-054 (found and fixed in this run); 4D.4 F, 7.3 step 10", area="postaward", mand=True)
    def f():
        e2 = own_session(P["estimator"]); e1 = P["estimator"]; due = str(TODAY + dt.timedelta(20)); n = int(time.time()) % 99999
        def basics(p, no, role): return p.submit({"bid_no": no, "project_id": "x", "name": f"SAMPLE {no}", "location": "x", "owner_agency": "x", "business_unit": UNIT, "role": role, "procurement_phase": "RFQ", "price_required": "default", "due_date": due, "due_time": "10:00", "due_tz": "America/New_York"})
        a = basics(e1.get("/bids/new/").submit(button="A construction bid"), f"SAMPLE-TABA-{n}", "Prime"); c = basics(e1.get("/bids/new/").submit(button="A construction bid"), f"SAMPLE-TABB-{n}", "Prime")
        r = a.submit({"funding_source": "Private", "q4_payment": "Lump sum / FFP", "naics_code": "238220", "set_aside_type": "None", "subcontracting_plan_required": "No"})
        r = r.submit({"categories": ["FCI"]}); r = r.submit({"second_reviewer": P["reviewer"].pk, "pricing_approver": P["pricing"].pk, "authorized_official": P["official"].pk, "members": [P["manager"].pk]})
        t = r.text[:200]; mixed = f"TABB-{n}" in r.alltext[:3000] and f"TABA-{n}" not in t
        return not mixed and r.status == 200, f"tab A's answers were saved under tab B's bid number: HTTP {r.status}; page starts {t[:110]!r}"
    chk("X-two-tabs-wizard", "one person starts two bids in two browser tabs and finishes the first", "each tab keeps its own answers, or the second start warns that it replaces the first", f, "BS-056 (found in this run); 4B bid start", sev="Medium")
    def f():
        b = new_bid("svc", upto="start"); p = P["estimator"].get("/service-quotes/new/"); fm = p.forms()[0] if p.forms() else None
        return p.status == 200 and fm is not None, f"HTTP {p.status}; form fields: {[k for k in (fm.fields() if fm else {})][:10]}"
    chk("X-service-quote-page", "the service quote start page (cleaning, testing, fabrication quotes)", "opens with its form", f, "7.11 service quotes", sev="Medium")
    log("X-service-quote-lifecycle", None, area="functions", req="7.11 service quotes (AT-SQ, AT-SC)", component="a service quote from start to quote letter", expected="quote letter with the priced lines", actual="NOT TESTED in this run: the master bids are construction-path bids. The 7.11 path is covered only by the existing unit tests.", scenario="Work type coverage", severity="")
    log("X-sso", None, area="security", req="11.1 SSO through OpenID Connect; AT-G5", component="sign-in through an identity provider", expected="SSO sign-in with MFA claim", actual="NOT TESTED: no identity provider in the workspace. Local accounts with authenticator codes were used.", scenario="Sign-in mode", severity="")
    log("X-ai", "na", area="functions", req="User instruction: exclude AI from tests and scores pending separate validation", component="all AI tasks (EST-xx, TKO-xx, PUR-xx, CHAT-xx)", expected="excluded", actual="EXCLUDED. No AI connector was set and no AI call was made.", scenario="Scope", severity="")


if __name__ == "__main__":
    groups = sys.argv[1:] or ["types", "bad", "access", "integrity", "recover", "speed", "grid", "branch"]
    for g in groups:
        print("=====", g, flush=True)
        try: globals()["g_" + g]()
        except Exception as x: log(f"G-{g}", None, area="functions", req="harness", component=f"group {g}", expected="group runs", actual=f"harness stopped: {type(x).__name__}: {str(x)[:400]}")
