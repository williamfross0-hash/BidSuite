from lib import *

s = S()
W = "two_a"


def fill(p, v):
    for k, x in v.items():
        loc = p.locator(f'main [name="{k}"]').first
        if loc.evaluate("e=>e.tagName") == "SELECT":
            loc.select_option(x)
        else:
            loc.fill(x)


a = lambda name, u, marks, scroll=None, who=W: s.shot(s.go(who, u), name, marks, scroll)
a(
    "s05",
    "/administration/company/role-defaults/",
    [
        "[name=role]",
        "[name=unit]",
        "[name=effective_from]",
        "[name=members]",
        "[name=reason]",
        "text=Save role default",
    ],
    "[name=role]",
    "admin",
)
a(
    "s08",
    "/administration/company/markup-bases/",
    [
        "[name=category]",
        "[name=unit]",
        "[name=basis]",
        "[name=rate]",
        "[name=reason]",
        "text=Save markup base",
    ],
    "[name=rate]",
    "admin",
)
a(
    "b01",
    "/",
    [
        "text=Do this next",
        "text=Then, in this order",
        "text=All your open bids",
        "#quick-menu",
        "#site-search",
    ],
)
p = s.go(W, "/bids/new/")
s.shot(p, "b02", ["text=A construction bid", "text=A service quote", "text=Copy from a past bid"])
p.click("text=A construction bid")
p.wait_for_load_state()
due = str(dt.date.today() + dt.timedelta(30))
NO = "SAMPLE-CLINIC-1"
fill(
    p,
    {
        "bid_no": NO,
        "project_id": "SAMPLE-RFQ-101",
        "name": "SAMPLE clinic HVAC upgrade",
        "location": "SAMPLE City, FL",
        "owner_agency": "SAMPLE Clinic LLC",
        "role": "Prime",
        "procurement_phase": "RFQ",
        "due_date": due,
        "due_time": "14:00",
        "due_tz": "America/New_York",
    },
)
s.shot(
    p,
    "b03",
    [
        "[name=bid_no]",
        "[name=project_id]",
        "[name=owner_agency]",
        "[name=role]",
        "[name=procurement_phase]",
        "[name=price_required]",
        "[name=due_date]",
        "[name=due_tz]",
    ],
)
p.click('main button:has-text("Next")')
p.wait_for_load_state()
fill(
    p,
    {
        "funding_source": "Private",
        "q1_buyer": "SAMPLE Clinic LLC, private owner",
        "q2_selection": "Lowest responsive price",
        "q3_delivery": "Design-bid-build, one contract",
        "evaluated_price_rule": "Sum of all lines (RFQ page 2)",
        "naics_code": "238220",
        "set_aside_type": "None",
        "subcontracting_plan_required": "No",
    },
)
p.locator("main [name=q4_payment]").select_option(label="Lump sum / FFP")
s.shot(
    p,
    "b04",
    [
        "[name=funding_source]",
        "[name=defense_buyer]",
        "[name=q1_buyer]",
        "[name=q2_selection]",
        "[name=q3_delivery]",
    ],
)
s.shot(
    p,
    "b04b",
    [
        "[name=q4_payment]",
        "[name=evaluated_price_rule]",
        "[name=naics_code]",
        "[name=set_aside_type]",
        "[name=subcontracting_plan_required]",
    ],
    "[name=q4_payment]",
)
p.click('main button:has-text("Next")')
p.wait_for_load_state()
p.check('main input[value="Proprietary quotes"]')
s.shot(
    p,
    "b05",
    [
        'input[value="Proprietary quotes"]',
        'input[value="FCI"]',
        'input[value="CUI"]',
        'input[value="Export-controlled"]',
        "[name=none_apply]",
    ],
)
p.click('main button:has-text("Next")')
p.wait_for_load_state()
for k in ("second_reviewer", "pricing_approver", "authorized_official"):
    p.locator(f"main [name={k}]").select_option(label="SAMPLE Two B")
for l in ("SAMPLE Two B",):
    p.locator(f'main label:has-text("{l}") input[type=checkbox]').first.check()
s.shot(
    p,
    "b06",
    [
        "[name=second_reviewer]",
        "[name=pricing_approver]",
        "[name=authorized_official]",
        "[name=members]",
        "text=Start bid",
    ],
)
p.click('main button:has-text("Start bid")')
p.wait_for_load_state()
print(p.url, p.inner_text("main")[:300])
s.shot(p, "b07", ["text=Status", "text=What is holding this bid"])
s.close()
