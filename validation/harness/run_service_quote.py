"""Service-quote lifecycle (design 7.11) through the pages, with a labelled SAMPLE quote. There is no master benchmark for this
path, so the expected numbers are worked out here by hand before the run: line 1 = 6 h x 85.00 + 40.00 + 45.50 + 120.00 + 30.00
+ 25.00 = 770.50; line 2 = 2.5 h x 90.00 + 12.25 = 237.25; lump sum = 1007.75.
  python run_service_quote.py [suffix]"""
import sys, io, re, time, datetime as dt
from ui import NoControl, Refused, clean
from lifecycle import Bid, TODAY, UNIT
from company import refresh, need
import results

NO = "SAMPLE-SQ1" + next((a for a in sys.argv[1:] if a != "--workaround"), "")
ppl = refresh(); b = Bid(ppl, {"no": NO, "categories": ["Proprietary quotes"], "bid_type": "Commercial"}, lambda *a: None); WORKAROUND = "--workaround" in sys.argv   # the Contracts Lead starts the quote, the only way found to get one onto its team (BS-074)
e = "contracts" if WORKAROUND else "estimator"; TAG = "SQW" if WORKAROUND else "SQ"
Q = lambda p="": f"/service-quotes/{b.id}/{p}"
NA = "Not applicable"
failed = None


def line(part, **v):
    d = {"part": part, "customer_spec": "SAMPLE spec CS-1", "cleanliness_requirement": "SAMPLE level 100", "test_medium": "SAMPLE nitrogen", "customer": "SAMPLE Plant Co", "rfq_po_ref": "SAMPLE-RFQ-7"}
    for n in ("quantity", "test_pressure", "labor_hours", "labor_rate", "clean_room_cost", "consumables_cost", "lab_cost", "packaging_cost", "documentation_cost", "mobilization_cost", "crew_days", "equipment_cost"):
        x = v.get(n)
        d |= {n: x or "", f"{n}_m": "" if x else NA, f"{n}_reason": "" if x else "SAMPLE: none on this line"}
    return d


def post(who, url, values, button):
    p = ppl[who].get(url).submit(values, button=button)
    if p.status not in (200, 201): raise Refused(f"HTTP {p.status}: {p.messages()[:6] or p.text[:300]}")
    return p


def price_on_page(): return ppl[e].get(Q()).text
def release(who, what, **v):
    post(who, Q("release/"), {"action": what, "official_name": "SAMPLE " + who, **v}, "^Record$")


def start():
    due = f"{TODAY + dt.timedelta(20)} 14:00"
    opts = ppl[e].get("/service-quotes/new/")
    pick = lambda name, pk: str(pk)
    p = post(e, "/service-quotes/new/", {"bid_no": NO, "name": "SAMPLE valve cleaning and test", "customer": "SAMPLE Plant Co", "rfq_po_ref": "SAMPLE-RFQ-7", "business_unit": UNIT, "funding_source": "Private", "due": due, "due_tz": "America/New_York",
                                        "second_reviewer": pick("r", ppl["reviewer"].pk), "pricing_approver": pick("p", ppl["pricing"].pk), "contracts_lead": pick("c", ppl["contracts"].pk), "authorized_official": pick("a", ppl["official"].pk), "compliance_officer": pick("m", ppl["compliance"].pk), "bid_manager": pick("b", ppl["manager"].pk), "strategy": "Lump sum / FFP", **({"estimator": str(ppl["estimator"].pk)} if WORKAROUND else {})}, "Start the service quote")
    m = re.search(r"/service-quotes/([0-9a-f-]{36})/", p.url)
    if not m: raise Refused(f"not started: {p.url} {p.messages()[:6] or p.text[:300]}")
    b.id = m.group(1)


def inputs():
    d = "data-handling/"; f = b.get(e, d).find_form("Save the ticks")[0]   # the bid team ticks (a quote's team has no Compliance Officer)
    b.do(e, d, {"tick": [n.get("value") for n in f.fields()["tick"]]}, button="Save the ticks"); b.do("compliance", d, button="Approve")
    b.bid_type()
    b.upload("SAMPLE_evidence.pdf", __import__("docs").pdf("SAMPLE evidence", ["SAMPLE service quote evidence."]) if hasattr(__import__("docs"), "pdf") else b"%PDF-1.4\nSAMPLE\n%%EOF", who=e)


def lines():
    post(e, Q("lines/"), line("SAMPLE valve body", quantity="4", test_pressure="150", labor_hours="6", labor_rate="85", clean_room_cost="40", consumables_cost="45.50", lab_cost="120", packaging_cost="30", documentation_cost="25"), "Add the line")
    post(e, Q("lines/"), line("SAMPLE fitting", quantity="10", test_pressure="150", labor_hours="2.5", labor_rate="90", consumables_cost="12.25"), "Add the line")
    t = price_on_page()
    if not re.search(r"1,?007\.75", t): raise Refused("price 1007.75 not on the quote page: " + t[:600])


