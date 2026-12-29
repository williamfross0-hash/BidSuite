from bidlib import *


def look(g, v, name, marks):
    p = s.go("two_a", U + f"grids/{g}/new/")
    fill(p, v)
    s.shot(p, name, marks)


look(
    "documents",
    {
        "doc_id": "D-001",
        "title": "SAMPLE RFQ 101",
        "document_type": "Solicitation",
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
    "compliance",
    {
        "req_id": "R-001",
        "source_doc_id": "D-001",
        "section_page_clause": "RFQ page 2",
        "obligation": "Give one lump sum price",
        "due_phase": "With Offer",
        "applicability": "Applicable",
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
        "[name=sub_cost]",
        "[name=odc]",
    ],
)
mk = lambda i, c, r: {
    "markup_id": f"M-{i:02}",
    "category": c,
    "basis": "% of Cost",
    "applies_to": "All lines",
    "rate": r,
    "base_from": "Total direct cost (T5)" if c == "Overhead" else "Direct cost plus indirects",
    "on_cost_or_margin": "Markup on Cost",
    "source_approval": "SAMPLE company rates",
}
row(
    "markups",
    mk(1, "Overhead", "0.12"),
    "b14",
    [
        "[name=category]",
        "[name=basis]",
        "[name=rate]",
        "[name=base_from]",
        "[name=on_cost_or_margin]",
    ],
)
row("markups", mk(2, "Fee", "0.08"))
row(
    "quotes",
    {
        "level_id": "L-01",
        "work_package": "Controls",
        "bidder": "SAMPLE Controls Co",
        "internal_quote": "N",
        "quote_ref": "Q-7",
        "quote_date": T,
        "as_of": T,
        "expires": str(due + dt.timedelta(30)),
        "original_amount": "18400",
        "original_attachment": FI["SAMPLE_Quote_Q-7.pdf"],
        "scope_in": "Controls",
        "freight": "Known zero: delivered price",
        "tax": "Known zero: included in quote",
        "bond": "Not applicable: none asked",
        "addenda_ack": "none",
        "lead_time": "6 weeks",
        "selected": "Y",
        "selection_reason": "Only complete quote",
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
row(
    "bidform",
    {
        "bid_line": "0001",
        "bid_item": "0001",
        "form": "Owner",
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
do(E, "grids/bidform/", {"method": "In proportion to Estimate Cost Rollup"}, "^Apply$")
for g in ("estimate", "markups", "bidform"):
    import csv
    import io

    rows = list(
        csv.DictReader(io.StringIO(E.get(U + f"grids/{g}/export/").r.content.decode("utf-8-sig")))
    )
    print(
        g,
        [
            {
                k: v
                for k, v in r.items()
                if k
                in (
                    "Item ID",
                    "Quantity",
                    "Labor Hours",
                    "Labor Cost",
                    "Material Cost",
                    "Total Direct Cost",
                    "Calculated Amount",
                    "Selling Price",
                    "Extended Price",
                    "Unit Price",
                )
            }
            for r in rows
        ][:12],
    )
do(M, "wage-decisions/", {"reason": "SAMPLE: private work, none cited"}, "No wage decision applies")
p = s.go("two_a", U + "pricing-inputs/")
s.shot(
    p,
    "b17",
    [
        "text=Escalation bearer",
        "text=Escalation basis",
        "text=Save the pricing inputs",
        "[name=treatment]",
    ],
)
f = E.get(U + "pricing-inputs/").find_form("Save the pricing inputs")[0]
ks = list(f.fields())
v = {}
for k in ks:
    if "bearer" in k and not k.startswith("source"):
        v[k] = "Company"
    elif "basis" in k and not k.startswith("source"):
        v[k] = "Fixed price, no escalation clause"
    elif k.startswith("source__"):
        v[k] = "RFQ page 2"
do(E, "pricing-inputs/", v, "Save the pricing inputs")
do(E, "pricing-inputs/", {"treatment": "Taxable", "tax_source": "SAMPLE"}, "Save the tax")
r = E.get(U + "contract-terms/")
print(r.text[:1800])
print(E.get(U).text[:2600])
s.close()
