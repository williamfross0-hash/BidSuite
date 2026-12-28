"""Full lifecycles for the payment types no master bid uses: labelled synthetic variants of M1. The six masters and their answer
key are not changed. Only the payment type, its terms and the bid number differ, so the same independent oracle applies.
  python run_variants.py V-EPA | V-INC | V-JOC | V-CP [suffix]"""
import sys, copy, re
from decimal import Decimal as D
import datetime as dt
import masters, run_master
from company import need, TODAY
from checks import joc_check

VARIANTS = {"V-EPA": ("FP with EPA", "Fixed-price with economic price adjustment"), "V-INC": ("Incentive", "Fixed-price incentive"),
            "V-JOC": ("JOC", "Job order contract"), "V-CP": ("Cost proposal", "Firm-fixed-price, negotiated on a cost proposal")}
ELEMENTS = (("Direct labor", "50000"), ("Direct material", "20000"), ("Subcontracts", "Known zero: none"), ("Other direct costs", "Known zero: none"))
# The fee closes the cost proposal on M1's price schedule (82,952.42, the oracle's total): 50,000 + 20,000 + 25 % of 50,000 = 82,500.00,
# so the fee is 452.42. It is added only after the difference has been seen to hold the price (design 7.5b tie, BS-073).
FEE, PRICE = ("Profit or fee", "452.42"), "82,952.42"
for key, (pay, contract) in VARIANTS.items():
    m = copy.deepcopy(masters.M1); m.update(no=f"SAMPLE-{key}", name=f"SAMPLE variant of M1: {pay}", payment=pay, contract_type=contract, terms=masters.TYPES[pay])
    masters.MASTERS[key] = m


class Variant(run_master.Run):
    def pre_inputs(self):
        b = self.b
        if self.m["payment"] == "JOC": self.m["terms"] = {**masters.TYPES["JOC"], **joc_check(b)}
        if self.m["payment"] == "Cost proposal":
            C = "cost-proposal/"; b.do("estimator", C, button="Start the cost proposal")
            for el, amt in ELEMENTS: b.do("estimator", C, {"element": el, "description": f"SAMPLE {el}", "amount": amt, "amount_source": "Estimate", "allowability": "Allowable", "basis": "SAMPLE"}, button="Add a cost element")
            b.do("estimator", C, {"name": "Overhead", "rate": "25", "rate_source": "SAMPLE forward pricing rate", "base": "50000", "base_source": "Direct labor"}, button="Add an indirect rate")
            b.do("contracts", "regulation-baseline/", {"basis": "Codified FAR and DFARS", "clause_dates": "SAMPLE clause dates", "source_ref": "Section I"}, button="Record the regulation baseline")
            b.do("contracts", "regulatory-checks/", {"subject_type": "Threshold", "citation": "Certified cost or pricing data threshold (sample)", "material": "Y"}, button="Add a check")
            b.verify_checks()
            T = b.P["admin"]   # check the seeded certified-data row (a SAMPLE source in this disposable system), then give the award date
            pg = T.get("/administration/thresholds/")
            row = next(o["value"] for o in pg.soup.find("select", attrs={"name": "threshold_id"}).find_all("option") if "Certified cost or pricing data" in o.text)
            need(pg.submit({"threshold_id": row, "official_source": "SAMPLE source (no real check)", "url": "https://www.acquisition.gov/", "checked_date": str(TODAY), "date_rule": "Contracts awarded on or after"}, button="^Record the check$"))
            b.do("estimator", C + "data/", {"award_date": str(TODAY + dt.timedelta(40)), "award_source": "SAMPLE Section L"}, button="^Record the expected award date$")
            sel = b.get("estimator", C + "data/").soup.find("select", attrs={"name": "data_check"})
            check = next(o["value"] for o in sel.find_all("option") if "cost or pricing data" in o.text)
            b.do("estimator", C + "data/", {"data_requirement": "No data", "data_check": check}, button="Record the data decision")

    def stages(self):
        real = self.b.inputs
        def inputs():
            self.pre_inputs()
            do = self.b.do
            if self.m["payment"] in ("JOC", "Cost proposal"):   # pre_inputs already recorded the baseline; a second record would rightly make the check Not verified
                self.b.do = lambda who, path, *a, **k: None if path == "regulation-baseline/" else do(who, path, *a, **k)
            try: real()
            finally: self.b.do = do
        self.b.inputs = inputs
        if self.m["payment"] == "Cost proposal":
            steps = self.b.steps_0_to_6
            def tied():
                page = self.b.get("estimator", "cost-proposal/").text + " " + self.b.get("estimator").text
                held = "differs from the cost-proposal price" in page
                self.log("CP-tie-held", area="integrity", req="7.5b: the cost-proposal price and the price schedule agree", scenario="Cost proposal", component="a 452.42 difference holds the bid",
                         expected="held: price schedule total differs from the cost-proposal price", actual="held" if held else "no hold shown", status="Pass" if held else "Fail", severity="High", mandatory=True)
                self.b.do("estimator", "cost-proposal/", {"element": FEE[0], "description": "SAMPLE fee", "amount": FEE[1], "amount_source": "Estimate", "allowability": "Allowable", "basis": "SAMPLE"}, button="Add a cost element")
                steps()
            self.b.steps_0_to_6 = tied
        super().stages()
        if self.m["payment"] == "Cost proposal":
            text = self.b.get("estimator", "cost-proposal/").text + " " + self.b.get("estimator").text
            shown = any(x in text for x in (PRICE, PRICE.replace(",", "")))
            self.log("CP-price-shown", area="proposal", req="7.5b: cost elements plus rate x base make the proposed price; Output: a cost-element workbook", scenario="Cost proposal", component="proposed price from the cost elements",
                     expected=PRICE + " shown on a page or in a cost-element workbook", actual="shown" if shown else "not shown on the cost-proposal or bid page; no cost-element workbook is offered", status="Pass" if shown else "Fail", severity="High", mandatory=True)


if __name__ == "__main__":
    Variant(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "").stages()
