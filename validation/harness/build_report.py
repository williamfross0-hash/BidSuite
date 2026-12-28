"""Builds reports/BidSuite_Validation_Results.xlsx and reports/summary.json from reports/results.jsonl, the design's
acceptance-test list, the route list and the existing test suite's result file. Scores: only Pass counts."""
import sys, re, json, glob, collections, subprocess, xml.etree.ElementTree as ET
from pathlib import Path
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter
import results
REPO = Path(__file__).resolve().parents[2]; OUT = results.REPORTS
W = results.AREAS
NAMES = {"finance": "Finance", "compliance": "Compliance", "functions": "Functions and workflows", "proposal": "Proposal completeness and readiness", "integrity": "Integrity and traceability", "postaward": "Post-award and closeout", "security": "Security, access and audit", "reliability": "Reliability, recovery and performance"}
COUNTED = ("Pass", "Fail", "Blocked", "Not Tested")
PAYMENTS = ("Lump sum / FFP", "FP with EPA", "Unit price", "GMP", "Cost-plus-fee", "T&M / labor-hour", "JOC", "Incentive", "IDIQ / task order", "Cost proposal")


def score(rows):
    """(overall %, {area: (pass, counted, %)}). Areas with no counted test are left out and the weights rescaled."""
    by = {}
    for a in W:
        c = [r for r in rows if r["area"] == a and r["status"] in COUNTED]
        if c: by[a] = (sum(r["status"] == "Pass" for r in c), len(c), 100 * sum(r["status"] == "Pass" for r in c) / len(c))
    tot = sum(W[a] for a in by)
    return (sum(W[a] * by[a][2] for a in by) / tot if tot else None), by


def sheet(wb, title, header, rows, widths=None):
    ws = wb.create_sheet(title[:31]); ws.append(header)
    for c in ws[1]: c.font = Font(bold=True, color="FFFFFF"); c.fill = PatternFill("solid", fgColor="1F4E79"); c.alignment = Alignment(wrap_text=True, vertical="top")
    fills = {"Pass": "E2F0D9", "Fail": "F8CBAD", "Blocked": "FFE699", "Not Tested": "D9D9D9", "Not Applicable": "EDEDED"}
    for r in rows:
        ws.append([("" if v is None else v if isinstance(v, (int, float)) else str(v)) for v in r])
        for c in ws[ws.max_row]:
            if c.value in fills: c.fill = PatternFill("solid", fgColor=fills[c.value])
    for i, _ in enumerate(header, 1): ws.column_dimensions[get_column_letter(i)].width = (widths or {}).get(i, 18)
    ws.freeze_panes = "A2"; ws.auto_filter.ref = ws.dimensions; return ws


def design_tests():
    """Every acceptance test ID in design 11.3, with its first line of text."""
    out = {}
    for f in sorted(glob.glob(str(REPO / "docs/design/sections/11.3_AT-*.md"))):
        fam = re.search(r"11\.3_(AT-[A-Z]+)\.md", f).group(1)
        for m in re.finditer(r"^\|\s*(AT-[A-Z]+\d+[a-z]?)\s+([^|]*?)\s*\|\s*([^|]*?)\s*\|\s*([^|]{0,220})", Path(f).read_text(), re.M):
            if m.group(1).startswith(fam): out.setdefault(m.group(1), f"{m.group(2)} [{m.group(3)}]: {m.group(4).strip()}")
    return out


def suite(path):
    """test name -> outcome from a pytest junit file."""
    out = {}
    if not Path(path).exists(): return out
    for tc in ET.parse(path).getroot().iter("testcase"):
        st = "failed" if tc.find("failure") is not None else "error" if tc.find("error") is not None else "skipped" if tc.find("skipped") is not None else "passed"
        out[f"{tc.get('classname', '').split('.')[-1]}::{tc.get('name')}"] = st
    return out


