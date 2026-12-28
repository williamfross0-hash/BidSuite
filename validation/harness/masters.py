"""The master bids. Every name, number, clause and price is invented for the test. SAMPLE data only."""
import copy
FAR = [("52.204-29", "FASCSA representation (sample)"), ("52.222-6", "Construction wage rates (sample)"), ("52.228-1", "Bid guarantee (sample)")]
REQS = lambda *more: [dict(ref="L-1", text="Submit the signed offer form"), dict(ref="L-2", text="Price every line of the schedule"), dict(ref="L-3", text="Acknowledge every amendment"), *more]
FASCSA = dict(ref="52.204-29", text="Complete the FASCSA representation")
STD_MARK = [dict(cat="GC Fixed", basis="Fixed", rate="8500.00"), dict(cat="Insurance", basis="% of Cost", rate="0.015", base="Total direct cost (T5)"),
            dict(cat="Overhead", basis="% of Cost", rate="0.12", base="Direct cost plus indirects"), dict(cat="Fee", basis="% of Cost", rate="0.08", base="Direct cost plus indirects")]
WASTE = {"LF": "5", "EA": "0", "LS": "0", "HR": "0", "LB": "2.5", "SF": "7.5"}

M1 = dict(no="SAMPLE-M1", name="SAMPLE lab HVAC and piping (federal construction)", sector="Construction", location="SAMPLE City, FL", owner="SAMPLE Federal Test Agency", role="Prime", phase="SealedBid", funding="DirectFederal", bid_type="Federal",
    selection="Sealed bid, lowest evaluated price", delivery="Single award construction", payment="Lump sum / FFP", contract_type="Firm-fixed-price", eval_rule="Sum of all lines including the option", naics="238220", set_aside="Total small business",
    sow="Install laboratory ductwork, exhaust risers, hood connections and controls in Building 9.", spec="Duct leakage class 3; welds inspected 100 percent; controls proven by a 72-hour test.", deliverables="Submittals, test and balance report, closeout manuals.",
    clauses=FAR, reqs=REQS(FASCSA, dict(ref="L-4", text="Furnish a bid guarantee of 20 percent of the bid price")), factors="Price only", guarantee=True, amendment="Adds one hood connection to line 0002 and extends the questions date.", result="AWARDED",
    lines=[dict(line="0001", desc="Base work", type="Base", kind="LS"), dict(line="0002", desc="Hood connection", type="Base", kind="UP", owner_qty="3", unit="EA"), dict(line="0003", desc="Option: controls graphics", type="Option", kind="LS")],
    packages=[dict(prefix="DUCT", desc="Ductwork"), dict(prefix="CTRL", desc="Controls")], waste=WASTE,
    items=[dict(key="DUCT-1", pkg="DUCT", desc="Supply duct 24x16", raw_qty="110", unit="LF", perf="Self-perform", prod="4.5", wage="Sheet Metal Worker", mat="18.75", eqh="8", eqr="65.25", line="0001"),
           dict(key="DUCT-2", pkg="DUCT", desc="Exhaust riser stainless", raw_qty="83.333", unit="LF", perf="Self-perform", prod="3", wage="Welder", mat="41.3333", odc="125.50", line="0001"),
           dict(key="DUCT-3", pkg="DUCT", desc="Hood connection", raw_qty="3", unit="EA", perf="Self-perform", prod="0.25", wage="Pipefitter", mat="212.10", line="0002"),
           dict(key="CTRL-1", pkg="CTRL", desc="Controls system", raw_qty="1", unit="LS", perf="Subcontract", line="0001"),
           dict(key="CTRL-2", pkg="CTRL", desc="Option controls graphics", raw_qty="1", unit="LS", perf="Subcontract", line="0003")],
    quotes=[dict(ref="Q-1", bidder="SAMPLE Controls Co", amount="38900.00", scope="controls", tax="0", freight="350.25", item="CTRL-1", expires="2027-09-30", adjust=[("Add omitted start-up", "1200.00")]),
            dict(ref="Q-2", bidder="SAMPLE Controls Co", amount="7450.55", scope="option graphics", tax="0", freight="0", item="CTRL-2", expires="2027-09-30")],
    wd=dict(id="SAMPLE-WD-1", rates=[("Sheet Metal Worker", "37.10", "13.75"), ("Welder", "42.75", "14.20"), ("Pipefitter", "38.75", "14.20")]), wd_cite="SAMPLE-WD-1 / Mod 0",
    markups=STD_MARK, terms={"escalation.bearer": "Company", "escalation.basis": "No escalation clause; the company carries it"})

