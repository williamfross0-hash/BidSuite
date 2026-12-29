from bidlib import *

s.close()
s = S(1360, 900)


def F(g, v, name, marks, scroll=None, who="two_a"):
    p = s.go(who, U + f"grids/{g}/new/")
    fill(p, v)
    s.shot(p, name, marks, scroll)


s.shot(
    s.go("admin", "/administration/company/rate-cards/labor/new/"),
    "s07",
    [
        "[name=name]",
        "[name=unit]",
        "[name=effective_from]",
        "[name=key_1]",
        "[name=base_1]",
        "[name=fringe_1]",
        "[name=burden_1]",
    ],
)
F(
    "documents",
    {
        "doc_id": "D-003",
        "title": "SAMPLE addendum 1",
        "document_type": "Addendum",
        "date_received": T,
        "precedence_rank": "1",
    },
    "b10",
    [
        "[name=doc_id]",
        "[name=attachment]",
        "[name=title]",
        "[name=document_type]",
        "[name=date_received]",
    ],
)
v = {
    "item_id": "DUCT-0002",
    "business_unit": "BSV",
    "bid_item": "0001",
    "quantity_source": "Takeoff",
    "prod_rate": "6",
    "prod_basis": "SAMPLE history",
    "wage_class": "Sheet Metal Worker",
    "mat_unit_cost": "14.50",
}
F(
    "estimate",
    v,
    "b13a",
    ["[name=quantity_source]", "[name=prod_rate]", "[name=wage_class]"],
    "[name=quantity_source]",
)
F(
    "estimate",
    v,
    "b13b",
    ["[name=mat_unit_cost]", "[name=equip_hours]", "[name=equip_rate]"],
    "[name=mat_unit_cost]",
)
F(
    "quotes",
    {
        "level_id": "L-02",
        "work_package": "Controls",
        "bidder": "SAMPLE Controls Two",
        "quote_ref": "Q-8",
        "as_of": T,
    },
    "b15",
    ["[name=level_id]", "[name=item_id]", "[name=bidder]", "[name=as_of]"],
)
F(
    "bidform",
    {
        "bid_line": "0002",
        "bid_item": "0002",
        "description": "SAMPLE lump sum",
        "unit": "LS",
        "unit_rate_basis": "LumpSumLine",
    },
    "b16",
    ["[name=bid_line]", "[name=bid_item]", "[name=unit_rate_basis]"],
)
E_ = "estimator"
SQ = q("select bid_id from bid where bid_no='SAMPLE-SQ1-run-1228e'")
s.shot(s.go(E_, f"/service-quotes/{SQ}/lines/"), "q02", ["main table", "[name=part]"])
s.shot(
    s.go(E_, f"/service-quotes/{SQ}/release/"),
    "q03",
    ["text=Generate the quote letter", "text=Release checklist"],
)
s.shot(
    s.go("two_a", U + "release-inputs/"),
    "b19",
    ["[name=security_required]", "[name=guarantee_rule]", "[name=bid_validity_days]"],
)
s.shot(
    s.go("two_a", U + "release-checks/"),
    "b22",
    ["[name=evidence]", "[name=result_01]", "[name=evidence_01]", "[name=reason_01]"],
)
s.shot(s.go("two_a", U + "outputs/"), "b21", ["main button"])
s.shot(s.go("two_a", U + "grids/markups/"), "b14b", ["main table.grid tbody tr"])
s.close()
