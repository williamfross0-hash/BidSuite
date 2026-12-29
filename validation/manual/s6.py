from lib import *

B = q("select bid_id from bid where bid_no='SAMPLE-CLINIC-1'")
U = f"/bids/{B}/"
E = PPL["two_a"]
M = PPL["two_b"]
s = S()


def do(P, path, v=None, button=None, **k):
    r = P.get(U + path).submit(v or {}, button=button, **k)
    if r.status not in (200, 201) or any("ot saved" in m for m in r.messages()):
        print("!!", path, r.status, r.messages()[:4])
    return r


T = "takeoff/intake/"
p = s.go("two_a", U + T)
s.shot(p, "t00", ["[name=units]", "text=Open the intake"])
do(E, T, {"units": "Imperial"}, "Open the intake")
do(
    E,
    T,
    {
        "q_scope": "SAMPLE ductwork, diffusers and hot water pipe",
        "q_role": "Prime",
        "q_basics": "SAMPLE clinic HVAC upgrade",
        "q_units_standard": "Imperial",
        "q_waste_rounding": "Waste by unit",
        "q_specifications": "SAMPLE spec 23",
        "q_alternates": "None",
        "q_detail_level": "Line by line",
        "q_output": "Workbook",
    },
    "Save answers",
)
do(
    E,
    T,
    {
        "units": "Imperial",
        "scope_included": "SAMPLE ductwork, diffusers, pipe",
        "scope_excluded": "None",
        "tolerance": "2",
    },
    "^Save$",
)
for px, d in (("DUCT", "Ductwork and diffusers"), ("PIPE", "Hot water pipe"), ("CTRL", "Controls")):
    do(
        E,
        T,
        {"prefix": px, "scope_description": d, "inclusions": d, "exclusions": "None"},
        "Add package",
    )
for u, w in (("LF", "5"), ("SF", "10"), ("EA", "0"), ("CY", "5")):
    do(E, T, {"package": "", "unit": u, "waste": w}, "Save waste factor")
p = s.go("two_a", U + T)
s.shot(
    p,
    "t01",
    ["[name=tolerance]", "[name=prefix]", "text=Add package", "text=Waste factors"],
    "[name=tolerance]",
)
do(E, T, button="Complete intake")
R = "takeoff/register/"
f = lambda n: q(f"select file_id from bid_file where bid_ref='{B}' and original_name='{n}'")
print(
    q("select column_name from information_schema.columns where table_name='bid_file'").replace(
        "\n", " "
    )
)
s.close()