M2 = dict(no="SAMPLE-M2", name="SAMPLE county courthouse chiller plant (state GMP)", sector="Construction", location="SAMPLE County, CO", owner="SAMPLE County Facilities", role="Prime", phase="RFP", funding="StateLocal", bid_type="StateLocal",
    selection="Negotiated, best value", delivery="Construction manager at risk", payment="GMP", contract_type="Guaranteed maximum price", eval_rule="Base GMP plus accepted alternates", naics="238220",
    sow="Replace two chillers, pumps and piping in the central plant.", spec="Chillers 400 tons each at the stated efficiency; piping schedule 40.", deliverables="GMP breakdown, schedule, commissioning report.",
    clauses=[("GC-7", "Prevailing wage (state, sample)"), ("GC-12", "Retainage (sample)")], reqs=REQS(), factors="Price 40, technical 35, management 25", result="AWARDED",
    lines=[dict(line="A", desc="Base GMP", type="Base", kind="LS"), dict(line="ALT-1", desc="Alternate: variable speed drives", type="Alternate", kind="LS")],
    packages=[dict(prefix="CHLR", desc="Chillers and pumps")], waste=WASTE,
    items=[dict(key="CHLR-1", pkg="CHLR", desc="Chiller rigging and setting", raw_qty="2", unit="EA", perf="Self-perform", prod="0.0125", wage="Pipefitter", mat="184500.00", eqh="32", eqr="212.50", line="A"),
           dict(key="CHLR-2", pkg="CHLR", desc="Chilled water pipe 8 in", raw_qty="640.5", unit="LF", perf="Self-perform", prod="1.75", wage="Pipefitter", mat="96.4275", line="A"),
           dict(key="CHLR-3", pkg="CHLR", desc="Variable speed drives", raw_qty="4", unit="EA", perf="Self-perform", prod="0.2", wage="Electrician", mat="7325.00", line="ALT-1")],
    quotes=[], markups=[dict(cat="GC Time-Related", basis="Per Duration", rate="14250.00", duration="5.5", unit="months"), dict(cat="Contingency", basis="% of Cost", rate="0.03", base="Total direct cost (T5)"),
                        dict(cat="Overhead", basis="% of Cost", rate="0.105", base="Direct cost plus indirects"), dict(cat="Fee", basis="% of Cost", rate="0.0475", base="Direct cost plus indirects")],
    terms="gmp")

M3 = dict(no="SAMPLE-M3", name="SAMPLE machined valve bodies (defense manufacturing subcontract)", sector="Manufacturing", location="SAMPLE Plant, FL", owner="SAMPLE Defense Prime LLC", role="Subcontractor", phase="RFQ", funding="FederalSubcontract", defense=True, bid_type="Defense",
    selection="Prime's request for quotation, best value", delivery="Definite quantity purchase order", ordering="Definite quantity, two deliveries", payment="Unit price", contract_type="Fixed unit price, definite quantity", eval_rule="Sum of extended unit prices", naics="332710",
    sow="Machine, clean and test 240 stainless valve bodies to the prime's drawing.", spec="316L; surface finish 32 Ra; first article inspection; oxygen clean.", deliverables="First article report, certificates of conformance, test reports.",
    clauses=[("252.204-7012", "Safeguarding covered defense information (sample)"), ("252.204-7021", "CMMC (sample)"), ("52.204-29", "FASCSA representation (sample)")], reqs=REQS(FASCSA), factors="Price and delivery", cmmc="Level 2 (Self)", categories=["CUI"], result="NOT AWARDED",
    lines=[dict(line="1", desc="Valve body, machined", type="Base", kind="UP", owner_qty="240", unit="EA"), dict(line="2", desc="First article and tooling", type="Base", kind="UP", owner_qty="1", unit="LS")],
    packages=[dict(prefix="MACH", desc="Machining")], waste={"EA": "2.5", "LS": "0"},
    items=[dict(key="MACH-1", pkg="MACH", desc="Valve body machining", raw_qty="240", unit="EA", perf="Self-perform", prod="0.6667", wage="Machinist", mat="86.3333", eqh="372.5", eqr="48.125", line="1"),
           dict(key="MACH-2", pkg="MACH", desc="First article and tooling", raw_qty="1", unit="LS", perf="Self-perform", prod="0.0125", wage="Engineer", mat="4875.50", line="2")],
    quotes=[], markups=[dict(cat="Overhead", basis="% of Cost", rate="0.1875", base="Total direct cost (T5)"), dict(cat="Fee", basis="% of Cost", rate="0.09", base="Total direct cost (T5)")], terms={})

