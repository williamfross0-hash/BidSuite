"""Two-person company (owner's point, 2026-12-28): one SAMPLE estimator and one SAMPLE person who holds every designation.
Runs a master bid's stages with only these two signed in. Results are logged under their own IDs (2P-...), never over a master's.
  python two_people.py M2 [suffix]     python two_people.py setup"""
import sys, secrets
from company import *
import run_master

A, B = "bsv-two-estimator", "bsv-two-approver"
ALL = ["Bid Manager", "Second Reviewer", "Pricing Approver", "Authorized Official", "Contracts Lead", "Ethics Reviewer", "Compliance Officer", "Quality Reviewer"]


def setup():
    ppl = refresh(); a = ppl["admin"]; out = {}
    for key, name, desigs in (("two_a", A, []), ("two_b", B, ALL)):
        first = "Aa1!" + secrets.token_hex(12)
        need(a.get("/administration/accounts/").submit({"username": name, "name": f"SAMPLE Two {key[-1].upper()}", "email": f"{name}@sample.invalid", "role": "User", "password": first}, button="Add account"), name)
        link = next(x["href"] for x in a.get("/administration/accounts/").soup.find_all("a", href=re.compile(r"/accounts/\d+/$")) if name in clean(x.find_parent("tr").text))
        for d in desigs: need(a.get(link).submit({"designation": d}, has=("designation",)), d)
        p = Person(name, first); p.pk = re.search(r"(\d+)/$", link).group(1); need(p.sign_in(new_password=first + "x"), "My Bids"); out[key] = p
    ppl |= out
    pg = a.get("/administration/company/role-defaults/"); f = pg.find_form("Save role default")[0]   # both are the company's Bid Coordinators
    fld = next(k for k in f.fields() if k in ("members", "member", "people", "person", "users"))
    need(pg.submit({"role": "Bid Coordinator group", "unit": "", "effective_from": START, fld: [ppl["estimator"].pk, out["two_a"].pk, out["two_b"].pk], "reason": WHY}))
    store(ppl); print("two accounts ready")


if __name__ == "__main__":
    if sys.argv[1] == "setup": setup(); sys.exit()
    real = run_master.refresh
    def two():
        ppl = real(); a, b = ppl["two_a"], ppl["two_b"]
        return {"admin": ppl["admin"], "estimator": a, "outsider": ppl["outsider"], **{k: b for k in ("manager", "reviewer", "pricing", "official", "contracts", "compliance", "quality")}}
    run_master.refresh = two
    r = run_master.Run(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "-2p"); r.key = "2P-" + r.key; r.b.quick = "--quick" in sys.argv; r.stages()