def main():
    rows = results.load(); rows.sort(key=lambda r: r["id"])
    # The two-person company repeats checks the masters already count (two_people.py): shown on their own, never in the score.
    pair = [r for r in rows if r["id"].startswith("2P-")]; rows = [r for r in rows if not r["id"].startswith("2P-")]
    pair_text = f"{sum(r['status'] == 'Pass' for r in pair)} of {sum(r['status'] in COUNTED for r in pair)} checks pass on {len({r['bid'] for r in pair})} bids (not in the score)" if pair else "Not run"
    overall, areas = score(rows)
    st = collections.Counter(r["status"] for r in rows)
    mand = [r for r in rows if r["mandatory"] and r["status"] in COUNTED]; mand_pass = sum(r["status"] == "Pass" for r in mand)
    bugs = json.load(open(OUT / "defects.json")) if (OUT / "defects.json").exists() else []
    open_high = [b for b in bugs if b["state"] == "Open" and b["severity"] in ("High", "Critical")]
    before, after = suite(OUT / "suite_before.xml"), suite(OUT / "suite_after.xml")
    reg_new = sorted(k for k, v in after.items() if v in ("failed", "error") and before.get(k) == "passed")
    masters = sorted({r["bid"] for r in rows if re.match(r"M\d-S-", r["id"])})
    life = {}
    for b in masters:
        s = [r for r in rows if r["bid"] == b and "-S-" in r["id"]]; life[b] = (all(r["status"] == "Pass" for r in s), next((r["component"] for r in s if r["status"] == "Fail"), ""))
    # Owner's decision (2026-12-28): the five master bids are M2 to M6. M1 stays an extra bid: its results still count in
    # every score and gate, it is only left out of the "five masters" count.
    five = {b: v for b, v in life.items() if "-M1-" not in b}
    fin = [r for r in rows if r["area"] == "finance" and "-N-" in r["id"]]
    if not rows: rating = "Validation Incomplete — Readiness Not Verified"
    elif overall >= 98 and mand_pass == len(mand) and not open_high and not reg_new and all(v[0] for v in life.values()): rating = "Ready for Operational Use"
    elif open_high or mand_pass < len(mand) or overall < 90: rating = "Not Ready for Operational Use"
    else: rating = "Conditionally Ready — Documented Restrictions Apply"
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = "Summary"
    S = [["BidSuite validation results (AI excluded)", ""], ["Code tested", subprocess.run(["git", "-C", str(REPO), "log", "-1", "--format=%h %s (%cd)", "--date=short"], capture_output=True, text=True).stdout.strip()], ["Base commit", "b3c7a27 (main, 2026-12-27) plus the fixes on branch validation-harness"],
         ["Readiness rating", rating], ["Overall score (only Pass counts)", f"{overall:.1f} %"], ["Required for Ready", "98 % overall, 100 % of mandatory checks, no new regression, every master lifecycle through closeout, no open High or Critical defect"],
         ["Tests", len(rows)], *[[k, st.get(k, 0)] for k in results.STATUSES], ["Mandatory checks passed", f"{mand_pass} of {len(mand)} ({100 * mand_pass / max(len(mand), 1):.1f} %)"],
         ["Independent number checks passed", f"{sum(r['status'] == 'Pass' for r in fin)} of {len(fin)}"], ["Five master bids (M2-M6) with a complete lifecycle", f"{sum(v[0] for v in five.values())} of {len(five)}"], ["Extra bid M1 with a complete lifecycle", "Yes" if all(v[0] for k, v in life.items() if k not in five) else "No"],
         ["Two-person company (one estimator, one approver holding every role)", pair_text], ["Open High or Critical defects", len(open_high)], ["Existing test suite before the fixes", dict(collections.Counter(before.values()))], ["Existing test suite after the fixes", dict(collections.Counter(after.values())) or "Not run"], ["New failures in the existing suite (regressions)", len(reg_new) if after else "Not verified"], ["", ""],
         ["Area", "Weight | Passed / Counted | Pass rate"]] + [[NAMES[a], f"{W[a]} | {areas[a][0]} / {areas[a][1]} | {areas[a][2]:.1f} %"] for a in W if a in areas]
    for r in S: ws.append([str(x) if isinstance(x, dict) else x for x in r])
    ws.column_dimensions["A"].width = 46; ws.column_dimensions["B"].width = 110; ws["A1"].font = Font(bold=True, size=14)
    hdr = ["Group", "Overall %"] + [NAMES[a] + " %" for a in W] + ["Pass", "Fail", "Blocked", "Not Tested", "Lifecycle complete", "Stopped at"]
    def line(name, rs, lifecycle=("", "")):
        o, by = score(rs); c = collections.Counter(r["status"] for r in rs)
        return [name, round(o, 1) if o is not None else ""] + [round(by[a][2], 1) if a in by else "" for a in W] + [c["Pass"], c["Fail"], c["Blocked"], c["Not Tested"], *lifecycle]
    keys = ("id", "bid", "component", "expected", "actual", "status", "severity", "evidence")
    sheet(wb, "Two-person company", [k.capitalize() for k in keys], [[str(r.get(k, "")) for k in keys] for r in pair], {1: 28, 3: 45, 4: 45, 5: 60})
    sheet(wb, "Scores by bid", hdr, [line(f"{b} | {next(r['type'] for r in rows if r['bid'] == b)}", [r for r in rows if r["bid"] == b], ("Yes" if life[b][0] else "No", life[b][1])) for b in masters], {1: 70})
    types = collections.defaultdict(list)
    for r in rows:
        if r["type"]: types[next((p for p in PAYMENTS if r["type"].startswith(p)), r["type"])].append(r)
    sheet(wb, "Scores by type", hdr[:-2], [line(t, rs)[:-2] for t, rs in sorted(types.items())], {1: 30})
    sheet(wb, "Scores by area", ["Area", "Weight", "Pass", "Counted", "Pass rate %", "Fail", "Blocked", "Not Tested"], [[NAMES[a], W[a], areas[a][0], areas[a][1], round(areas[a][2], 1), *[sum(r["area"] == a and r["status"] == s for r in rows) for s in ("Fail", "Blocked", "Not Tested")]] for a in W if a in areas], {1: 40})
    cols = ["id", "req", "scenario", "component", "bid", "type", "inputs", "prereq", "expected", "actual", "tolerance", "variance", "status", "severity", "evidence", "fix", "retest", "first_status", "mandatory", "area", "run", "at"]
    names = ["ID", "Source requirement", "Scenario", "Component", "Bid", "Type", "Inputs", "Prerequisites", "Expected", "Actual", "Justified tolerance", "Variance", "Status", "Severity", "Evidence", "Fix", "Retest", "First result", "Mandatory", "Area", "Run", "When"]
    fixmap = {b["test"]: b["id"] + (" fixed" if b["state"] == "Fixed" else " open") for b in bugs for b["test"] in b.get("tests", [])} if False else {}
    for b in bugs:
        for t in b.get("tests", []): fixmap[t] = f"{b['id']} ({b['state'].lower()})"
    def final(r):
        r = dict(r); hit = next((v for k, v in fixmap.items() if r["id"] == k or re.fullmatch(k, r["id"])), ""); r["fix"] = r["fix"] or hit; return [r.get(c, "") for c in cols]
    W_ = {1: 26, 2: 34, 3: 22, 4: 40, 9: 44, 10: 70, 11: 26, 16: 20}
    sheet(wb, "All tests", names, [final(r) for r in rows], W_)
    sheet(wb, "Not passed", names, [final(r) for r in rows if r["status"] in ("Fail", "Blocked", "Not Tested")], W_)
    for b in masters: sheet(wb, b.replace("SAMPLE-", "Bid "), names, [final(r) for r in rows if r["bid"] == b], W_)
    for a in W: sheet(wb, "Area " + a, names, [final(r) for r in rows if r["area"] == a], W_)
    sheet(wb, "Defects", ["ID", "Severity", "State", "Title", "Where", "Seen", "Expected", "Cause", "Fix", "Tests"], [[b["id"], b["severity"], b["state"], b["title"], b["where"], b["seen"], b["expected"], b.get("cause", ""), b.get("fix", ""), ", ".join(b.get("tests", []))] for b in bugs], {4: 50, 5: 30, 6: 60, 7: 40, 8: 40, 9: 40})
    # requirement and feature map
    at = design_tests(); text = " ".join(r["req"] + " " + r["component"] for r in rows); src = " ".join(Path(f).read_text() for f in glob.glob(str(Path(__file__).parent / "*.py")))
    tests_src = {Path(f).name: Path(f).read_text() for f in glob.glob(str(REPO / "tests/test_*.py"))}
    m = []
    for k, desc in sorted(at.items(), key=lambda x: (re.sub(r"\d+.*", "", x[0]), int(re.search(r"\d+", x[0]).group()))):
        key = k.lower().replace("-", "_"); files = [n for n, t in tests_src.items() if re.search(rf"def test_{key}(?!\d)", t)]
        outs = [v for n, v in (after or before).items() if re.search(rf"test_{key}(?!\d)", n)]
        hs = sorted({r["id"] for r in rows if re.search(rf"{re.escape(k)}(?!\d)", r["req"])})
        m.append([k, desc, ", ".join(files) or "NO NAMED TEST", ", ".join(sorted(set(outs))) or ("not run here" if files else ""), ", ".join(hs[:6]), "Unit test only" if files and not hs else "Unit test and harness" if files else "Harness only" if hs else "UNSUPPORTED / NOT COVERED"])
    sheet(wb, "Requirement map", ["Design acceptance test", "Requirement (design 11.3)", "Existing named test", "Result in the existing suite", "Harness tests that cite it", "Coverage"], m, {1: 14, 2: 70, 3: 40, 4: 22, 5: 40, 6: 26})
    routes = [l.split(" ", 2) for l in (OUT / "routes.txt").read_text().splitlines()] if (OUT / "routes.txt").exists() else []
    fm = []
    for name, pat, mod in routes:
        if name == "None" or "allauth" in mod: continue
        frag = re.sub(r"<[^>]+>|\(\?P<[^)]+\)[^/]*|\^|\$", "", pat).strip("/").split("//")[-1].split("/")[-1] or pat.strip("/").split("/")[0]
        used = bool(frag) and (f"{frag}/" in src or f"/{frag}" in src or name in src)
        fm.append([name, pat, mod, "Exercised by the harness" if used else "Opened only by the all-pages check" if name.startswith(("bid_", "takeoff_")) or "administration" in pat else "NOT EXERCISED"])
    sheet(wb, "Feature map", ["Page or service (URL name)", "Address pattern", "Module", "Harness coverage"], fm, {1: 34, 2: 70, 3: 36, 4: 34})
    cov = collections.Counter(x[5] for x in m); fcov = collections.Counter(x[3] for x in fm)
    wb.save(OUT / "BidSuite_Validation_Results.xlsx")
    summ = dict(rating=rating, overall=round(overall, 2), areas={NAMES[a]: dict(weight=W[a], passed=areas[a][0], counted=areas[a][1], rate=round(areas[a][2], 1)) for a in W if a in areas}, statuses=dict(st), tests=len(rows), mandatory=[mand_pass, len(mand)], numbers=[sum(r['status'] == 'Pass' for r in fin), len(fin)],
                lifecycles={b: life[b] for b in masters}, two_people=pair_text, open_high=[b["id"] for b in open_high], suite_before=dict(collections.Counter(before.values())), suite_after=dict(collections.Counter(after.values())), regressions=reg_new, requirement_coverage=dict(cov), feature_coverage=dict(fcov), design_tests=len(at),
                by_bid={b: round(score([r for r in rows if r["bid"] == b])[0], 1) for b in masters}, by_type={t: round(score(rs)[0], 1) for t, rs in types.items() if score(rs)[0] is not None})
    json.dump(summ, open(OUT / "summary.json", "w"), indent=1); print(json.dumps(summ, indent=1))


if __name__ == "__main__": main()
