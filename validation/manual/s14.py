from bidlib import *

do(M, "status/", {"file": EV if "EV" in globals() else FI["SAMPLE_Evidence.pdf"]}, "Submit the bid")
t = E.get(U).text
print(t[t.find("Status:") :][:90])
s.close()
s = S(1360, 900)
s.shot(s.go("two_a", U), "b24", ["text=What is holding this bid", "text=Steps"])
s.shot(
    s.go("two_a", "/service-quotes/new/"),
    "q01",
    [
        "[name=customer]",
        "[name=rfq_po_ref]",
        "[name=funding_source]",
        "[name=due]",
        "[name=strategy]",
    ],
)
s.shot(s.go("two_a", "/practice/"), "b25", ["main input[type=radio]", "text=Start a practice bid"])
s.close()
s = S(1360, 1250)
SQ = q("select b.bid_id from bid b where b.bid_no='SAMPLE-SQ1-run-1228e'")
p = s.go("estimator", f"/service-quotes/{SQ}/lines/")
print(p.inner_text("main")[:1500])
s.shot(
    p,
    "q02",
    [
        "[name=part]",
        "[name=quantity]",
        "[name=labor_hours]",
        "[name=labor_rate]",
        "text=Add the line",
    ],
)
p = s.go("estimator", f"/service-quotes/{SQ}/release/")
print(p.inner_text("main")[:2200])
s.shot(p, "q03", ["main h1", "main button"])


def look(g, v, name, marks):
    p = s.go("two_a", U + f"grids/{g}/new/")
    s.shot(p, name, marks)


s.close()
s = S(1360, 2150)
look(
    "estimate",
    {},
    "b13e",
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
s.close()
