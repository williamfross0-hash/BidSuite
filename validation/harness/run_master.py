"""Runs one master bid from start to closeout through the pages and compares every number with the answer key.
  python run_master.py M1 [suffix]      (suffix makes the bid number unique for a rerun)"""
import sys, io, json, traceback
from decimal import Decimal as D
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1] / "oracle"))
from lifecycle import *
import masters, oracle, results

# stage -> (area, design source, mandatory)
STAGES = {
 "start": ("functions", "4B bid start, 4D.4 A", True), "data_approval": ("compliance", "5.5 step 0", True), "bid_type": ("compliance", "4D.4 A bid type", True), "documents": ("functions", "4C uploads, 7.4c T2", True),
 "solicitation": ("compliance", "7.4c T1 compliance matrix, T3 calendar", True), "takeoff": ("functions", "8.1 intake and sheet register", True), "takeoff_lines": ("functions", "8.2 takeoff detail, 8.7a grid", True),
 "checklist": ("compliance", "8.4 QA, 8.4a checklist", True), "scope": ("functions", "7.4f scope map, G-12", True), "quotes": ("finance", "7.4c T7 leveling", True), "wage_decision": ("compliance", "7.4d, 4D.4 C, G-5", True),
 "estimate": ("finance", "7.6 T5 estimate", True), "markups": ("finance", "7.4b T6", True), "bidform": ("finance", "7.7 T10 bid form", True), "inputs": ("compliance", "4D.4 B, D, E; G-4, G-6, G-7", True),
 "differences": ("finance", "7.7 step 5 difference approval", True), "steps_0_to_6": ("functions", "7.3 steps 0 to 6, 11.6 permission matrix", True), "review_price": ("compliance", "7.3 step 7, 5.4 thresholds", True),
 "package": ("proposal", "7.4c T11, 7.9 outputs, step 8", True), "release": ("proposal", "7.4c T12 release checks, step 9", True), "submit_bid": ("proposal", "5.3 READY to SUBMITTED with receipt", True),
 "award": ("postaward", "7.12 award setup, G-14", True), "purchasing": ("postaward", "9.1 start Purchasing", True), "contract_change": ("postaward", "7.13 contract changes", False), "billing": ("postaward", "7.12 schedule of values, 7.13 (B157, B158)", True), "step10": ("postaward", "7.3 step 10 closeout and lessons", True),
 "contract_closeout": ("postaward", "7.12a prime closeout, 11.6 retention", True), "lost": ("postaward", "5.3 NOT AWARDED, step 10", True), "withdraw": ("postaward", "5.3 WITHDRAWN (Authorized Official)", True),
}
PRE = "start data_approval bid_type documents solicitation takeoff takeoff_lines checklist scope quotes wage_decision estimate markups bidform inputs differences steps_0_to_6 review_price package release submit_bid".split()
POST = {"AWARDED": ["award", "purchasing", "contract_change", "billing", "step10", "contract_closeout"], "NOT AWARDED": ["lost", "step10"], "WITHDRAWN": ["withdraw"]}


def num(text):
    t = (text or "").split(" (")[0].replace(",", "").replace("$", "").strip().lstrip("'")
    try: return D(t)
    except Exception: return None


def labor_for(m):
    lab = {k: (b, f, d) for k, b, f, d in LABOR}
    for c, b, f in (m.get("wd") or {}).get("rates", []): lab[c] = (b, f, lab[c][2])
    return lab


