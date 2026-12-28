"""Takes one bid from start to closeout through the pages. Each stage calls the pages a person would use; each step's
result is judged from what the page then shows, and logged. No BidSuite code is imported."""
from company import *
import docs
from decimal import Decimal as D


class Bid:
    def __init__(self, ppl, m, log):
        self.P, self.m, self.log, self.files, self.ids = ppl, m, log, {}, {}
        self.quick = False; self.pasted = None   # quick: use the pages that save several things at once (B161)

    # ---- small helpers
    def u(self, path=""): return f"/bids/{self.id}/{path}"
    def get(self, who, path=""): return self.P[who].get(self.u(path))
    def row(self, grid, values, who="estimator", row_id=None):
        if self.pasted is not None and not row_id: self.pasted.setdefault(grid, []).append(values); return None
        pg = self.get(who, f"grids/{grid}/" + (f"rows/{requests.utils.quote(row_id)}/" if row_id else "new/"))
        p = pg.submit(values, button="^Save")
        if p.status != 200 or (row_id is None and p.url.rstrip("/").endswith("/new")): raise Refused(f"{grid}: {p.messages()[:6] or p.text[:400]}")
        return p
    def paste(self):
        """The rows gathered since self.pasted was set, pasted grid by grid as from a spreadsheet."""
        import csv, io
        rows, self.pasted = self.pasted, None
        for grid, found in rows.items():
            heads = list(dict.fromkeys(k for r in found for k in r)); out = io.StringIO()
            csv.writer(out, delimiter="\t", lineterminator="\n").writerows([heads] + [[r.get(h, "") for h in heads] for r in found])
            p = self.do("estimator", f"grids/{grid}/paste/", {"rows": out.getvalue()}, button="Add the rows")
            if p.url.rstrip("/").endswith("/paste"): raise Refused(f"{grid} rows not added: {p.messages()[:4]}")
    def do(self, who, path, values=None, button=None, **kw):
        p = self.get(who, path).submit(values or {}, button=button, **kw)
        if p.status not in (200, 201): raise Refused(f"HTTP {p.status} {path}: {p.messages()[:12] or p.text[:500]}")
        return p
    def step(self, n):
        if self.quick and re.search(r"in_progress|accepted", self.state(n)): return   # started with the others
        if self.quick:
            try: self.do("estimator", "", button="Start all"); return
            except NoControl: pass
        self.do("estimator", "", button="Start this step", action=rf"/steps/{n}/start/")
    def accept(self, who, n, evidence="01_Solicitation.pdf", kind="step", **extra):
        p = self.P[who].get("/approvals/")
        w = lambda f: f.node.find("input", attrs={"name": "item"}) is not None and f.node.find("input", attrs={"name": "item"})["value"] == f"{self.id}:{kind}:{n}" and "return_reason" not in f.fields()
        p = p.submit({"evidence": self.files[evidence], **extra}, where=w)
        bad = [t for t in (clean(x.text) for x in p.soup.select("p.error,.errorlist")) if t]
        if p.status != 200 or bad: raise Refused(f"accept {n} by {who}: HTTP {p.status} {bad[:4]}")
        return p
    def state(self, n):
        t = self.get("estimator").soup.find(id=f"step-{n}")
        return clean(t.text) if t else ""

    # ---- stages
    def start(self):
        """The bid-start wizard. One person starts one bid at a time (a lock keeps parallel test runs apart; see BS-056)."""
        import fcntl
        with open(HOME / "wizard.lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX); return self._start()

    def _start(self):
        m, e = self.m, self.P["estimator"]
        p = e.get("/bids/new/").submit(button="A construction bid")
        self.due = TODAY + dt.timedelta(m.get("due_days", 30))
        p = need(p.submit({"bid_no": m["no"], "project_id": m["no"] + "-SOL", "name": m["name"], "location": m["location"], "owner_agency": m["owner"], "business_unit": UNIT,
            "role": m["role"], "procurement_phase": m["phase"], "price_required": "default", "due_date": str(self.due), "due_time": "14:00", "due_tz": "America/New_York"}))
        if "/parties/" in p.url: p = need(p.submit({"row-0-prime_name": "SAMPLE Defense Prime LLC", "row-0-scope_offered": m["sow"][:150]}, button="^Next$"))
        r = {"funding_source": m["funding"], "q1_buyer": m["owner"], "q2_selection": m["selection"], "q3_delivery": m["delivery"], "q3_ordering": m.get("ordering", ""), "q4_payment": m["payment"],
             "evaluated_price_rule": m["eval_rule"] + " (Section M)", "naics_code": m["naics"], "set_aside_type": m.get("set_aside", "None"), "subcontracting_plan_required": m.get("subplan", "No")}
        if m.get("defense"): r |= {"defense_buyer": "on", "dfars_clauses": "on"}
        p = need(p.submit(r)); p = need(p.submit({"categories": m.get("categories", ["Proprietary quotes"])}))
        ids = list(dict.fromkeys(self.P[k].pk for k in ("manager", "contracts", "compliance", "reviewer", "quality")))   # a person is ticked once
        if "/team" not in p.url: raise Refused(f"wizard is at {p.url}: {p.messages()}")
        p = need(p.submit({"second_reviewer": self.P["reviewer"].pk, "pricing_approver": self.P["pricing"].pk, "authorized_official": self.P["official"].pk, "members": ids}))
        if not re.search(r"/bids/[0-9a-f-]{36}/$", p.url): raise Refused(f"bid not started: {p.url} {p.messages()}")
        self.id = p.url.split("/")[4]; return p

    def upload(self, name, data, cats=(), who="estimator"):
        p = self.do(who, "files/upload/", {"category": list(cats), "attest_unclassified": "yes"}, button="Upload", files={"file": (name, data, "application/pdf")})
        d = self.get(who, "documents/")
        a = [x for x in d.soup.find_all("a", href=re.compile(r"/files/\d+/$")) if name in clean(x.find_parent(["tr", "li"]).text if x.find_parent(["tr", "li"]) else x.text)]
        if not a: raise Refused(f"{name} is not on Documents after upload: {p.messages()}")
        self.files[name] = re.search(r"/files/(\d+)/", a[-1]["href"]).group(1); return p

    def data_approval(self):
        c = "compliance"; p = self.get(c, "data-handling/")
        if "CUI" in self.m.get("categories", []):
            self.do("estimator", "data-handling/", {"controlled_by": "SAMPLE Defense Agency", "controlled_by_office": "SAMPLE Program Office", "categories": "CTI (sample)", "dissemination": "FEDCON (sample)", "poc": "SAMPLE POC, 555-0100", "source": "Prime contract marking instructions (sample)"}, button="Save the designation")
        f = p.find_form("Save the ticks")[0]
        self.do(c, "data-handling/", {"tick": [n.get("value") for n in f.fields()["tick"]]}, button="Save the ticks")
        return self.do(c, "data-handling/", button="Approve")

    def bid_type(self): return self.do("contracts", "bid-type/", {"bid_type": self.m["bid_type"]}, button="Confirm")

    def documents(self):
        found = {n: d for n, d in docs.package(self.m).items() if "Amendment" not in n}
        if self.quick:   # all the plain files in one upload, the quotes in another
            for cats, part in ((["Proprietary quotes"], {n: d for n, d in found.items() if n.startswith("Quote_")}), ([], {n: d for n, d in found.items() if not n.startswith("Quote_")})):
                if not part: continue
                self.do("estimator", "files/upload/", {"category": cats, "attest_unclassified": "yes"}, button="Upload", files={"file": [(n, d, "application/pdf") for n, d in part.items()]})
                d = self.get("estimator", "documents/")
                for n in part:
                    a = [x for x in d.soup.find_all("a", href=re.compile(r"/files/\d+/$")) if n in clean(x.find_parent(["tr", "li"]).text if x.find_parent(["tr", "li"]) else x.text)]
                    if not a: raise Refused(f"{n} is not on Documents after the upload")
                    self.files[n] = re.search(r"/files/(\d+)/", a[-1]["href"]).group(1)
        else:
            for n, d in found.items(): self.upload(n, d, ["Proprietary quotes"] if n.startswith("Quote_") else [])
        if self.quick: self.pasted = {}
        for i, (f, t, rank) in enumerate([("01_Solicitation.pdf", "Solicitation", 1), ("02_Drawings_and_Schedules.pdf", "Drawings", 2)], 1):
            self.row("documents", {"doc_id": f"D-{i:03}", "attachment": self.files[f], "file_name": f, "title": t, "document_type": t, "revision": "0", "issue_date": str(TODAY - dt.timedelta(10)), "date_received": str(TODAY - dt.timedelta(9)),
                "received_from": self.m["owner"], "precedence_rank": str(rank), "pages_reviewed": "All", "vector_or_raster": "Vector", "readability_status": "Readable", "marking": "None"})
        if self.quick: self.paste()
        self.log("documents", "registered")

    def solicitation(self):
        if self.quick: self.pasted = {}
        for i, r in enumerate(self.m["reqs"], 1):
            self.row("compliance", {"req_id": f"R-{i:03}", "business_unit": UNIT, "source_doc_id": "D-001", "section_page_clause": r["ref"], "obligation": r["text"], "due_phase": r.get("phase", "With Offer"), "applicability": "Applicable",
                "rationale": "Stated in the solicitation", "information_category": "None", "responsible_role": "Bid Manager", "responsible_person": self.P["manager"].pk, "proof_required": "In the offer", "destination": "Volume", "status": "Closed",
                "reviewer": self.P["contracts"].pk, "review_date": str(TODAY)})
        tz = {"due_tz": "America/New_York", "controlling_source": "Section L"}
        for i, (ev, days, t) in enumerate([("Questions Due", 12, "16:00"), ("Quote Cutoff", 6, "17:00"), ("Price Approval", 3, "12:00"), ("Addenda Check", 1, "10:00"), ("Sign-off", 1, "15:00"), ("Delivery", 0, "14:00")], 1):
            self.row("calendar", {"event_id": f"C-{i:02}", "event": ev, "due_date": str(self.due - dt.timedelta(days)), "due_time": t, "owner": self.P["estimator"].pk, "status": "Planned", **tz})
        if self.quick: self.paste()

    def takeoff(self):
        e, m = "estimator", self.m
        T = "takeoff/intake/"
        self.do(e, T, {"units": "Imperial"}, button="Open the intake")
        ans = {"q_scope": m["sow"], "q_role": m["role"], "q_basics": m["name"], "q_units_standard": "Imperial, SAMPLE standard", "q_waste_rounding": "Waste by unit, no rounding", "q_specifications": m["spec"],
               "q_alternates": "See the price schedule", "q_detail_level": "Line by line", "q_output": "Workbook"}
        self.do(e, T, ans, button="Save answers")
        self.do(e, T, {"units": "Imperial", "scope_included": m["sow"], "scope_excluded": "None", "tolerance": "2"}, button="^Save$")
        for pk in m["packages"]: self.do(e, T, {"prefix": pk["prefix"], "scope_description": pk["desc"], "inclusions": pk["desc"], "exclusions": "None"}, button="Add package")
        for unit, w in m.get("waste", {}).items(): self.do(e, T, {"package": "", "unit": unit, "waste": w}, button="Save waste factor")
        self.do(e, T, button="Complete intake")
        R = "takeoff/register/"
        self.do(e, R, button="Add to the Sheet Register", where=lambda f: f.node.find("input", attrs={"name": "file"}) is not None and f.node.find("input", attrs={"name": "file"})["value"] == self.files["02_Drawings_and_Schedules.pdf"])


    def takeoff_lines(self):
        e, m = "estimator", self.m
        R = "takeoff/register/"
        self.do(e, R, {"sheet_number": "M-101", "title": "Drawings and schedules", "discipline": "Mechanical", "revision": "0", "sheet_date": str(TODAY - dt.timedelta(10))}, button="^Save$")
        for at in range(0, len(m["items"]), 10):   # the grid opens with ten rows
            v = {}
            for r, i in enumerate(m["items"][at:at + 10], 1):
                v |= {f"r{r}-c{c}": x for c, x in {1: "0", 2: i["pkg"], 4: i["desc"], 5: "SAMPLE", 7: i.get("spec", "SAMPLE spec"), 9: "M-101", 11: "Area 1", 12: "Schedule", 13: i["raw_qty"], 14: i["unit"], 15: i.get("formula", i["raw_qty"]), 19: "High", 21: i["key"]}.items()}
            p = self.do(e, "takeoff/grid/", v, button="Save rows")
        reg = self.get(e, R)   # a long item list runs over more pages: say those pages are not measured
        for w in [dict(f.defaults()).get("sheet") for f in reg.forms() if any(f.label(x) == "Save progress" for x in f.buttons())][1:]:
            self.do(e, R, {"progress": "Not used", "reason": "SAMPLE: list continued from page 1"}, button="Save progress", where=lambda g, w=w: dict(g.defaults()).get("sheet") == w)
        self.read_item_ids(); return p

    def read_item_ids(self):
        t = self.get("estimator", "takeoff/")
        for i in self.m["items"]:
            hit = [re.search(r"[A-Z]+-\d{4}(?:-[A-Z]+)?", clean(tr.text)) for tr in t.soup.find_all("tr") if clean(i["desc"]) in clean(tr.text)]
            if not hit or not hit[0]: raise Refused(f"no Item ID shown for {i['desc']}")
            self.ids[i["key"]] = hit[0].group(0)

    def checklist(self):
        p = self.get("estimator", "takeoff/qa/")
        if self.quick:
            v = {k: x for pk in self.m["packages"] for c in range(1, 10) for k, x in ((f"answer|{pk['prefix']}|EM-0{c}", "NotApplicable"), (f"detail|{pk['prefix']}|EM-0{c}", "SAMPLE: none in this scope"))}
            need(p.submit(v, button="Save these answers"))
        for pk in [] if self.quick else self.m["packages"]:
            for c in range(1, 10):
                p = p.submit({"answer": "NotApplicable", "reason": "SAMPLE: none in this scope"}, button="^Save$", where=lambda f: dict(f.defaults()).get("package") == pk["prefix"] and dict(f.defaults()).get("code") == f"EM-0{c}")
                need(p)
        if "NOT READY FOR QUOTING" in self.get("estimator", "takeoff/").text.split("Enter lines")[0].replace("Stored status: DRAFT, NOT READY FOR QUOTING", ""): raise Refused("takeoff is not READY FOR QUOTING: " + self.get("estimator", "takeoff/qa/").text[300:900])

    def scope(self):
        m = self.m
        for pk in m["packages"]:
            perf = {i["perf"] for i in m["items"] if i["pkg"] == pk["prefix"]}
            self.row("trade-packages", {"package_id": "TP-" + pk["prefix"], "title": pk["desc"], "scope_description": pk["desc"], "performer": perf.pop() if len(perf) == 1 else "Mixed", "make_or_buy_basis": "Company capability"})
        for i in m["items"]:
            who = "Company" if i["perf"] == "Self-perform" else "Sub"
            self.row("scope-assignments", {"item_id": self.ids[i["key"]], "package_id": "TP-" + i["pkg"], "performer": i["perf"], "furnish": who, "install": who, "test": who, "warrant": who, "basis": "SAMPLE scope decision"})

    def quotes(self):
        m = self.m
        for n, q in enumerate(m.get("quotes", []), 1):
            q["level"] = f"L-{n:02}"
            self.row("quotes", {"level_id": q["level"], "item_id": self.ids[q["item"]], "work_package": "SAMPLE", "bidder": q["bidder"], "internal_quote": "N", "quote_ref": q["ref"], "quote_date": str(TODAY), "as_of": str(TODAY), "expires": q["expires"],
                "original_amount": q["amount"], "original_attachment": self.files[f"Quote_{q['ref']}.pdf"], "scope_in": q["scope"], "freight": q["freight"] if q["freight"] != "0" else "Known zero: delivered price", "tax": q["tax"] if q["tax"] != "0" else "Known zero: tax included in quote",
                "bond": "Not applicable: no bond asked", "addenda_ack": "0001" if m.get("amendment") else "none", "lead_time": "6 weeks", "sam_exclusion_check_date": str(TODAY), "selected": "Y" if q.get("selected", True) else "N",
                "selection_reason": "Only complete quote" if q.get("selected", True) else ""})
            for k, (d, a) in enumerate(q.get("adjust", []), 1): self.row("level-adjustments", {"adj_id": f"A-{n}{k}", "level_id": q["level"], "description": d, "amount": a, "basis": "SAMPLE levelling"})

    def estimate(self):
        m = self.m; NA = "Not applicable: not used on this line"
        for i in m["items"]:
            q = next((q for q in m.get("quotes", []) if q["item"] == i["key"] and q.get("selected", True)), None)
            v = {"item_id": self.ids[i["key"]], "business_unit": UNIT, "bid_item": i["line"], "description": i["desc"], "quantity_source": "Takeoff", "estimator": self.P["estimator"].pk, "confidence": "High", "basis_notes": "SAMPLE basis"}
            v |= {"prod_rate": i.get("prod") or NA, "mat_unit_cost": i.get("mat") or NA, "equip_hours": i.get("eqh") or NA, "equip_rate": i.get("eqr") or NA, "sub_cost": NA, "odc": i.get("odc") or NA}
            if i.get("prod"): v |= {"wage_class": i["wage"], "prod_basis": "SAMPLE history", "wage_decision": m.get("wd_cite", "")}
            if q: v |= {"sub_level_id": q["level"], "sub_cost": q["leveled"]}
            self.row("estimate", v)

    def markups(self):
        for n, k in enumerate(self.m["markups"], 1):
            v = {"markup_id": f"M-{n:02}", "category": k["cat"], "basis": k["basis"], "applies_to": "All lines", "rate": k["rate"], "on_cost_or_margin": k.get("on", "Markup on Cost"), "source_approval": "SAMPLE company rates"}
            if k["basis"] == "% of Cost": v["base_from"] = k["base"]
            if k["basis"] == "Per Duration": v |= {"duration": k["duration"], "duration_unit": k["unit"]}
            self.row("markups", v)

    def bidform(self):
        for l in self.m["lines"]:
            up = l["kind"] == "UP"
            v = {"bid_line": l["line"], "bid_item": l["line"], "form": "Section B", "description": l["desc"], "unit": l.get("unit", "LS"), "unit_rate_basis": "SellingPriceOverOwnerQty" if up else "LumpSumLine", "rounding_rule": "0.01", "line_type": l["type"], "in_evaluated_total": "Y"}
            if up: v |= {"owner_qty": l["owner_qty"], "internal_qty": l.get("internal_qty", l["owner_qty"])}
            self.row("bidform", v)
        self.do("estimator", "grids/bidform/", {"method": "In proportion to Estimate Cost Rollup"}, button="^Apply$")
        self.snapshot("priced")

    # ---- reading back what BidSuite shows
    def table(self, grid, who="estimator"):
        out, page = [], 1
        while True:
            s = self.get(who, f"grids/{grid}/export/" if page == 1 else "")
            import csv, io
            return list(csv.DictReader(io.StringIO(s.r.content.decode("utf-8-sig"))))

    def snapshot(self, name):
        self.shots = getattr(self, "shots", {}); self.shots[name] = {g: self.table(g) for g in ("estimate", "markups", "bidform", "quotes")}
        self.shots[name]["summary"] = self.get("estimator").text

    def inputs(self):
        """Pricing inputs (G-4), regulation baseline and checks (G-6), wage decision (G-5), release inputs (G-7)."""
        m, e, c = self.m, "estimator", "contracts"
        if self.m["payment"] != "Cost proposal": self.do(e, "pricing-inputs/", self.pricing_values(), button="Save the pricing inputs")
        self.do(e, "pricing-inputs/", {"treatment": "Taxable", "tax_source": "SAMPLE tax note"}, button="Save the tax")
        self.do(c, "regulation-baseline/", {"basis": "Codified FAR and DFARS", "clause_dates": "SAMPLE clause dates", "source_ref": "Section I"}, button="Record the regulation baseline")
        if self.m.get("cmmc"):
            self.do("contracts", "regulatory-checks/", {"subject_type": "CMMCLevel", "citation": "CMMC level required (252.204-7021, sample)", "material": "Y"}, button="Add a check")
        if self.m.get("guarantee"):
            self.do("contracts", "regulatory-checks/", {"subject_type": "Threshold", "citation": "Bid guarantee percentage (52.228-1, sample)", "req_id": self.guarantee_req(), "material": "Y"}, button="Add a check")
        self.verify_checks()
        self.release_inputs()

    def pricing_values(self):
        p = self.get("estimator", "pricing-inputs/"); f = p.find_form("Save the pricing inputs")[0]; v = {}
        terms = self.m["terms"]
        if terms == "gmp":
            o = self.oracle; g = {r["cat"]: r["amount"] for r in o["markups"]}
            amt = lambda x: str(x) if x else "Known zero: none in this GMP"
            gc = sum(r["amount"] for r in o["markups"] if r["cat"] not in ("Overhead", "Fee", "Contingency"))
            terms = {"gmp.cost_of_work": str(o["t5"]), "gmp.general_conditions": amt(gc), "gmp.fee": amt(o["markup"]), "gmp.allowances": "Known zero: no allowances in this GMP",
                     "gmp.contingency": amt(g.get("Contingency", 0)), "gmp.contingency_owner": "Contractor", "design_basis.drawing_set": "SAMPLE 100% drawings", "design_basis.revision": "0", "design_basis.maturity": "100 percent"}
        for k in f.fields():
            if k in ("csrfmiddlewaretoken", "action"): continue
            hit = next((x for n, x in terms.items() if n in k and not k.startswith("source__")), None)
            if hit is not None and not k.startswith("source__"): v[k] = hit
        for k in f.fields():
            tail = k.split("__", 1)[-1]
            if k.startswith("source__") and any(x.split("__", 1)[-1] == tail for x in v): v[k] = "Solicitation Section B"
        return v

    def verify_checks(self):
        for _ in range(40):
            p = self.get("contracts", "regulatory-checks/")
            todo = [a["href"] for a in p.soup.find_all("a", href=re.compile(r"/regulatory-checks/[0-9a-f-]{36}/$")) if a["href"] not in getattr(self, "seen_checks", set())]
            if not todo: return
            self.seen_checks = getattr(self, "seen_checks", set()) | {todo[0]}
            q = self.P["contracts"].get(todo[0])
            f = q.find_form("verif|save|record")[0]; v = {}
            for k in f.fields():
                if k == "official_source": v[k] = "eCFR"
                elif k == "section": v[k] = "SAMPLE 1.1"
                elif k == "url": v[k] = "https://www.ecfr.gov/current/title-48"
                elif k == "applies": v[k] = "Yes"
                elif k == "rationale": v[k] = "SAMPLE: checked for the validation only"
                elif k in ("verified_value", "value"): v[k] = "SAMPLE unit price book 2026" if "JOC book" in q.text else "90" if "interval" in q.text else "20" if "guarantee" in q.text else self.m.get("cmmc", "x") if "CMMC level" in q.text else "19000000"
                elif k in ("checked_date",): v[k] = str(TODAY)
            r = q.submit(v, button="verif|save|record")
            if r.status not in (200, 201): self.log("check refused", todo[0][-8:], r.messages()[:3])

    def release_inputs(self):
        m = self.m
        v = {"security_required": "Yes" if m.get("guarantee") else "No", "bid_validity_days": "60", "bid_validity_days_source": "Section L", "delivery_method": "Portal", "delivery_address": "SAMPLE portal (simulated)", "deadline_date": str(self.due), "deadline_time": "14:00",
             "deadline_tz": "America/New_York", "reps_certs_current": "Yes", "reps_certs_checked_date": str(TODAY), "cmmc_required": m.get("cmmc", "None")}
        if m.get("cmmc"): v |= {"flowdowns_confirmed": "Confirmed against the prime's flowdown list (sample)", "sprs_assessment_date": str(TODAY - dt.timedelta(60))}
        if m.get("guarantee"): v |= {"bid_security_type": "Bid bond (SF 24)", "surety": "SAMPLE Surety", "penal_pct": "20", "penal_pct_source": "Section L", "guarantee_rule": "Percentage", "guarantee_req_id": self.guarantee_req(), "guarantee_pct": "20", "guarantee_pct_source": "Section L"}
        return self.do("estimator", "release-inputs/", v, button="Save the release inputs")

    def guarantee_req(self):
        return next(f"R-{i:03}" for i, r in enumerate(self.m["reqs"], 1) if "guarantee" in r["text"])

    def steps_0_to_6(self):
        self.fascsa()
        who = {0: "compliance", 1: "manager", 2: "estimator", 3: "contracts", 4: "estimator", 5: "estimator", 6: "estimator"}
        for n in range(7):
            self.step(n); self.accept(who[n], n, **({"decision": "Bid"} if n == 1 else {}))

    def differences(self):
        """Unit prices that round leave a small difference; the Pricing Approver approves each on the bid form page."""
        n = 0
        while True:
            p = self.get("pricing", "grids/bidform/")
            try: f, _ = p.find_form("Approve this difference")
            except NoControl: return n
            line = dict(f.defaults())["bid_line"]
            cat = "BuyerRounding" if next(l for l in self.m["lines"] if l["line"] == line).get("internal_qty") in (None, next(l for l in self.m["lines"] if l["line"] == line).get("owner_qty")) else "OwnerVsInternalQuantity"
            r = p.submit({"category": cat, "explanation": "SAMPLE: unit price rounded to the cent", "evidence": self.files["01_Solicitation.pdf"]}, button="Approve this difference")
            if "is approved" not in r.alltext: raise Refused(f"difference on {line}: {r.messages()[:4]}")
            n += 1

    def review_price(self):
        self.step(7)
        self.accept("reviewer", 7, "20_Release_Evidence.pdf", kind="review")
        self.accept("pricing", 7, "20_Release_Evidence.pdf", kind="price")
        try: self.accept("official", 7, "20_Release_Evidence.pdf", kind="price")
        except NoControl: pass

    def wage_decision(self):
        w = self.m.get("wd")
        if not w:  # B148 (BS-058): the SAMPLE Contracts Lead records that none applies
            self.do("contracts", "wage-decisions/", {"reason": "SAMPLE: the solicitation cites no wage decision"}, button="No wage decision applies")
            return
        p = self.do("estimator", "wage-decisions/", {"identifier": w["id"], "issuing_authority": "Federal", "modification_no": "0", "locality": "SAMPLE County", "construction_type": "Building", "applies_to": "", "published_date": str(TODAY - dt.timedelta(20)), "source_url": "https://sam.gov/", "source_doc_id": "D-001"}, button="Add a wage decision")
        href = [a["href"] for a in self.get("estimator", "wage-decisions/").soup.find_all("a", href=re.compile(r"/wage-decisions/[0-9a-f-]{36}/$"))][-1]
        for c, b, f in w["rates"]:
            p = self.P["estimator"].get(href)
            need(p.submit({"classification": c, "base_rate": b, "base_rate_source": "SAMPLE WD page 1", "fringe": f, "fringe_source": "SAMPLE WD page 1"}, button="Add a classification rate"), c)
        need(self.P["estimator"].get(href).submit({"checked_date": str(TODAY)}, button="Record the check"))
        need(self.P["contracts"].get(href).submit({"authority": "SAMPLE: published for this county and work", "file_id": self.files["01_Solicitation.pdf"]}, button="Record the determination"))

    def package(self):
        self.step(8)
        rows = [("Signed offer form", "12_Signed_Offer.pdf", "Y", "Y"), ("Technical proposal", "10_Technical_Proposal.pdf", "N", "N"), ("Management proposal", "11_Management_Proposal.pdf", "N", "N")]
        for i, (t, f, sig, price) in enumerate(rows, 1):
            self.row("package", {"pkg_item_id": f"PK-{i:02}", "item": t, "volume": str(i), "format": "PDF", "copies": "1", "signature_required": sig, "signer": self.P["official"].pk if sig == "Y" else "", "prepared_by": self.P["estimator"].pk, "status": "Complete", "file": self.files[f], "is_price_item": price})
            self.row("package", {"checked_by": self.P["reviewer"].pk}, who="reviewer", row_id=f"PK-{i:02}")
        self.outputs()
        self.accept("estimator", 8, "12_Signed_Offer.pdf")

    def outputs(self):
        self.made = {}
        for kind in ("estimate-boe", "compliance-xref", "price-schedule", "release-record"):
            p = self.get("estimator", "outputs/")
            f = p.find_form(where=lambda f: dict(f.defaults()).get("kind") == kind)[0]
            r = p.submit({}, where=lambda f: dict(f.defaults()).get("kind") == kind)
            if r.status not in (200, 201): raise Refused(f"output {kind}: HTTP {r.status} {r.messages()[:3] or r.text[:200]}")
            self.made[kind] = r
        d = self.get("estimator", "documents/")
        self.out_files = {clean(a.text): a["href"] for a in d.soup.find_all("a", href=re.compile(r"/files/\d+/$"))}

    def release(self):
        ev = self.files["20_Release_Evidence.pdf"]; bad = []
        if self.quick:   # the same results, chosen on one page: the N/A ones by the Contracts Lead
            na = self.m.get("na", {}); passed = {f"result_{n:02}": "Pass" for n in range(1, 22) if n != 17 and f"{n:02}" not in na}
            sent = [("estimator", {"evidence": ev, **passed})] + ([("contracts", {k: v for c, why in na.items() for k, v in ((f"result_{c}", "N/A"), (f"reason_{c}", why))})] if na else [])
            for who, values in sent:
                p = self.do(who, "release-checks/", values, button="Save the results")
                bad += [clean(x.text)[:260] for x in p.soup.find_all(attrs={"role": "alert"}) if "Not saved" in x.text]
        for n in [] if self.quick else range(1, 22):
            c = f"{n:02}"
            if c == "17": continue
            na = self.m.get("na", {}).get(c)
            try: self.row("release", {"result": "N/A", "na_reason": na} if na else {"result": "Pass", "evidence": ev}, who="contracts" if na else "estimator", row_id=c)
            except (Refused, NoControl) as x: bad.append((c, str(x)[:260]))
        self.do("official", "status/", {"file": ev}, button="Record independent price")
        if bad: raise Refused("release checks refused: " + repr(bad))
        self.step(9); self.accept("official", 9, "12_Signed_Offer.pdf")

    def submit_bid(self):
        t = self.get("estimator").text
        if "READY" not in t[t.find("Status:"):][:120]: raise Refused("not ready: " + t[t.find("Status:"):][:500])
        self.do("official", "status/", {"file": self.files["21_Submission_Receipt.pdf"]}, button="Submit the bid")
        p = self.get("estimator")
        if "Submitted" not in p.alltext:   # keep what the page said instead, for diagnosis; the step still fails
            again = self.get("estimator").text
            raise Refused(f"'Submitted' not shown: page said {p.text[p.text.find('Status:'):][:200]!r}; read again: {again[again.find('Status:'):][:120]!r}")

    def fascsa(self):
        if self.m["bid_type"] not in ("Federal", "Defense"): return
        try: self.do("contracts", "regulatory-checks/", button="Add the FASCSA checks")
        except NoControl:
            if "Add the FASCSA checks" in self.get("contracts", "regulatory-checks/").text: raise
        self.verify_checks()
        self.do("contracts", "regulatory-checks/", {"searched_on": str(TODAY), "evidence": self.files["20_Release_Evidence.pdf"]}, button="Record the search")

    def award(self):
        """Award, contract record, bid-to-award differences with both approvals, bonds, acceptance (G-14)."""
        A = "award-setup/"; e = "estimator"
        self.result("AWARDED")
        self.row("documents", {"doc_id": "D-900", "attachment": self.files["31_Contract.pdf"], "file_name": "31_Contract.pdf", "title": "Contract", "document_type": "Contract", "revision": "0", "issue_date": str(TODAY), "date_received": str(TODAY), "received_from": self.m["owner"], "precedence_rank": "1", "marking": "None"})
        self.do(e, A, {"doc_id": "D-900"}, button="Link the document")
        self.do(e, A, {"contract_number": "SAMPLE-K-" + self.m["no"], "contract_type": self.m["contract_type"], "contract_start": str(TODAY + dt.timedelta(40)), "contract_start_source": "D-900 p.1", "contract_completion": str(TODAY + dt.timedelta(400)), "contract_completion_source": "D-900 p.1", "ld_rate": "250.00", "ld_rate_source": "D-900 p.2", "ld_rate_basis": "per calendar day"}, button="Save the contract record")
        self.do(e, A, {"area": "Options exercised", "submitted": "Options priced", "awarded": "Options not exercised at award", "owner": self.P[e].pk, "price_differs": "yes"}, button="Add the difference")
        self.do(e, A, {"kind": "Performance bond", "form": "SF 25", "due": str(TODAY + dt.timedelta(10)), "due_source": "D-900 p.3", "evidence": self.files["20_Release_Evidence.pdf"]}, button="Add the item")
        for who in ("manager", "pricing"):
            p = self.get(who, A); need(p.submit({}, button="^Approve"))
        self.do("contracts", A, button="Accept the contract terms")
        self.do("manager", A, button="Accept the award setup")

    def purchasing(self):
        self.do("estimator", "packages/", button="Start Purchasing")
        p = self.get("estimator", "packages/")
        self.pkgs = sorted({a["href"].rstrip("/").split("/")[-1] for a in p.soup.find_all("a", href=re.compile(r"/packages/[^/]+/$"))})
        self.buy_packages()

    # ---- Purchasing through the work pages (B152): the buyer's records, the approver's approval, the checks, release, closeout
    def work(self, who, section, title, values):
        return self.do(who, f"purchasing/{section}/", values, button="^" + re.escape(title) + "$")

    def checks_now(self, k):
        soup = self.get("estimator", f"packages/{k}/").soup
        return {int(tr["data-check"]): (tr["data-result"], clean(tr.find_all("td")[3].text)) for tr in soup.find_all("tr", attrs={"data-check": True})}

    def mark_check(self, who, k, no, how, reason, evidence=""):
        p = self.get(who, f"packages/{k}/")
        v = {"how": how, "reason": reason} | ({"evidence": self.files[evidence]} if evidence else {})
        need(p.submit(v, where=lambda f: dict(f.defaults()).get("check_no") == str(no)))

    def buy_packages(self):
        """Each package: suppliers and quotes, award record (a second person approves), the release checks, release,
        acceptance, waiver and payroll needs, close. Every value is SAMPLE."""
        S, E, today = "20_Release_Evidence.pdf", "estimator", str(TODAY)
        for k in self.pkgs:
            soup = self.get(E, f"packages/{k}/").soup
            items = [clean(li.text).split()[0] for li in soup.find(id="items").find_all("li")]
            self.work(E, "suppliers", "Add a supplier to the list", {"legal_name": f"SAMPLE {k} Sub LLC", "use_flag": "Use"})
            sel = self.get(E, "purchasing/suppliers/").soup.find("select", attrs={"name": "vendor_id"})
            vendor = next(o["value"] for o in sel.find_all("option") if f"SAMPLE {k} Sub LLC" in o.text)
            self.work(E, "suppliers", "Record a SAM.gov check you did", {"vendor_id": vendor, "registration": "Active", "exclusion": "None", "checked": today})
            for n, item in enumerate(items):
                for slot in (1, 2, 3):
                    who = {"supplier_name": f"SAMPLE {k} Sub LLC", "vendor_id": vendor} if slot == 1 else {"supplier_name": f"SAMPLE Bidder {slot}", "fallback_reason": "Too few suppliers"}
                    self.work(E, "suppliers", "Enter a supplier quote", {"item_id": item, "slot": str(slot), "evidence_type": "Formal supplier quotation", **who})
                    q = self.get(E, "purchasing/suppliers/").soup.find("select", attrs={"name": "quote_id"})
                    ids = [o["value"] for o in q.find_all("option") if o["value"] and item in o.text and who["supplier_name"] in o.text]
                    price = D("1000.00") * (n + 1) + D(50) * (slot - 1)
                    self.work(E, "suppliers", "Record a quote's price and delivery", {"quote_id": ids[-1], "quote_number": f"SAMPLE-{item}-{slot}", "unit_price": str(price), "required_qty": "1", "conversion": "1",
                        "minimum_order": "1", "discounts": "Known zero: SAMPLE none offered", "freight": "Known zero: SAMPLE freight included", "tax": "Known zero: SAMPLE tax exempt", "other_charges": "Known zero: SAMPLE none", "lead_time": "30", "quote_date": today, "expiration": str(TODAY + dt.timedelta(120)),
                        "date_checked": today, "currency": "USD", "selling_unit": "LS", "completeness": "Complete", "payment_terms": "Net 30", "source_reference": "SAMPLE quote"})
                    if slot == 1: first = ids[-1]
                self.work(E, "suppliers", "Select the quote for an item", {"item_id": item, "quote_id": first})
            self.work(E, "award", "Write the award record (buyer)", {"package_id": k, "basis": "Lowest evaluated price", "price_method": "Competition", "narrative": "SAMPLE: lowest of three formal quotes"})
            self.work("pricing", "award", "Approve the award record (approver)", {"package_id": k})
            self.work(E, "reviews", "Say what a package needs from its supplier", {"package_id": k, "kind": "Insurance certificate or endorsement", "basis": "SAMPLE company setting"})
            self.work(E, "reviews", "Record a supplier's qualification", {"vendor_id": vendor, "kind": "Insurance certificate or endorsement", "issued": str(TODAY - dt.timedelta(30)), "expires": str(TODAY + dt.timedelta(300)), "evidence_file_id": self.files[S], "checked": "1"})
            self.work(E, "reviews", "Add a flowdown clause", {"package_id": k, "clause_number": "SAMPLE-CLAUSE-1", "recipient_type": "Subcontractor"})
            sel = self.get(E, "purchasing/reviews/").soup.find("select", attrs={"name": "flowdown_id"})
            fld = [o["value"] for o in sel.find_all("option") if o["value"] and "SAMPLE-CLAUSE-1" in o.text][-1]
            self.work("contracts", "reviews", "Decide whether a clause applies", {"flowdown_id": fld, "applies": "Yes", "rationale": "SAMPLE: applies to the subcontractor", "acceptance_evidence": "SAMPLE signed acceptance on file"})
            self.work("contracts", "reviews", "Say whether consent or notice is required", {"package_id": k, "required": "", "basis": "SAMPLE: the prime contract has no consent requirement for this package"})
            self.work("contracts", "reviews", "Record a FASCSA order search", {"package_id": k, "searched_on": today, "result": "No FASCSA order found", "evidence_file_id": self.files[S]})
            for no, (result, why) in self.checks_now(k).items():
                if result == "Not verified":
                    try: self.mark_check("contracts", k, no, "Confirmed", "SAMPLE: reviewed against the records on this bid", S)
                    except (Refused, NoControl): self.mark_check("contracts", k, no, "Not applicable", "SAMPLE: does not apply to this package", S)
            left = {n: v for n, v in self.checks_now(k).items() if v[0] not in ("Pass", "Not applicable")}
            if left: raise Refused(f"{k} release checks still open: {left}")
            need(self.get(E, f"packages/{k}/").submit(button="^Move to Ready to release$"))
            need(self.get(E, f"packages/{k}/").submit({"evidence": self.files[S]}, button="^Record the release$"))
            for item in items:
                self.work("manager", "closeout", "Record receiving, inspection or acceptance", {"package_id": k, "item_id": item, "kind": "Acceptance evidence", "evidence_file_id": self.files["40_Closeout.pdf"]})
            for kind in ("Final lien waiver or release", "Final certified payroll"):
                self.work("contracts", "closeout", "Settle whether a final waiver or payroll is needed", {"package_id": k, "need": kind, "required": "1" if kind.startswith("Final lien") else "", "basis": "SAMPLE clause 12"})
            self.work("manager", "closeout", "Record a lien waiver or release", {"package_id": k, "kind": "Lien waiver", "evidence_file_id": self.files["40_Closeout.pdf"], "final": "1"})
            self.work("manager", "closeout", "Close a released package", {"package_id": k})

    def contract_change(self):
        C = "contract-changes/"
        self.do("contracts", C, {"description": "SAMPLE: buyer adds one outlet", "source": "Change order or directive", "owner": self.P["contracts"].pk}, button="Record the contract change")

    def billing(self):
        """Prices a contract change, then bills 25 % of every line (B157, B158). The expected figures are worked out here from
        the priced lines the bid form shows, not read from the application."""
        c = "contract-changes/"; ev = self.files["31_Contract.pdf"]
        cents = lambda x: x.quantize(D("0.01"), rounding="ROUND_HALF_UP")
        self.do("contracts", c, {"labor": "400", "material": "250.25", "equipment": "0", "subcontract": "0", "markup": "65.03", "days": "2", "basis": "SAMPLE takeoff"}, button="Save the requested price")
        self.do("estimator", c, button="Make the change order request")
        self.do("contracts", c, {"amount": "700", "days": "2", "evidence": ev}, button="Record the approved amount")
        base = [cents(D(r["Extended Price"].split(" (")[0].replace(",", "").replace("$", ""))) for r in self.table("bidform") if next(iter(r.values())) in {l["line"] for l in self.m["lines"] if l["type"] == "Base"}]
        if len(base) != sum(l["type"] == "Base" for l in self.m["lines"]): raise Refused("base lines not found on the bid form export")
        p = self.do("estimator", "pay-applications/", {"period_to": str(TODAY + dt.timedelta(30))}, button="Start the application")
        lines = base + [D("700.00")]
        v = {"retainage_work": "10", "retainage_stored": "0", **{f"this_{n}": "25%" for n in range(1, len(lines) + 1)}, **{f"stored_{n}": "0" for n in range(1, len(lines) + 1)}}
        p = p.submit(v, button="Save and issue"); need(p, "Issued")
        work = [cents(x * D("0.25")) for x in lines]; kept = [cents(x * D("0.10")) for x in work]
        want = {"to_date": sum(lines), "done": sum(work), "retainage": sum(kept), "due": sum(work) - sum(kept), "balance": sum(lines) - sum(work) + sum(kept)}
        got = {k: D(clean(p.soup.find(id=f"sum-{k}").find("td").text).replace("$", "").replace(",", "")) for k in want}
        if got != want: raise Refused(f"pay application: expected {want}, shown {got}")
        need(p.submit({}, button="Make the PDF and the workbook"), "on Documents")

    def contract_closeout(self):
        C = "contract-closeout/"; c = "contracts"
        self.do(c, C, button="Open the checklist")
        for _ in range(30):
            p = self.get(c, C)
            open_ = [f for f in p.forms() if dict(f.defaults()).get("action") == "mark" and dict(f.defaults()).get("result") == "Open"]
            if not open_: break
            r = dict(open_[0].defaults())["row_no"]
            need(p.submit({"result": "Passed", "reason": "SAMPLE evidence on file"}, where=lambda f: dict(f.defaults()).get("action") == "mark" and dict(f.defaults()).get("row_no") == r))
        self.do(c, C, {"paid_on": str(TODAY), "evidence": self.files["40_Closeout.pdf"]}, button="Record the final payment")
        self.do(c, C, button="Approve the closeout")

    def result(self, result):
        """Step 10: the result with its protest, mistake-claim and withdrawal deadlines (closeout page)."""
        local = f"{TODAY + dt.timedelta(10)}T12:00"
        v = {"result": result, "notice": self.files["30_Notice.pdf"]}
        for k in ("Protest", "MistakeClaim", "Withdrawal"): v |= {f"{k}_due": local, f"{k}_owner": self.P["contracts"].name}
        p = self.get("manager", "closeout/").submit(v, button="Record the result")
        if p.status not in (200, 201) or "No result recorded yet" in p.text: raise Refused(f"result {result}: {p.messages()[:4]}")
        return p

    def step10(self):
        self.step(10); self.accept("manager", 10, "30_Notice.pdf")
        self.do("manager", "closeout/", {"lesson_id": "LL-01", "lesson": "SAMPLE lesson: confirm option pricing early", "owner": self.P["manager"].name, "action": "Add to the checklist"}, button="Add a lesson")
        if "Done" not in self.state(10) and "accepted" not in self.state(10).lower(): raise Refused("step 10 not accepted: " + self.state(10)[:200])

    def withdraw(self):
        self.do("official", "status/", {"file": self.files["30_Notice.pdf"]}, button="Withdraw the bid")
        need(self.get("estimator"), "Withdrawn")
