from bidlib import *


def look(g, v, name, marks):
    p = s.go("two_a", U + f"grids/{g}/new/")
    fill(p, v)
    s.shot(p, name, marks)


look(
    "documents",
    {
        "doc_id": "D-003",
        "title": "SAMPLE addendum 1",
        "document_type": "Addendum",
        "date_received": T,
        "precedence_rank": "1",
        "marking": "None",
    },
    "b10",
    [
        "[name=doc_id]",
        "[name=attachment]",
        "[name=date_received]",
        "[name=precedence_rank]",
        "[name=marking]",
    ],
)
look(
    "estimate",
    {
        "item_id": "DUCT-0002",
        "business_unit": "BSV",
        "bid_item": "0001",
        "description": "SAMPLE 24x12 supply main",
        "quantity_source": "Takeoff",
        "prod_rate": "6",
        "prod_basis": "SAMPLE history",
        "wage_class": "Sheet Metal Worker",
        "mat_unit_cost": "14.50",
    },
    "b13",
    [
        "[name=item_id]",
        "[name=quantity_source]",
        "[name=prod_rate]",
        "[name=wage_class]",
        "[name=mat_unit_cost]",
        "[name=equip_hours]",
        "[name=sub_cost]",
        "[name=odc]",
    ],
)
look(
    "quotes",
    {
        "level_id": "L-02",
        "work_package": "Controls",
        "bidder": "SAMPLE Controls Two",
        "quote_ref": "Q-8",
        "as_of": T,
        "original_amount": "19250",
        "freight": "Known zero: delivered price",
    },
    "b15",
    [
        "[name=level_id]",
        "[name=bidder]",
        "[name=as_of]",
        "[name=original_amount]",
        "[name=original_attachment]",
        "[name=freight]",
        "[name=selected]",
    ],
)
look(
    "bidform",
    {
        "bid_line": "0002",
        "bid_item": "0002",
        "description": "SAMPLE lump sum",
        "unit": "LS",
        "unit_rate_basis": "LumpSumLine",
        "rounding_rule": "0.01",
        "line_type": "Base",
        "in_evaluated_total": "Y",
    },
    "b16",
    [
        "[name=bid_line]",
        "[name=bid_item]",
        "[name=unit_rate_basis]",
        "[name=rounding_rule]",
        "[name=line_type]",
        "[name=in_evaluated_total]",
    ],
)
do(
    M,
    "regulation-baseline/",
    {"basis": "Codified FAR and DFARS", "clause_dates": "Not used", "source_ref": "RFQ page 1"},
    "Record the regulation baseline",
)
r = M.get(U + "regulatory-checks/")
hs = [
    a["href"] for a in r.soup.find_all("a", href=re.compile(r"/regulatory-checks/[0-9a-f-]{36}/$"))
]
for h in dict.fromkeys(hs):
    f = M.get(h).find_form("verif|save|record")[0]
    v = {}
    for k in f.fields():
        if k in (
            "official_source",
            "section",
            "url",
            "applies",
            "rationale",
            "verified_value",
            "value",
            "checked_date",
        ):
            v[k] = {
                "official_source": "eCFR",
                "section": "121.201",
                "url": "https://www.ecfr.gov/",
                "applies": "Yes",
                "rationale": "SAMPLE check",
                "verified_value": "19000000",
                "value": "19000000",
                "checked_date": T,
            }[k]
    print("check", M.get(h).submit(v, button="verif|save|record").status)
for n, (w, a) in enumerate(
    [
        ("liquidated damages", "None stated"),
        ("indemnity", "Standard"),
        ("warranty", "One year"),
        ("insurance limits", "Company limits meet it"),
        ("payment terms", "Net 30"),
        ("retainage", "10 percent"),
        ("lien rights", "State law"),
        ("termination", "For convenience"),
        ("dispute", "Mediation"),
        ("consequential", "Mutual waiver"),
    ]
):
    f = M.get(U + "contract-terms/").find_form("Save the answer")[0]
    names = [k for k in f.fields() if k not in ("csrfmiddlewaretoken", "action")]
    if n == 0:
        print(names)
s.shot(
    s.go("two_a", U + "contract-terms/"),
    "b18",
    [
        "main form select",
        "text=What the contract says",
        "text=Where it says so",
        "text=Save the answer",
    ],
)
v = {
    "security_required": "No",
    "bid_validity_days": "60",
    "bid_validity_days_source": "RFQ page 2",
    "delivery_method": "Email",
    "delivery_address": "bids@sample.invalid",
    "deadline_date": str(due),
    "deadline_time": "14:00",
    "deadline_tz": "America/New_York",
    "reps_certs_current": "No" if False else "Yes",
    "reps_certs_checked_date": T,
    "cmmc_required": "None",
}
do(E, "release-inputs/", v, "Save the release inputs")
s.shot(
    s.go("two_a", U + "release-inputs/"),
    "b19",
    [
        "[name=security_required]",
        "[name=bid_validity_days]",
        "[name=delivery_method]",
        "[name=deadline_date]",
        "[name=reps_certs_current]",
        "[name=cmmc_required]",
    ],
)
# takeoff QA answers and sheet progress
p = E.get(U + "takeoff/qa/")
v = {
    k: x
    for pk_ in ("DUCT", "PIPE")
    for c in range(1, 10)
    for k, x in (
        (f"answer|{pk_}|EM-0{c}", "NotApplicable"),
        (f"detail|{pk_}|EM-0{c}", "SAMPLE: none in this scope"),
    )
}
r = p.submit(v, button="Save these answers")
print("qa", r.status, r.messages()[:2])
sid = q(f"select id from takeoff_sheet where bid_id='{B}' and replaced_by_id is null")
do(
    E,
    "takeoff/register/",
    {"progress": "Complete"},
    "Save progress",
    where=lambda f: dict(f.defaults()).get("sheet") == sid,
)
print(E.get(U + "takeoff/").text[:300])
s.shot(s.go("two_a", U + "takeoff/qa/"), "t20", ["main h2"])
EV = FI["SAMPLE_Evidence.pdf"]


def step(n):
    do(E, "", button="Start this step", action=rf"/steps/{n}/start/")


def accept(P, n, kind="step", **x):
    pg = P.get("/approvals/")
    w = lambda f: (
        f.node.find("input", attrs={"name": "item"}) is not None
        and f.node.find("input", attrs={"name": "item"})["value"] == f"{B}:{kind}:{n}"
        and "return_reason" not in f.fields()
    )
    try:
        r = pg.submit({"evidence": EV, **x}, where=w)
    except Exception as e_:
        print("no accept", n, kind, str(e_)[:200])
        return
    print(
        "accept",
        n,
        kind,
        r.status,
        [clean(z.text)[:200] for z in r.soup.select("p.error,.errorlist")][:3],
    )


s.shot(s.go("two_b", "/approvals/"), "b20", ["main h2", "[name=evidence]", "main form button"])
accept(M, 0)
for n in range(1, 7):
    step(n)
    accept(M if n in (1, 3) else E, n, **({"decision": "Bid"} if n == 1 else {}))
print(E.get(U).text[300:2500])
s.close()
