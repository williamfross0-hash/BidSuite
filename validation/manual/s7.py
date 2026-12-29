from lib import *

B = q("select bid_id from bid where bid_no='SAMPLE-CLINIC-1'")
U = f"/bids/{B}/"
E = PPL["two_a"]
s = S()
R = "takeoff/register/"


def sub(v, btn, **w):
    r = E.get(U + R).submit(
        v, button=btn, where=(lambda f: all(dict(f.defaults()).get(k) == x for k, x in w.items()))
    )
    print(btn, r.status, [m for m in r.messages()][:2])
    return r


if q(f"select count(*) from takeoff_sheet where bid_id='{B}'") == "0":
    sub({}, "Add to the Sheet Register", file="530")
    sub({}, "Add to the Sheet Register", file="531")
ids = q(f"select id from takeoff_sheet where bid_id='{B}' order by id").split()
print(ids)
for i, rev in zip(ids, ("0", "1")):
    sub(
        {
            "sheet_number": "M-101",
            "title": "Mechanical plan",
            "discipline": "Mechanical",
            "revision": rev,
            "sheet_date": "2026-12-01" if rev == "0" else "2026-12-15",
        },
        "^Save$",
        sheet=i,
        action="edit",
    )
pg = E.get(U + R)
for fm in pg.forms():
    d = dict(fm.defaults())
    if d.get("action") == "revision":
        print(d, list(fm.fields()), [fm.label(b) for b in fm.buttons()])
s.shot(
    s.go("two_a", U + R),
    "t02",
    ["[name=sheet_number]", "[name=title]", "[name=revision]", "[name=sheet_date]"],
    "[name=sheet_number]",
)
s.close()
