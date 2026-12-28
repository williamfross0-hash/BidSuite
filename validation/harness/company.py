"""Sets up the invented company through the Administration pages, the way an administrator would. SAMPLE data only."""
from ui import *
import datetime as dt, pickle, subprocess, secrets
REPO = Path(__file__).resolve().parents[2]
STORE = HOME / "people.pkl"
TODAY = dt.date.today()
START = "2026-01-01"
UNIT = "BSV"
WHY = "SAMPLE validation setup"
PEOPLE = {  # key: (user name, designations)
    "estimator": ("bsv-estimator", []),
    "manager": ("bsv-manager", ["Bid Manager"]),
    "reviewer": ("bsv-reviewer", ["Second Reviewer"]),
    "pricing": ("bsv-pricing", ["Pricing Approver"]),
    "official": ("bsv-official", ["Authorized Official"]),
    "contracts": ("bsv-contracts", ["Contracts Lead", "Ethics Reviewer"]),
    "compliance": ("bsv-compliance", ["Compliance Officer"]),
    "quality": ("bsv-quality", ["Quality Reviewer"]),
    "outsider": ("bsv-outsider", []),
}
# classification, base, fringe, burden % (invented)
LABOR = [("Pipefitter", "38.00", "14.20", "32"), ("Sheet Metal Worker", "36.50", "13.75", "31.5"), ("Plumber", "37.25", "14.10", "32"),
         ("Electrician", "41.10", "15.05", "30.25"), ("Welder", "42.75", "14.20", "33"), ("Machinist", "34.00", "9.80", "28.5"),
         ("Engineer", "68.4567", "18.3333", "35.15"), ("Project Manager", "72.00", "19.00", "35"), ("Technician", "29.95", "8.45", "27.5"), ("Laborer", "22.10", "7.05", "25")]
SERVICE = [("Oxygen Clean", "None", "EA", "185.00"), ("Critical Clean", "None", "EA", "142.50"), ("Welding", "None", "HR", "96.40"), ("Passivation", "Hydrostatic", "EA", "233.335")]


def store(d): pickle.dump(d, open(STORE, "wb"))
def load(): return pickle.load(open(STORE, "rb"))


def need(p, *words, code=200):
    """The page the person lands on must say what a success says."""
    if p.status != code: raise Refused(f"HTTP {p.status} on {p.url}: {p.messages()[:4] or p.text[:600]}")
    for w in words:
        if w not in p.alltext: raise Refused(f"{w!r} not shown on {p.url}: {p.messages()[:4]}")
    return p


def manage(*args, stdin=None):
    return subprocess.run([str(REPO / "validation/stack.sh"), "manage", *args], input=stdin, text=True, capture_output=True)