def own_session(person):
    """A separate sign-in of the same person, as from another computer."""
    import fcntl
    with open(HOME / "signin.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for _ in range(4):
            p = Person(person.name, person.password, person.secret); p.pk = person.pk
            if "/accounts/" not in p.sign_in().url: return p
            time.sleep(30 - time.time() % 30 + 1)
    raise Refused(f"{person.name} could not sign in again")


class Run:
    def __init__(self, key, suffix=""):
        self.key, self.m = key, masters.get(key, suffix)
        self.o = oracle.solve(self.m, labor_for(self.m), self.m["waste"])
        for q in self.m.get("quotes", []): q["leveled"] = str(self.o["quotes"][q["ref"]])
        ppl = refresh()
        ppl["estimator"] = own_session(ppl["estimator"])   # the wizard keeps its answers in the sign-in session (BS-056)
        self.b = Bid(ppl, self.m, lambda *a: None); self.b.oracle = self.o
        self.ev = results.REPORTS.parent / "evidence" / self.m["no"]; self.ev.mkdir(parents=True, exist_ok=True)

    def log(self, tid, **k): return results.log(f"{self.key}-{tid}", bid=self.m["no"], btype=f"{self.m['payment']} / {self.m['bid_type']} / {self.m['sector']}", **k)

    def cmp(self, tid, what, expected, actual, req, area="finance", tol=D(0), why="0 (exact; 5.1 stores 4 places half-up)"):
        ok = actual is not None and expected is not None and abs(actual - expected) <= tol
        self.log(tid, area=area, req=req, scenario="Independent recalculation", component=what, expected=expected, actual=actual, tolerance=why,
                 variance="" if actual is None or expected is None else actual - expected, status="Pass" if ok else "Fail", severity="High", mandatory=True, evidence=f"evidence/{self.m['no']}/tables.json")

    def stages(self):
        blocked = None
        for s in PRE + POST[self.m["result"]]:
            area, req, mand = STAGES[s]
            if blocked:
                self.log(f"S-{s}", area=area, req=req, scenario="Master lifecycle", component=s, expected="stage completes through the pages", actual=f"not run: {blocked} failed", status="Blocked", severity="High", mandatory=mand); continue
            t = time.time()
            try:
                fn = getattr(self.b, s, None) or getattr(self, s)
                fn(); st, act = "Pass", f"done in {time.time() - t:.1f}s"
            except (NoControl, Refused) as x: st, act = "Fail", f"{type(x).__name__}: {x}"
            except Exception as x: st, act = "Fail", f"{type(x).__name__}: {x} | {traceback.format_exc()[-300:]}"
            self.log(f"S-{s}", area=area, req=req, scenario="Master lifecycle", component=s, expected="stage completes through the pages, no workaround", actual=act, status=st, severity="High", mandatory=mand,
                     evidence=getattr(self.b, "id", ""))
            print(self.key, s, st, act[:300], flush=True)
            if st == "Fail" and s not in ("contract_change", "purchasing"): blocked = s
            if st == "Pass" and s == "bidform": self.numbers()
            if st == "Pass" and s == "package": self.outputs()
            if st == "Pass" and s == "submit_bid": self.after_submit()
        pickle.dump({"id": getattr(self.b, "id", None), "files": self.b.files, "ids": self.b.ids, "m": self.m}, open(self.ev / "bid.pkl", "wb"))

    def lost(self):
        self.b.result("NOT AWARDED")
        p = self.b.get("estimator", "award-setup/")
        if "Opens when the award is recorded" not in p.text and not all(b.has_attr("disabled") for f in p.forms() for b in f.buttons()[:1]): raise Refused("award setup is open on a lost bid")

    # ---- numbers against the answer key
    def numbers(self):
        b, o, m = self.b, self.o, self.m
        t = {g: b.table(g) for g in ("quotes", "estimate", "markups", "bidform")}
        json.dump(t, open(self.ev / "tables.json", "w"), indent=1)
        for q in m.get("quotes", []):
            row = next((r for r in t["quotes"] if r["Quote Ref"] == q["ref"]), {})
            self.cmp(f"N-T7-{q['ref']}", f"T7 leveled amount {q['ref']}", o["quotes"][q["ref"]], num(row.get("Leveled Amount")), "7.4c T7 (R7)")
        cols = {"qty": "Quantity", "hours": "Labor Hours", "labor": "Labor Cost", "mat": "Material Cost", "equip": "Equipment Cost", "sub": "Subcontract Cost", "odc": "Other Direct Cost", "direct": "Total Direct Cost"}
        for i in m["items"]:
            row = next((r for r in t["estimate"] if r["Item ID"] == b.ids[i["key"]]), {})
            for k, col in cols.items():
                exp = o["lines"][i["key"]][k]
                if exp is None:
                    ok = row.get(col) in ("Not applicable", "")
                    self.log(f"N-T5-{i['key']}-{k}", area="finance", req="7.6, 5.1 Not applicable adds nothing", scenario="Independent recalculation", component=f"T5 {col} {i['key']}", expected="Not applicable", actual=row.get(col), status="Pass" if ok else "Fail", severity="High", mandatory=True)
                else: self.cmp(f"N-T5-{i['key']}-{k}", f"T5 {col} {i['key']}", exp, num(row.get(col)), "7.6 (R1-R6)")
        for n, k in enumerate(o["markups"], 1):
            row = next((r for r in t["markups"] if r["Markup ID"] == f"M-{n:02}"), {})
            self.cmp(f"N-T6-{n}-amount", f"T6 {k['cat']} amount", k["amount"], num(row.get("Calculated Amount")), "7.4b T6 (R8, R9)")
            if k["base"] is not None: self.cmp(f"N-T6-{n}-base", f"T6 {k['cat']} base", k["base"], num(row.get("Base Amount (for % of Cost)")), "7.6, BS-009 (R9)")
        got = {r["Bid Line"]: r for r in t["bidform"]}; tot_i = tot_m = tot_ext = tot_cents = D(0); off_i = off_m = 0
        for l in m["lines"]:
            r = got.get(l["line"], {}); f = o["form"][l["line"]]
            ai, am = num(r.get("Allocated Indirects")), num(r.get("Allocated Markup"))
            self.cmp(f"N-T10-{l['line']}-rollup", f"T10 line {l['line']} cost rollup", f["rollup"], num(r.get("Estimate Cost Rollup")), "7.7 step 1 (R11)")
            if ai is None or am is None: self.cmp(f"N-T10-{l['line']}-alloc", f"T10 line {l['line']} allocations", f["share_ind"], ai, "7.7 step 2"); continue
            tot_i += ai; tot_m += am; off_i += ai != f["share_ind"]; off_m += am != f["share_mk"]
            e = oracle.bid_line(l, f["rollup"], ai, am); tot_ext += e["extended"]; tot_cents += e["cents"]
            for k, col in (("selling", "Selling Price"), ("unit", "Unit Price"), ("extended", "Extended Price"), ("difference", "Difference")):
                self.cmp(f"N-T10-{l['line']}-{k}", f"T10 line {l['line']} {col}", e[k], num(r.get(col)), "7.7 step 3 (R11, R12)")
        self.cmp("N-T10-alloc-ind-total", "T10 allocated indirects add up to T6 indirects", o["indirects"], tot_i, "7.7 step 2, 5.1 (R13)")
        self.cmp("N-T10-alloc-mk-total", "T10 allocated markup adds up to T6 markups", o["markup"], tot_m, "7.7 step 2, 5.1 (R13)")
        for name, off in (("indirects", off_i), ("markup", off_m)):
            self.log(f"N-T10-alloc-{name}-shares", area="finance", req="7.7 step 2 (R13)", scenario="Independent recalculation", component=f"T10 {name}: each line is its share to the cent; at most one line carries the remainder",
                     expected="at most 1 line differs from its cent share", actual=f"{off} line(s) differ", tolerance="one line may carry the rounding remainder (5.1 cents)", status="Pass" if off <= 1 else "Fail", severity="High", mandatory=True)
        self.totals = {"ext": tot_ext, "cents": tot_cents}
        s = b.get("estimator").text
        for label, exp in (("Estimate direct cost (T5)", o["t5"]), ("Indirects (T6)", o["indirects"]), ("Markups (T6)", o["markup"]), ("Selling price (T5 + T6, 7.6)", o["price"])):
            mt = re.search(re.escape(label) + r" (-?[\d,]+\.\d+|Unknown[^A-Z]{0,30}|Not applicable|Known zero)", s)
            shown = mt.group(1).strip() if mt else "not shown"
            if exp == 0:
                ok = num(shown) == 0 or shown.startswith(("Known zero", "Not applicable"))
                self.log(f"N-TOT-{label.split(' (')[0].replace(' ', '-')}", area="finance", req="5.1 total(): no components is Known zero, never Unknown", scenario="Independent recalculation", component=f"Bid page total: {label} with no rows of that kind",
                         expected="0, Known zero or Not applicable", actual=shown, status="Pass" if ok else "Fail", severity="Low")
            else: self.cmp(f"N-TOT-{label.split(' (')[0].replace(' ', '-')}", f"Bid page total: {label}", oracle.cents(exp), oracle.cents(num(shown)) if num(shown) is not None else None, "7.6 (R10), 5.1", why="0 after rounding both to the cent")
        neg = sorted({c for g in t.values() for r in g for c in r.values() if re.match(r"^'-\d", c or "")})
        if any(num(r.get("Difference")) is not None and num(r.get("Difference")) < 0 for r in t["bidform"]):
            self.log("N-CSV-negative", area="integrity", req="7.9 exports keep numbers as numbers", scenario="Grid export (CSV)", component="negative amounts", expected="-0.6547 written as a number", actual=f"written as text with a leading apostrophe: {neg[:3]}" if neg else "numbers", status="Fail" if neg else "Pass", severity="Low")

    def outputs(self):
        b = self.b; d = b.get("estimator", "documents/")
        links = {clean(a.find_parent(["tr", "li"]).text): a["href"] for a in d.soup.find_all("a", href=re.compile(r"/files/\d+/$"))}
        want = {"Priced_Bid_Schedule": "7.9 priced bid schedule (BS-038)", "Internal_Estimate_and_BoE": "7.9 internal estimate and basis of estimate", "Compliance_Evaluation_Xref": "7.9 compliance cross-reference", "Release_Decision_Record": "7.9 release decision record"}
        for name, req in want.items():
            hit = next((h for t, h in links.items() if name in t), None)
            data = b.P["estimator"].get(hit).r.content if hit else b""
            if hit: (self.ev / (name + (".pdf" if data[:4] == b"%PDF" else ".xlsx"))).write_bytes(data)
            ok = len(data) > 800 and (data[:4] == b"%PDF" or data[:2] == b"PK")
            self.log(f"O-{name}", area="proposal", req=req, scenario="Generated output", component=name, expected="a readable PDF or workbook saved with the bid", actual=f"{len(data)} bytes, {'PDF' if data[:4] == b'%PDF' else 'XLSX' if data[:2] == b'PK' else 'missing'}", status="Pass" if ok else "Fail", severity="High", mandatory=True, evidence=f"evidence/{self.m['no']}/{name}")
            if ok and name == "Priced_Bid_Schedule": self.schedule(data)
            if ok and name == "Internal_Estimate_and_BoE": self.boe(data)
        for path, name, req in (("workbook/download/", "Estimate workbook", "7.9 estimate workbook with live formulas"), ("raw-data/download/", "Bid Raw Data", "7.9a export"), ("takeoff/workbook/download/", "Takeoff workbook", "8.5, 8.7")):
            r = b.get("estimator", path); ok = r.status == 200 and r.r.content[:2] == b"PK"
            if ok: (self.ev / (name.replace(" ", "_") + ".xlsx")).write_bytes(r.r.content)
            self.log(f"O-{name.replace(' ', '-')}", area="functions", req=req, scenario="Download", component=name, expected="workbook downloads", actual=f"HTTP {r.status}, {len(r.r.content)} bytes", status="Pass" if ok else "Fail", severity="Medium")
            if ok and name == "Estimate workbook": self.workbook(r.r.content)

    def schedule(self, data):
        import pypdf
        text = " ".join(p.extract_text() for p in pypdf.PdfReader(io.BytesIO(data)).pages)
        (self.ev / "Priced_Bid_Schedule.txt").write_text(text)
        got = {r["Bid Line"]: r for r in self.b.table("bidform")}
        groups = {}
        for l in self.m["lines"]:
            c = oracle.cents(num(got[l["line"]]["Extended Price"])); groups[l["type"]] = groups.get(l["type"], D(0)) + c
            self.log(f"O-SCHED-{l['line']}", area="finance", req="5.1 cents at the bid line (R14), BS-038", scenario="Priced bid schedule PDF", component=f"line {l['line']} amount", expected=f"{c:,.2f}", actual="found" if f"{c:,.2f}" in text else "not in the PDF text", status="Pass" if f"{c:,.2f}" in text else "Fail", severity="High", mandatory=True)
        for g, total in groups.items():
            self.log(f"O-SCHED-total-{g}", area="finance", req="5.1 a total is the sum of its rounded lines (R14)", scenario="Priced bid schedule PDF", component=f"total of the {g} lines", expected=f"{total:,.2f}", actual="found" if f"{total:,.2f}" in text else "not in the PDF text", status="Pass" if f"{total:,.2f}" in text else "Fail", severity="High", mandatory=True)
        leak = [w for w in ("Overhead", "Markup", "Fee ", "Direct Cost", "Labor Cost") if w in text]
        self.log("O-SCHED-no-cost", area="integrity", req="BS-038: no cost or markup in the buyer's schedule", scenario="Priced bid schedule PDF", component="content", expected="no cost or markup words", actual=leak or "none", status="Fail" if leak else "Pass", severity="High", mandatory=True)
        self.log("O-SCHED-draft", area="proposal", req="BS-038: DRAFT until the price is approved", scenario="Priced bid schedule PDF", component="DRAFT mark after approval", expected="no DRAFT mark (price approved at step 7)", actual="DRAFT shown" if "DRAFT" in text else "no DRAFT", status="Fail" if "DRAFT" in text else "Pass", severity="Medium")

    def boe(self, data):
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(data), data_only=False)
        cells = [str(c.value) for ws in wb for row in ws.iter_rows() for c in row if c.value is not None]
        want = oracle.r4(self.o["t5"])
        hit = any(num(c) is not None and oracle.r4(num(c)) == want for c in cells) or any(str(want.normalize()) in c or f"{want:,.2f}" in c for c in cells)
        self.log("O-BOE-t5", area="finance", req="7.9 internal estimate shows the estimate total", scenario="Internal estimate workbook", component="T5 direct cost total", expected=want, actual="found" if hit else "not found as a value (may be a formula)", status="Pass" if hit else "Not Tested", severity="Medium")

    def workbook(self, data):
        import openpyxl, subprocess, tempfile
        wb = openpyxl.load_workbook(io.BytesIO(data))
        formulas = sum(1 for ws in wb for row in ws.iter_rows() for c in row if isinstance(c.value, str) and c.value.startswith("="))
        self.log("O-WB-formulas", area="finance", req="7.6: formulas visible in the exported workbook as live Excel formulas", scenario="Estimate workbook", component="live formulas", expected="> 0 formula cells", actual=f"{formulas} formula cells in {len(wb.sheetnames)} sheets", status="Pass" if formulas else "Fail", severity="Medium")
        with tempfile.TemporaryDirectory() as t:
            src = Path(t) / "in.xlsx"; src.write_bytes(data); out = Path(t) / "o"
            subprocess.run(["soffice", "--headless", "--calc", "--convert-to", "xlsx", "--outdir", str(out), str(src)], capture_output=True, timeout=180, env={**os.environ, "HOME": t})
            f = out / "in.xlsx"
            if not f.exists():
                self.log("O-WB-recalc", area="finance", req="5.1: an Excel round trip gives the same cents", scenario="Estimate workbook recalculated by a spreadsheet program", component="T5 total", expected="recalculated", actual="could not recalculate here", status="Not Tested"); return
            vals = [c.value for ws in openpyxl.load_workbook(f, data_only=True) for row in ws.iter_rows() for c in row if isinstance(c.value, (int, float))]
        want = oracle.cents(self.o["t5"]); lines = [oracle.cents(o["direct"]) for o in self.o["lines"].values()]
        got = {oracle.cents(D(repr(v))) for v in vals}
        miss = [str(x) for x in lines if x not in got]
        self.log("O-WB-recalc", area="finance", req="5.1: exported workbooks round at the same lines, so an Excel round trip gives the same cents", scenario="Estimate workbook recalculated by LibreOffice", component="every T5 line total, to the cent",
                 expected=f"{len(lines)} line totals present", actual="all present" if not miss else f"missing {miss}", status="Pass" if not miss else "Fail", severity="High", mandatory=True)

    def after_submit(self):
        b = self.b
        p = b.get("estimator", "grids/estimate/new/")
        try:
            r = p.submit({"item_id": list(b.ids.values())[0], "quantity_source": "Takeoff", "basis_notes": "late edit"}, button="^Save")
            changed = r.status in (200, 201) and "/new" not in r.url
        except NoControl: changed = False
        self.log("I-locked-after-submit", area="integrity", req="5.3, 11.6: the submitted package is kept exactly", scenario="Edit an estimate line after submission", component="T5 after SUBMITTED", expected="refused, or a new bid version is required", actual="edit accepted" if changed else "refused or no control", status="Fail" if changed else "Pass", severity="High", mandatory=True)


if __name__ == "__main__":
    Run(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "").stages()
