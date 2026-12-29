from bidlib import *

exec(
    open("/tmp/man/s12.py")
    .read()
    .split("EV=FI")[1]
    .join(["EV=FI", ""])
    .split("s.shot(s.go('two_b','/approvals/')")[0]
)
if "Start this step" in E.get(U).text:
    step(7)
s.shot(s.go("two_b", "/approvals/"), "b20", ["main h2", "[name=evidence]", "main form button"])
accept(M, 7, "review")
accept(M, 7, "price")
step(8)
for i, (t, p_) in enumerate((("Signed offer", "Y"),), 1):
    do(
        E,
        "grids/package/new/",
        {
            "pkg_item_id": "PK-01",
            "item": t,
            "volume": "1",
            "format": "PDF",
            "copies": "1",
            "signature_required": "Y",
            "signer": pk("two_b"),
            "prepared_by": pk("two_a"),
            "status": "Complete",
            "file": FI["SAMPLE_Evidence.pdf"],
            "is_price_item": p_,
        },
        "^Save",
    )
    do(M, "grids/package/rows/PK-01/", {"checked_by": pk("two_b")}, "^Save")
s.shot(s.go("two_a", U + "outputs/"), "b21", ["main button"])
pg = E.get(U + "outputs/")
for fm in pg.forms():
    d = dict(fm.defaults())
    if d.get("kind") in ("price-schedule", "estimate-boe", "compliance-xref", "release-record"):
        r = E.get(U + "outputs/").submit(
            {}, where=lambda f: dict(f.defaults()).get("kind") == d["kind"]
        )
        print(d["kind"], r.status)
accept(E, 8)
na = {
    "06": "No bid guarantee asked",
    "07": "Private bid",
    "08": "Private bid",
    "09": "Private bid",
    "10": "No form edition required",
    "18": "No state certification or goal",
    "19": "No set-aside",
    "20": "No plan required",
    "21": "Private bid",
}
r = E.get(U + "release-checks/").submit(
    {
        "evidence": EV,
        **{f"result_{n:02}": "Pass" for n in range(1, 22) if n != 17 and f"{n:02}" not in na},
    },
    button="Save the results",
)
print([clean(x.text)[:200] for x in r.soup.find_all(attrs={"role": "alert"})][:5])
r = M.get(U + "release-checks/").submit(
    {k: v for c, w in na.items() for k, v in ((f"result_{c}", "N/A"), (f"reason_{c}", w))},
    button="Save the results",
)
print([clean(x.text)[:200] for x in r.soup.find_all(attrs={"role": "alert"})][:5])
s.shot(
    s.go("two_a", U + "release-checks/"),
    "b22",
    ["[name=evidence]", "[name=result_01]", "[name=evidence_01]", "[name=reason_01]"],
)
do(M, "status/", {"file": EV}, "Record independent price")
step(9)
accept(M, 9)
print(E.get(U).text[300:900])
p = s.go("two_b", U + "status/")
print(p.inner_text("main")[:900])
s.shot(p, "b23", ["[name=file]", "text=Submit the bid"])
s.close()