def setup():
    ppl = {}
    pw = (HOME / "secrets/pw").read_text().strip()
    manage("create_administrator", "--username", "bsv-admin", "--name", "SAMPLE Admin", "--password-stdin", stdin=pw)
    a = Person("bsv-admin", pw); need(a.sign_in(new_password=pw + "x"), "Administration"); ppl["admin"] = a
    A = "/administration/"; C = A + "company/"
    need(a.get(C + "business-units/").submit({"code": UNIT, "name": "SAMPLE Validation Unit", "location": "SAMPLE City, FL", "item_id_prefix": "SV", "reason": WHY}), UNIT)
    for key, (name, desigs) in PEOPLE.items():
        first = "Aa1!" + secrets.token_hex(12)
        p = a.get(A + "accounts/").submit({"username": name, "name": f"SAMPLE {key.title()}", "email": f"{name}@sample.invalid", "role": "User", "password": first}, button="Add account")
        need(p, name)
        link = next(x["href"] for x in a.get(A + "accounts/").soup.find_all("a", href=re.compile(r"/accounts/\d+/$")) if name in clean(x.find_parent("tr").text))
        for d in desigs: need(a.get(link).submit({"designation": d}, has=("designation",)), d)
        ppl[key] = Person(name, first); ppl[key].pk = re.search(r"(\d+)/$", link).group(1)
    for role, who in [("Contracts Lead", ["contracts"]), ("Ethics Reviewer", ["contracts"]), ("Bid Coordinator group", ["estimator"]), ("Second Reviewer pool", ["reviewer"]), ("Authorized Officials", ["official"])]:
        pg = a.get(C + "role-defaults/"); f = pg.find_form("Save role default")[0]
        fld = next(k for k in f.fields() if k in ("members", "member", "people", "person", "users"))
        need(pg.submit({"role": role, "unit": "", "effective_from": START, fld: [ppl[w].pk for w in who], "reason": WHY}))
    vals = {"name": "SAMPLE labor 2026", "unit": "", "effective_from": START, "effective_to": "", "source_ref": "SAMPLE invented rates", "reason": WHY}
    for i, (k, b, f, d) in enumerate(LABOR, 1): vals |= {f"key_{i}": k, f"base_{i}": b, f"fringe_{i}": f, f"burden_{i}": d}
    need(a.get(C + "rate-cards/labor/new/").submit(vals), "SAMPLE labor 2026")
    vals = {"name": "SAMPLE service 2026", "unit": "", "effective_from": START, "effective_to": "", "source_ref": "SAMPLE invented rates", "reason": WHY}
    for i, (p, t, u, b) in enumerate(SERVICE, 1): vals |= {f"process_{i}": p, f"test_{i}": t, f"unit_{i}": u, f"base_{i}": b}
    need(a.get(C + "rate-cards/service/new/").submit(vals), "SAMPLE service 2026")
    pg = a.get(C + f"thresholds/{UNIT}/")
    need(pg.submit({"lower_1": "0", "upper_1": "250000", "approver_1": "Pricing Approver", "lower_2": "250000", "upper_2": "", "approver_2": "Authorized Official", "reason": WHY}, button="Ask for approval"))
    for cat, rate in [("Overhead", "12"), ("Fee", "8"), ("Insurance", "1.5")]:
        need(a.get(C + "markup-bases/").submit({"category": cat, "unit": "", "effective_from": START, "basis": "% of Cost", "rate": rate, "reason": WHY}))
    need(a.get(C + "bonding/").submit({"effective_from": START, "single_capacity": "20000000", "aggregate_capacity": "60000000", "surety_contact": "SAMPLE Surety, 555-0100", "reason": WHY}))
    need(a.get(C + "licences/").submit({"license_id": "", "effective_from": START, "state": "FL", "license_type": "Mechanical contractor", "number": "SAMPLE-CMC-1", "holder": "SAMPLE Holder", "expires": str(TODAY + dt.timedelta(900)), "reason": WHY}))
    need(a.get(C + "registration/").submit({"unit": UNIT, "effective_from": START, "legal_name": "SAMPLE Validation Company, Inc.", "street": "1 SAMPLE Way", "city": "SAMPLE City", "state": "FL", "zip_code": "00000", "phone": "555-0100", "email": "bids@sample.invalid", "uei": "SAMPLEUEI123", "cage": "0SAM1", "sam_expires": str(TODAY + dt.timedelta(300)), "last_checked": str(TODAY), "reason": WHY}))
    for naics in ("238220", "332710", "541330", "811310", "423840"):
        need(a.get(C + "size-status/").submit({"naics_code": naics, "effective_from": START, "status": "Small", "as_of": START, "size_standard": "19000000", "citation": "13 CFR 121.201", "official_source": "eCFR", "section": "121.201", "url": "https://www.ecfr.gov/current/title-13/section-121.201", "applies": "Yes", "rationale": "SAMPLE size standard for validation, not checked for real use", "reason": WHY}))
    need(a.get(C + "cmmc/").submit({"unit": UNIT, "effective_from": START, "status_kind": "Final", "level": "Level 2 (Self)", "identifiers": "SAMPLE0001", "status_date": START, "expires": str(TODAY + dt.timedelta(900)), "last_affirmed": str(TODAY - dt.timedelta(30)), "interval": "365", "interval_citation": "32 CFR 170.22", "official_source": "eCFR", "section": "170.22", "url": "https://www.ecfr.gov/current/title-32/section-170.22", "applies": "Yes", "rationale": "SAMPLE", "reason": WHY}))
    for form, v in [("sam.gov", "30"), ("late-change", "24"), ("supplier rating", "3")]:
        need(a.get(C + "timing/").submit({"value": v, "reason": WHY}, button=form))
    for cls, lo, hi in [("R1 Quantity-based", "-10", "15"), ("R2 Unit-cost from history", "-20", "30"), ("R3 Budget allowance", "-30", "50")]:
        need(a.get(C + "rom/").submit({"rom_class": cls, "mapped_class": "SAMPLE class", "low": lo, "high": hi, "reason": WHY}))
    need(a.get(C + "cost-codes/").submit({"system": "CSI MasterFormat", "reason": WHY}))
    return ppl


def refresh(ppl=None):
    """Signs in again anyone whose session has ended (sessions end after the idle time), and keeps the result."""
    import fcntl
    ppl = ppl or load(); changed = False
    with open(HOME / "signin.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for k, p in ppl.items():
            if "/accounts/" in p.get("/").url:
                for _ in range(4):
                    p.h.cookies.clear()
                    if "/accounts/" not in p.sign_in().url: changed = True; break
                    time.sleep(30 - time.time() % 30 + 1)
                else: raise Refused(f"{p.name} could not sign in again")
        if changed: store(ppl)
    return ppl


def second_person(ppl):
    """Protected settings need a second person: the Compliance Officer approves the tiers and accuracy bands."""
    c = ppl["compliance"]
    for path in ("thresholds/", "rom/"):
        for _ in range(8):
            pg = c.get("/administration/company/" + path)
            try: pg = pg.submit({}, button="^approve", action="approve")
            except NoControl: break
            need(pg)


def everybody_signs_in(ppl):
    for k, p in ppl.items():
        if k != "admin": need(p.sign_in(new_password=p.password + "x"), "My Bids")


if __name__ == "__main__":
    ppl = setup(); everybody_signs_in(ppl); second_person(ppl); store(ppl)
    a = ppl["admin"]; print(a.get("/administration/").text[:900]); print(a.get(f"/administration/company/thresholds/{UNIT}/").text[:300])