M4 = dict(no="SAMPLE-M4", name="SAMPLE plant boiler maintenance (commercial T&M)", sector="Maintenance", location="SAMPLE Mill, GA", owner="SAMPLE Paper Company", role="Prime", phase="RFQ", funding="Private", bid_type="Commercial",
    selection="Sole source, negotiated rates", delivery="Blanket purchase agreement with call-offs", ordering="Blanket agreement, hourly call-offs", payment="T&M / labor-hour", contract_type="Time and materials with a ceiling", eval_rule="Not-to-exceed ceiling", naics="811310",
    sow="Quarterly boiler and steam trap maintenance for one year.", spec="Work to the plant's lock-out procedure; parts at cost plus handling.", deliverables="Service reports and a parts log.",
    clauses=[("T-4", "Payment net 45 (sample)")], reqs=REQS(), factors="Rates and response time", result="AWARDED",
    lines=[dict(line="1", desc="Labor, technician hours", type="Base", kind="UP", owner_qty="480", unit="HR"), dict(line="2", desc="Parts allowance", type="Base", kind="LS")],
    packages=[dict(prefix="SRVC", desc="Service")], waste={"HR": "0", "LS": "0"},
    items=[dict(key="SRVC-1", pkg="SRVC", desc="Technician labor", raw_qty="480", unit="HR", perf="Self-perform", prod="1", wage="Technician", line="1"),
           dict(key="SRVC-2", pkg="SRVC", desc="Parts allowance", raw_qty="1", unit="LS", perf="Self-perform", mat="12500.00", line="2")],
    quotes=[], markups=[dict(cat="Overhead", basis="% of Cost", rate="0.15", base="Total direct cost (T5)"), dict(cat="Fee", basis="% of Cost", rate="0.10", base="Total direct cost (T5)")],
    terms={"entry__tm.rate_schedule__new0": "Technician", "value__tm.rate_schedule__new0": "78.50", "value__tm.material_handling_pct__0": "10", "value__tm.ceiling__0": "95000"})

M5 = dict(no="SAMPLE-M5", name="SAMPLE commissioning engineering support (federal cost-plus-fee services)", sector="Professional services", location="SAMPLE Base, SD", owner="SAMPLE Federal Engineering Office", role="Prime", phase="RFP", funding="DirectFederal", bid_type="Federal",
    selection="Negotiated, tradeoff", delivery="Single award, base year and one option year", payment="Cost-plus-fee", contract_type="Cost-plus-fixed-fee", eval_rule="Base year plus option year", naics="541330",
    sow="Commissioning engineering and reporting for a utilities upgrade.", spec="Licensed engineer of record; monthly reports.", deliverables="Commissioning plan, monthly reports, final report.",
    clauses=[("52.216-8", "Fixed fee (sample)"), ("52.204-29", "FASCSA representation (sample)")], reqs=REQS(FASCSA), factors="Technical, management, cost", result="AWARDED",
    lines=[dict(line="0001", desc="Base year services", type="Base", kind="LS"), dict(line="1001", desc="Option year services", type="Option", kind="LS")],
    packages=[dict(prefix="ENGR", desc="Engineering")], waste={"HR": "0"},
    items=[dict(key="ENGR-1", pkg="ENGR", desc="Engineer hours, base year", raw_qty="1250.5", unit="HR", perf="Self-perform", prod="1", wage="Engineer", odc="8640.00", line="0001"),
           dict(key="ENGR-2", pkg="ENGR", desc="Project manager hours, base year", raw_qty="312", unit="HR", perf="Self-perform", prod="1", wage="Project Manager", line="0001"),
           dict(key="ENGR-3", pkg="ENGR", desc="Engineer hours, option year", raw_qty="980", unit="HR", perf="Self-perform", prod="1", wage="Engineer", odc="6120.00", line="1001")],
    quotes=[], markups=[dict(cat="Overhead", basis="% of Cost", rate="0.4215", base="Total direct cost (T5)"), dict(cat="Fee", basis="% of Cost", rate="0.07", base="Direct cost plus indirects")],
    terms={"entry__cpf.reimbursable_categories__new0": "Direct labor", "value__cpf.reimbursable_categories__new0": "150000", "entry__cpf.reimbursable_categories__new1": "Travel", "value__cpf.reimbursable_categories__new1": "14760",
           "value__cpf.fee_basis__0": "11533.20", "text__cpf.fee_basis__0": "Fixed fee, 7 percent of estimated cost"})

