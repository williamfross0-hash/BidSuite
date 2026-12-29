from lib import *
from ui import clean

B = q("select bid_id from bid where bid_no='SAMPLE-CLINIC-1'")
U = f"/bids/{B}/"
E = PPL["two_a"]
M = PPL["two_b"]
due = dt.date.fromisoformat(
    q(f"select (due_at at time zone 'America/New_York')::date from bid where bid_id='{B}'")
    or str(dt.date.today() + dt.timedelta(30))
)
T = str(dt.date.today())
s = S(1360, 900)
FI = dict(
    x.split("|")
    for x in ["SAMPLE_RFQ.pdf|532", "SAMPLE_Quote_Q-7.pdf|533", "SAMPLE_Evidence.pdf|534", "R1|531"]
)


def do(P, path, v=None, button=None, **k):
    try:
        r = P.get(U + path).submit(v or {}, button=button, **k)
    except Exception as x:
        print("!!", path, type(x).__name__, str(x)[:300])
        return None
    bad = [clean(n.text)[:220] for n in r.soup.find_all(attrs={"role": "alert"})]
    if r.status not in (200, 201) or bad or r.url.rstrip("/").endswith("/new"):
        print("??", path, r.status, (bad or r.messages())[:3])
    return r


def fill(p, v):
    for k, x in v.items():
        l = p.locator(f'main [name="{k}"]').first
        if l.evaluate("e=>e.tagName") == "SELECT":
            o = l.evaluate(
                "(e,x)=>[...e.options].find(o=>o.value==x||o.textContent.trim()==x||o.textContent.trim().startsWith(x))?.value",
                x,
            )
            l.select_option(o)
        else:
            l.fill(x)


def row(g, v, name=None, marks=(), scroll=None, P=E, who="two_a"):
    if q("select 1") and name:
        p = s.go(who, U + f"grids/{g}/new/")
        fill(p, v)
        s.shot(p, name, marks, scroll)
    return do(P, f"grids/{g}/new/", v, "^Save")


pk = lambda k: PPL[k].pk
row(
    "documents",
    {
        "doc_id": "D-001",
        "attachment": FI["SAMPLE_RFQ.pdf"],
        "title": "SAMPLE RFQ 101",
        "document_type": "Solicitation",
        "revision": "0",
        "date_received": T,
        "received_from": "SAMPLE Clinic LLC",
        "precedence_rank": "1",
        "marking": "None",
        "vector_or_raster": "Vector",
    },
    "b10",
    [
        "[name=doc_id]",
        "[name=attachment]",
        "[name=date_received]",
        "[name=precedence_rank]",
        "[name=marking]",
    ],
    None,
)
row(
    "documents",
    {
        "doc_id": "D-002",
        "attachment": FI["R1"],
        "title": "SAMPLE drawing M-101",
        "document_type": "Drawings",
        "revision": "1",
        "date_received": T,
        "received_from": "SAMPLE Clinic LLC",
        "precedence_rank": "2",
        "marking": "None",
    },
)
row(
    "compliance",
    {
        "req_id": "R-001",
        "source_doc_id": "D-001",
        "section_page_clause": "RFQ page 2",
        "obligation": "Give one lump sum price",
        "due_phase": "With Offer",
        "applicability": "Applicable",
        "rationale": "Stated in the RFQ",
        "responsible_role": "Bid Manager",
        "responsible_person": pk("two_b"),
        "destination": "Form",
        "status": "Closed",
        "reviewer": pk("two_b"),
        "review_date": T,
    },
    "b11",
    [
        "[name=req_id]",
        "[name=source_doc_id]",
        "[name=section_page_clause]",
        "[name=obligation]",
        "[name=due_phase]",
        "[name=applicability]",
    ],
)
for i, (ev, d, t) in enumerate(
    [
        ("Questions Due", 12, "16:00"),
        ("Quote Cutoff", 6, "17:00"),
        ("Price Approval", 3, "12:00"),
        ("Addenda Check", 1, "10:00"),
        ("Sign-off", 1, "15:00"),
        ("Delivery", 0, "14:00"),
    ],
    1,
):
    row(
        "calendar",
        {
            "event_id": f"C-{i:02}",
            "event": ev,
            "due_date": str(due - dt.timedelta(d)),
            "due_time": t,
            "due_tz": "America/New_York",
            "controlling_source": "RFQ page 1",
            "owner": pk("two_a"),
            "status": "Planned",
        },
    )
items = [
    l.split("|")
    for l in q(
        f"select l.item_id,l.description from takeoff_detail_line l where l.bid_id='{B}' order by l.item_id"
    ).split("\n")
]
print(items)
for px, d in (("DUCT", "Ductwork"), ("PIPE", "Hot water pipe"), ("CTRL", "Controls")):
    row(
        "trade-packages",
        {
            "package_id": "TP-" + px,
            "title": d,
            "scope_description": d,
            "performer": "Subcontract" if px == "CTRL" else "Self-perform",
            "make_or_buy_basis": "Company capability",
        },
    )
first = True
for it, d in items:
    v = {
        "item_id": it,
        "package_id": "TP-" + it[:4],
        "performer": "Self-perform",
        "furnish": "Company",
        "install": "Company",
        "test": "Company",
        "warrant": "Company",
        "basis": "SAMPLE scope decision",
    }
    row(
        "scope-assignments",
        v,
        "b12" if first else None,
        [
            "[name=item_id]",
            "[name=package_id]",
            "[name=performer]",
            "[name=furnish]",
            "[name=install]",
            "[name=test]",
            "[name=warrant]",
        ],
    )
    first = False
NA = "Not applicable: not used on this line"
cost = {"DUCT-0001": ("2", "85"), "DUCT-0002": ("6", "14.50"), "PIPE-0001": ("5", "9.25")}
for n, (it, d) in enumerate(items):
    pr, mat = cost.get(it, ("10", "4"))
    v = {
        "item_id": it,
        "business_unit": UNIT if "UNIT" in globals() else "BSV",
        "bid_item": "0001",
        "description": d,
        "quantity_source": "Takeoff",
        "prod_rate": pr,
        "prod_basis": "SAMPLE history",
        "wage_class": "Pipefitter" if it.startswith("PIPE") else "Sheet Metal Worker",
        "mat_unit_cost": mat,
        "equip_hours": NA,
        "equip_rate": NA,
        "sub_cost": NA,
        "odc": NA,
        "basis_notes": "SAMPLE basis",
        "estimator": pk("two_a"),
        "confidence": "High",
    }
    row(
        "estimate",
        v,
        "b13" if it == "DUCT-0002" else None,
        [
            "[name=item_id]",
            "[name=quantity_source]",
            "[name=prod_rate]",
            "[name=wage_class]",
            "[name=mat_unit_cost]",
            "[name=sub_cost]",
            "[name=odc]",
        ],
    )
s.close()