def checks():
    release(e, "export_screen", answer="No"); release("contracts", "flowdowns")
    ev = b.files["SAMPLE_evidence.pdf"]
    release(e, "estimator", evidence_file=ev)
    needed = "Second review: needed" in ppl[e].get(Q("release/")).text
    if needed: release("reviewer", "second_review", evidence_file=ev)
    release("pricing", "price", evidence_file=ev)


def letter():
    p = post(e, Q("release/"), {}, "Generate the quote letter")
    d = ppl[e].get(f"/bids/{b.id}/documents/")
    hrefs = [a["href"] for a in d.soup.find_all("a", href=re.compile(r"/files/\d+/$"))]
    for h in reversed(hrefs):
        data = ppl[e].get(h).r.content
        if data[:4] == b"%PDF":
            import pypdf
            text = " ".join(pg.extract_text() or "" for pg in pypdf.PdfReader(io.BytesIO(data)).pages)
        else: text = data.decode("utf-8", "replace")
        if "1,007.75" in text or "1007.75" in text:
            results.log(f"{TAG}-letter-content", area="proposal", req="7.11 step 6: quote letter", scenario="Service quote", component="letter states the hand-worked price and both lines", expected="1007.75, 770.50, 237.25, customer name", actual=", ".join(x for x in ("1,007.75", "770.50", "237.25", "SAMPLE Plant Co") if x in text), status="Pass" if all(x in text for x in ("770.50", "237.25", "SAMPLE Plant Co")) else "Fail", bid=NO, severity="High", mandatory=True)
            return
    raise Refused(f"no letter with the price among {len(hrefs)} documents; page said: {p.text[:300]}")


def bid_inputs():
    """What a person records for any bid: the set-aside (Contracts Lead), the delivery details (estimator) and the step 0
    data-handling acceptance (Compliance Officer)."""
    b.P = ppl; b.due = TODAY + dt.timedelta(20); b.m = {**b.m, "reqs": []}
    pg = ppl["contracts"].get(f"/bids/{b.id}/facts/")
    need(pg.submit({"value": "None", "source": "SAMPLE RFQ p.1"}, where=lambda f: dict(f.defaults()).get("fact") == "set_aside_type"))
    b.release_inputs()
    b.step(0); b.accept("compliance", 0, "SAMPLE_evidence.pdf")


def submit_and_result():
    p = ppl[e].get(f"/bids/{b.id}/status/") if ppl[e].get(f"/bids/{b.id}/").status == 200 else None
    page = ppl["official"].get(f"/bids/{b.id}/status/")
    now = clean(ppl[e].get(f"/bids/{b.id}/").text); at = now.find("Status:"); shown = now[at:at + 120]
    results.log(f"{TAG}-status-after-letter", area="functions", req="7.11 step 6: status follows 5.3", scenario="Service-quote lifecycle (SAMPLE)", component="bid status after every T12-S check, both approvals and the quote letter",
                expected="READY, so the quote can be submitted", actual=shown, status="Pass" if "READY" in shown and "HOLD" not in shown else "Fail", bid=NO, severity="High", mandatory=True)
    form = None
    try: form = page.find_form("Submit the bid")
    except NoControl: pass
    if not form: raise NoControl(f"no way to record the quote as submitted: status page HTTP {page.status}: {page.text[:400]}")
    b.P = ppl; post("official", f"/bids/{b.id}/status/", {"file": b.files["SAMPLE_evidence.pdf"]}, "Submit the bid")


def award():
    """After submission: the result, contract record and acceptance; then Purchasing and contract closeout (7.11: lines flow into Purchasing)."""
    b.m = {**b.m, "owner": "SAMPLE Plant Co", "contract_type": "Fixed price"}
    b.files.setdefault("31_Contract.pdf", b.files["SAMPLE_evidence.pdf"])
    for f in ("30_Notice.pdf", "20_Release_Evidence.pdf", "40_Closeout.pdf", "31_Contract.pdf"): b.upload(f, __import__("docs").pdf(f, ["SAMPLE " + f]), who="estimator")
    b.award()


def post_award():
    b.purchasing()


def closeout():
    b.contract_closeout()


for name, fn, area in (("start", start, "functions"), ("data_approval_type_upload", inputs, "compliance"), ("lines_and_price", lines, "finance"), ("release_checks_and_approvals", checks, "compliance"), ("quote_letter", letter, "proposal"), ("bid_inputs", bid_inputs, "compliance"), ("submit_and_result", submit_and_result, "functions"), ("award", award, "postaward"), ("post_award", post_award, "postaward"), ("closeout", closeout, "postaward")):
    if failed: st, act = "Blocked", f"not run: {failed} failed"
    else:
        try: fn(); st, act = "Pass", "done"
        except Exception as x: st, act, failed = "Fail", f"{type(x).__name__}: {str(x)[:500]}", name
    results.log(f"{TAG}-S-{name}", area=area, req="7.11 service-quote path; 5.3 status", scenario="Service-quote lifecycle (SAMPLE, no master benchmark)", component=name, expected="stage completes through the pages", actual=act, status=st, bid=NO, severity="High", mandatory=True)
    print(name, st, act[:600], flush=True)