M6 = dict(no="SAMPLE-M6", name="SAMPLE cleaning supplies task order (federal IDIQ supply)", sector="Supply", location="SAMPLE Depot, FL", owner="SAMPLE Federal Supply Office", role="Prime", phase="RFQ", funding="DirectFederal", bid_type="Federal",
    selection="Multiple award contract, fair opportunity", delivery="Indefinite delivery, indefinite quantity", ordering="Task order 0007 under a multiple award contract", payment="IDIQ / task order", contract_type="IDIQ delivery order, fixed unit prices", eval_rule="Total of the order lines", naics="423840",
    sow="Supply and deliver precision cleaning consumables.", spec="Items to the stated part numbers; domestic end products.", deliverables="Delivery receipts and certificates.",
    clauses=[("52.216-18", "Ordering (sample)"), ("52.204-29", "FASCSA representation (sample)")], reqs=REQS(FASCSA), factors="Price", result="WITHDRAWN",
    lines=[dict(line="0001", desc="Wipes, case", type="Base", kind="UP", owner_qty="1500", unit="EA"), dict(line="0002", desc="Solvent, drum", type="Base", kind="UP", owner_qty="37", unit="EA")],
    packages=[dict(prefix="SUPL", desc="Supplies")], waste={"EA": "0"},
    items=[dict(key="SUPL-1", pkg="SUPL", desc="Wipes, case", raw_qty="1500", unit="EA", perf="Self-perform", mat="23.4567", line="0001"),
           dict(key="SUPL-2", pkg="SUPL", desc="Solvent, drum", raw_qty="37", unit="EA", perf="Self-perform", mat="611.19", odc="925.00", line="0002")],
    quotes=[], markups=[dict(cat="Overhead", basis="% of Cost", rate="0.085", base="Total direct cost (T5)"), dict(cat="Fee", basis="% of Cost", rate="0.06", base="Direct cost plus indirects")],
    terms={"text__idiq.master_terms_ref__0": "Master contract section C", "text__idiq.order_terms_ref__0": "Task order 0007", "value__idiq.ceiling__0": "250000", "value__idiq.min__0": "2500", "value__idiq.max__0": "250000"})



