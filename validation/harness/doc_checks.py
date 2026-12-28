"""Document and data checks named in the 2026-12-27 brief: the same file twice, extreme quantities.
  python doc_checks.py <large bid number, e.g. SAMPLE-X1-2e>      (that bid must have run: two_people.py X1)"""
import sys, json
from company import *
import results, docs, masters, run_master
from oracle import solve, d
from decimal import Decimal as D

ppl = refresh(); e = ppl["two_a"]; no = sys.argv[1]
mine = [json.loads(l) for l in open(results.REPORTS / "results.jsonl")]
import subprocess
bid = "/bids/" + subprocess.run(["psql", "-h", "127.0.0.1", "-p", "5544", "-U", "postgres", "bidsuite", "-tAc", f"select bid_id from bid where bid_no = '{no}'"], capture_output=True, text=True).stdout.strip() + "/"

data = docs.pdf("SAMPLE duplicate check", ["The same bytes are uploaded twice."])
for name in ("SAMPLE_twice_a.pdf", "SAMPLE_twice_b.pdf"):
    need(e.get(bid + "files/upload/").submit({"attest_unclassified": "yes"}, files={"file": (name, data, "application/pdf")}, button="Upload"), code=201)
t = e.get(bid + "upload-checks/").text; at = t.find("SAMPLE_twice_b.pdf"); near = t[max(0, at - 150):at + 250]
results.log("X-doc-duplicates", area="integrity", req="7.8a duplicate detection", scenario="The same bytes uploaded twice under two names", component="Files to register", expected="the second file is shown as a duplicate of the first",
            actual=near or "not listed", status="Pass" if at >= 0 and "uplicate" in near else "Fail", bid=no, severity="Medium")

m = masters.get("X1", ""); o = solve(m, run_master.labor_for(m), m["waste"])
edge = [i for i in m["items"] if i["raw_qty"] in ("0.0001", "0.3333", "999999.9999", "12500.5")]
rows = {r["Description"]: r for r in json.load(open(results.REPORTS.parent / "evidence" / no / "tables.json"))["estimate"]}
bad = []
for i in edge:
    r = next(v for k, v in rows.items() if f"({i['key']})" in k); shown = D(r["Total Direct Cost"].split(" (")[0].replace(",", ""))
    if shown != o["lines"][i["key"]]["direct"]: bad.append(f"{i['key']} {i['raw_qty']}: {shown} != {o['lines'][i['key']]['direct']}")
results.log("X-doc-extremes", area="finance", req="5.1, 7.6", scenario="Very small and very large quantities (0.0001 to 999,999.9999)", component=f"{len(edge)} estimate lines on the 120-item bid", expected="equal to the answer key to 4 places",
            actual="; ".join(bad) or f"all {len(edge)} equal", status="Fail" if bad or not edge else "Pass", bid=no, severity="High")
print(near[:200], "|", bad[:3], len(edge))
