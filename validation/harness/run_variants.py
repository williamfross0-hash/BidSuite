"""Full lifecycles for the payment types no master bid uses: labelled synthetic variants of M1. The six masters and their answer
key are not changed. Only the payment type, its terms and the bid number differ, so the same independent oracle applies.
  python run_variants.py V-EPA | V-INC | V-JOC | V-CP [suffix]"""
import sys, copy, re
from decimal import Decimal as D
import masters, run_master
from checks import joc_check

VARIANTS = {"V-EPA": ("FP with EPA", "Fixed-price with economic price adjustment"), "V-INC": ("Incentive", "Fixed-price incentive"),
            "V-JOC": ("JOC", "Job order contract"), "V-CP": ("Cost proposal", "Firm-fixed-price, negotiated on a cost proposal")}
ELEMENTS = (("Direct labor", "50000"), ("Direct material", "20000"), ("Subcontracts", "Known zero: none"), ("Other direct costs", "1500"), ("Profit or fee", "6000"))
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
        super().stages()
        if self.m["payment"] == "Cost proposal":
            text = self.b.get("estimator", "cost-proposal/").text + " " + self.b.get("estimator").text
            shown = any(x in text for x in ("90,000.00", "90000.00"))
            self.log("CP-price-shown", area="proposal", req="7.5b: cost elements plus rate x base make the proposed price; Output: a cost-element workbook", scenario="Cost proposal", component="proposed price from the cost elements",
                     expected="90000.00 shown on a page or in a cost-element workbook", actual="shown" if shown else "not shown on the cost-proposal or bid page; no cost-element workbook is offered", status="Pass" if shown else "Fail", severity="High", mandatory=True)


if __name__ == "__main__":
    Variant(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "").stages()