def big():
    """X1: a large, messy bid made from a fixed seed (2026): 4 packages, 10 bid lines, 120 items, 24 quotes with adjustments,
    very small and very large quantities, and descriptions with quotes, commas, accents, script tags and long text. Not one of the scored masters."""
    import random
    r = random.Random(2026); x = copy.deepcopy(M1); num = lambda a, b, n: str(round(r.uniform(a, b), n))
    x |= dict(no="SAMPLE-X1", name="SAMPLE hospital central plant, four trades (large bid)", result="AWARDED")
    pk = [("DUCT", "Ductwork", "Sheet Metal Worker"), ("PIPE", "Piping", "Pipefitter"), ("PLMB", "Plumbing", "Welder"), ("CTRL", "Controls", "Pipefitter")]
    x["packages"] = [dict(prefix=a, desc=b) for a, b, _ in pk]
    x["lines"] = [dict(line=f"{n:04d}", desc=f"SAMPLE area {n}", type="Base", kind="LS") for n in range(1, 6)] + \
        [dict(line="0006", desc="Unit price: extra hangers", type="Base", kind="UP", owner_qty="333", unit="EA"), dict(line="0007", desc="Unit price: extra pipe", type="Base", kind="UP", owner_qty="1234.5", unit="LF"),
         dict(line="0008", desc="Alternate 1", type="Alternate", kind="LS"), dict(line="0009", desc="Option 1", type="Option", kind="LS"), dict(line="0010", desc="Option 2", type="Option", kind="LS")]
    odd = ['24" x 18" duct, 26 ga, "lined"', "Tubería de cobre 2 ½ in", "<script>alert(1)</script> hanger", "Valve; gate, 4 in | flanged", "=SUM(A1:A9) label", "Long " + "description " * 30, "O'Brien fitting & cap 100%"]
    ext = ["0.0001", "0.3333", "999999.9999", "1", "12500.5", "7.7777"]; items, quotes = [], []
    for p_, (pre, _, wage) in enumerate(pk):
        for n in range(1, 31):
            i = p_ * 30 + n - 1; unit = r.choice(["LF", "EA", "LB", "SF"]); it = dict(key=f"{pre}-{n}", pkg=pre, desc=f"SAMPLE ({pre}-{n}) " + odd[i % 40] if i % 40 < len(odd) else f"SAMPLE item ({pre}-{n})", unit=unit, line=f"{i % 10 + 1:04d}")
            if n % 5 == 0:
                it |= dict(raw_qty="1", unit="LS", perf="Subcontract"); q = f"Q-{len(quotes) + 1}"
                quotes.append(dict(ref=q, bidder=f"SAMPLE Trade {len(quotes) + 1} Co", amount=num(900, 88000, 2), scope=f"{pre} {n}", tax=num(0, 900, 2), freight=num(0, 700, 2), item=it["key"], expires="2027-09-30", adjust=[("Add omitted work", num(10, 4000, 2)), ("Deduct duplicate scope", "-" + num(1, 300, 2))]))
            else:
                it |= dict(raw_qty=ext[i % 23] if i % 23 < len(ext) else num(1, 900, 4), perf="Self-perform", prod=num(0.05, 40, 4), wage=wage, mat=num(0.01, 400, 4))
                if i % 23 == 2: it |= dict(prod="250", mat="0.0125")
                if n % 7 == 0: it |= dict(eqh=num(1, 60, 2), eqr=num(20, 300, 4))
                if n % 11 == 0: it |= dict(odc=num(5, 900, 2))
            items.append(it)
    x |= dict(items=items, quotes=quotes); return x


MASTERS = {m["no"][-2:]: m for m in (M1, M2, M3, M4, M5, M6, big())}
# every payment type the routing page offers, with inputs that should clear gate G-4
TYPES = {
 "Lump sum / FFP": M1["terms"], "T&M / labor-hour": {"entry__tm.rate_schedule__new0": "Sheet Metal Worker", "value__tm.rate_schedule__new0": "92.00", "entry__tm.rate_schedule__new1": "Welder", "value__tm.rate_schedule__new1": "104.50", "entry__tm.rate_schedule__new2": "Pipefitter", "value__tm.rate_schedule__new2": "98.25", "value__tm.material_handling_pct__0": "10", "value__tm.ceiling__0": "250000"}, "Cost-plus-fee": M5["terms"], "IDIQ / task order": M6["terms"], "Unit price": {},
 "FP with EPA": {"value__epa.base_price__0": "100000", "text__epa.index_ref__0": "SAMPLE price index", "text__epa.formula_text__0": "Adjust by index change above 3 percent", "text__epa.formula_source__0": "Section H-4"},
 "GMP": "gmp",
 "JOC": {"text__joc.book_edition__0": "SAMPLE unit price book 2026", "text__joc.book_edition_check__0": "Checked against the solicitation", "entry__joc.coefficients__new0": "Normal hours", "value__joc.coefficients__new0": "1.0875", "text__joc.non_prepriced_rule__0": "Three quotes, coefficient 1.10"},
 "Incentive": {"value__inc.target_cost__0": "500000", "value__inc.target_fee__0": "40000", "text__inc.share_ratio__0": "80/20", "text__inc.formula_text__0": "Fee adjusts 20 cents per dollar over or under target",
               "entry__cpf.reimbursable_categories__new0": "Direct labor", "value__cpf.reimbursable_categories__new0": "500000", "value__cpf.fee_basis__0": "40000", "text__cpf.fee_basis__0": "Target fee"},
 "Cost proposal": {},
}


def get(key, suffix=""):
    m = copy.deepcopy(MASTERS[key]); m["no"] += suffix; return m
