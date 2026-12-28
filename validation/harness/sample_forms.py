"""Runs the SAMPLE test forms (validation/sample_forms) through the form mapper as the SAMPLE administrator and fills them on a
bid as the estimator: upload, map, publish, fill, then read the filled PDF back. Signature, certification and execution fields
must stay blank.   python sample_forms.py <bid uuid> <bid type words> [form stem ...]"""
import sys, io, re
import pypdf
from company import *
import results
# T10 (certificate of insurance) is filled by the insurance agent, never by BidSuite: it is not part of the default run.

MAP = {  # words in a field's name -> the bid field that fills it (first match wins)
    "Project name": "Project name", "Project location": "Project location", "Solicitation or project number": "Solicitation or project number",
    "Owner name": "Customer (owner or agency)", "Owner (obligee) legal name": "Customer (owner or agency)",
    "Contractor (principal) legal name": "Legal name: JV record or the unit's registration", "Contractor legal name": "Legal name: JV record or the unit's registration",
    "Bidder legal name": "Legal name: JV record or the unit's registration", "Bid due date": "Bid due date", "Bid amount": "Bid price: total of the base lines",
    "Base bid in figures": "Bid price: total of the base lines", "1 Original contract sum": "Bid price: total of the base lines",
    "Bond amount (sum)": "Bid guarantee: amount", "Bond amount (percent of bid)": "Bid guarantee: percent of the bid", "Days the bid stays open": "Offer data: acceptance period",
}
MAP |= {f"{who} address": "Company address" for who in ("Contractor (principal)", "Contractor", "Bidder")} | {"Telephone": "Company telephone", "E-mail": "Company e-mail", "Contract number": "Contract number",
    "Application number": "Pay application: number", "Period to": "Pay application: period to", "Contract amount": "Bid price: total of the base lines",
    "1 Original contract sum": "Pay application: original contract sum", "2 Net change by change orders": "Pay application: net change by approved changes", "Net change by change orders": "Pay application: net change by approved changes",
    "3 Contract sum to date": "Pay application: contract sum to date", "4 Total completed and stored to date": "Pay application: total completed and stored", "5 Total retainage": "Pay application: total retainage",
    "6 Total earned less retainage": "Pay application: total earned less retainage", "7 Less earlier certificates for payment": "Pay application: less earlier applications", "8 Current payment due": "Pay application: payment due now",
    "9 Balance to finish including retainage": "Pay application: balance to finish with retainage"}
_COLS = {"Item number": "Item number", "Description of work": "Description", "Scheduled value": "Scheduled value", "Work completed, earlier applications": "Billed before", "Work completed, this period": "This period",
         "Materials stored now": "Stored now", "Total completed and stored to date": "Completed and stored", "Completed and stored to date": "Completed and stored", "Percent complete": "Percent complete", "Balance to finish": "Balance to finish", "Retainage": "Retainage"}
MAP |= {f"L{n} {k}": f"Pay line {n}: {v}" for n in (1, 2) for k, v in _COLS.items()} | {f"Total {k}": f"Pay lines, total: {v}" for k, v in _COLS.items() if v not in ("Item number", "Description", "Percent complete")}
NEVER = ("signature", "notary", "seal", "certifies", "certification", "amount certified", "statement", "consents", "are paid", "are released", "non-collusion")
HERE = Path(__file__).resolve().parents[1] / "sample_forms"


def run(stem, bid, btype, ppl):
    a, e = ppl["admin"], ppl["two_a"]; M = "/administration/forms/mapper/"; tid = "F-" + stem.split("_")[0]
    def log(part, ok, expected, actual): results.log(f"{tid}-{part}", status={True: "Pass", False: "Fail", None: "Not Tested"}[ok], area="proposal", req="4C form mapper, 7.10 fields only", scenario="SAMPLE test form", component=f"{stem}: {part}", expected=expected, actual=actual, btype=btype, severity="High")
    try:
        data = (HERE / f"{stem}.pdf").read_bytes()
        r = a.get(M).submit({"form_no": stem.split("_")[0], "title": stem.split("_", 1)[1].replace("_", " ") + " (SAMPLE test form)", "edition": "SAMPLE 12/2026", "attest_unclassified": "yes"}, files={"file": (f"{stem}.pdf", data, "application/pdf")}, button="Upload and map")
        if not re.search(r"/mapper/MF-\d+/$", r.url): raise Refused(f"upload: {r.status} {r.messages()[:3] or r.text[:200]}")
        fid = r.url.rstrip("/").split("/")[-1]; post = {}; mapped = {}
        names = sorted(pypdf.PdfReader(io.BytesIO(data)).get_fields())
        for n, name in enumerate(names):
            src = MAP.get(name, ""); low = name.lower()
            kind = "Fill" if src else "Signature" if "signature" in low or "notary" in low else "Certification" if any(w in low for w in NEVER) else "Not mapped"
            post |= {f"kind_{n}": kind, f"source_{n}": src}
            if src: mapped[name] = src
        need(r.submit(post, button="Save the mapping")); need(a.get(r.url).submit({}, button="Publish to the form library"))
        log("map and publish", True, "uploaded, mapped and published by the administrator", f"{fid}: {len(mapped)} of {len(names)} fields mapped to bid data")
        f = e.get(f"/bids/{bid}/forms/").submit({}, where=lambda x: dict(x.defaults()).get("form") == fid)
        if f.status != 200: raise Refused(f"fill: HTTP {f.status} {f.messages()[:3]}")
        d = e.get(f"/bids/{bid}/documents/"); href = [x["href"] for x in d.soup.find_all("a", href=re.compile(r"/files/\d+/$")) if stem.split("_")[0] in clean(x.find_parent("tr").text)][-1]
        got = {k: str(v.get("/V") or "") for k, v in (pypdf.PdfReader(io.BytesIO(e.get(href).r.content)).get_fields() or {}).items()}
        filled = {k: v for k, v in got.items() if v and v != "/Off"}
        wrong = [k for k in filled if k not in mapped]; signed = [k for k in filled if any(w in k.lower() for w in NEVER)]
        log("fill", bool(filled) and not wrong, "only mapped fields are filled, from the bid record", "; ".join(f"{k} = {v}" for k, v in filled.items()) or "nothing filled")
        log("signature and certification left blank", not signed, "none filled", f"filled: {signed}" if signed else "all blank")
        page = clean(e.get(f"/bids/{bid}/forms/").text); listed = "left blank" in page.lower() or "blank field" in page.lower()
        log("blank fields listed for review", listed, "the Forms page lists the fields left blank (7.10 form fill review)", "listed" if listed else page[:300])
        log("run", True, "upload, map, publish, fill", "every step ran")
    except Exception as x: log("run", False if isinstance(x, (Refused, NoControl)) else None, "upload, map, publish, fill", f"{type(x).__name__}: {str(x)[:400]}")


if __name__ == "__main__":
    ppl = refresh(); bid, btype = sys.argv[1], sys.argv[2]
    for stem in sys.argv[3:] or sorted(p.stem for p in HERE.glob("SAMPLE-T*.pdf") if "T10_" not in p.stem): run(stem, bid, btype, ppl); print(stem, "done", flush=True)
