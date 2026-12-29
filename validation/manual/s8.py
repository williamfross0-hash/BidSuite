from lib import *

B = q("select bid_id from bid where bid_no='SAMPLE-CLINIC-1'")
U = f"/bids/{B}/"
E = PPL["two_a"]
R = "takeoff/register/"
ids = q(f"select id from takeoff_sheet where bid_id='{B}' order by id").split()
s = S(1700, 960)
W = "two_a"
if not q(f"select replaced_by_id from takeoff_sheet where id={ids[0]}"):
    do = E.get(U + R).submit(
        {"replaces": ids[0], "revision_tag": "1"},
        button="Mark as the revision",
        where=lambda f: dict(f.defaults()).get("sheet") == ids[1],
    )
    print(do.messages()[:2])
V = U + f"takeoff/sheets/{ids[1]}/"
p = s.go(W, V)
errs = []
p.on("pageerror", lambda x: errs.append(str(x)[:100]))
w = 1700
for _ in range(12):  # a window in which one point of the sheet is one pixel
    z = float(p.get_attribute("#overlay", "data-zoom"))
    if abs(z - 1) < 1e-6:
        break
    w += round((1 - z) * 1224)
    p.set_viewport_size({"width": w, "height": 960})
    p.wait_for_timeout(150)
    p.click("#zoom-fit")
    p.wait_for_timeout(700)
print("zoom", z, "window", w)
F = 9
X = lambda x: 90 + x * F
Y = lambda y: 792 - (150 + y * F)
js = """([pts])=>{const v=document.getElementById('overlay');for(const [x,y] of pts){const r=v.getBoundingClientRect();v.dispatchEvent(new MouseEvent('click',{bubbles:true,clientX:Math.round(r.left)+x,clientY:Math.round(r.top)+y}))}}"""


def C(*pts, raw=False):
    p.evaluate(js, [[[x, y] if raw else [X(x), Y(y)] for x, y in pts]])
    p.wait_for_timeout(80)


tool = lambda t: p.click(f'[data-tool="{t}"]')
msg = lambda: p.inner_text("#message")


def f(k, v):
    p.fill(f"#{k}", v)


def pack(x):
    p.select_option("#package", x)


def save(desc, want):
    f("description", desc)
    p.click("#finish")
    p.wait_for_timeout(1300)
    m = msg()
    print(("OK  " if want in m else "BAD ") + m[:150] + " | want " + want)
    return m


s.w = w
# scale
if (
    "No scale check" in p.inner_text("#last-check")
    if p.locator("#last-check").is_visible()
    else True
):
    if not p.evaluate("document.getElementById('scale-check').open"):
        p.click("#scale-check summary")
    p.click("#scale-pick")
    C((0, -3), (40, -3))
    f("stated-scale", '1/8" = 1\'-0"')
    f("written-value", "40'-0\"")
    s.shot(p, "t03", ["#scale-pick", "#stated-scale", "#written-value", "#scale-save"])
    p.click("#scale-save")
    p.wait_for_timeout(2500)
    print(p.text_content("#last-check").split("by")[0].strip())
s.shot(p, "t04", ["#palette", "#bar", "#stage", "#panel", "#readout", "#finish"])
pack("DUCT")
tool("Count")
f("tag", "CD-1")
dif = [(10, 12), (30, 12), (52, 12), (78, 12), (12, 46), (38, 46), (58, 46), (68, 38)]
C(*dif)
f("description", "SAMPLE ceiling diffuser CD-1")
s.shot(p, "t05", ['[data-tool="Count"]', "#tag", "#description", "#readout", "#finish"])
save("SAMPLE ceiling diffuser CD-1", "8.0000 EA")
f("tag", "")
tool("Length")
C((5, 30), (85, 30))
f("vertical-count", "8")
f("vertical-each", "3")
f("description", "SAMPLE 24x12 supply main")
s.shot(
    p, "t06", ['[data-tool="Length"]', "#vertical-count", "#vertical-each", "#readout", "#finish"]
)
save("SAMPLE 24x12 supply main", "104.0000 LF")
f("vertical-count", "")
f("vertical-each", "")
pack("PIPE")
tool("Length")
p.check("#bends")
f("bend-name", "Elbow")
C((44, 20), (64, 20), (64, 10), (84, 10))
f("description", "SAMPLE 1-1/2 in hot water pipe")
s.shot(p, "t07", ['[data-tool="Length"]', "#bends", "#bend-name", "#readout"])
save("SAMPLE 1-1/2 in hot water pipe", "50.0000 LF")
p.wait_for_timeout(600)
print(msg())
p.uncheck("#bends")
pack("DUCT")
tool("Length")
p.click("#curve")
r = 10
import math

C((12, 36))
C((12 + r * math.sin(math.pi / 4), 46 - r * math.cos(math.pi / 4)), (22, 46))
f("description", "SAMPLE curved chase")
s.shot(p, "t08", ['[data-tool="Length"]', "#curve", "#readout"])
save("SAMPLE curved chase", "15.7")
p.click("#curve")
tool("Area")
p.check("#rect")
C((50, 33), (90, 60))
p.click("#deduct")
C((76, 46), (86, 54))
f("description", "SAMPLE storage ceiling")
s.shot(p, "t09", ['[data-tool="Area"]', "#rect", "#deduct", "#readout"])
save("SAMPLE storage ceiling", "1000.0000 SF")
tool("Volume")
C((95, 4), (115, 14))
f("depth", "0.5")
f("description", "SAMPLE equipment pad")
s.shot(p, "t10", ['[data-tool="Volume"]', "#rect", "#depth", "#readout"])
save("SAMPLE equipment pad", "3.7037 CY")
p.uncheck("#rect")
tool("Wall")
C((0, 33), (40, 33))
f("wall-height", "9")
f("description", "SAMPLE wall finish")
s.shot(p, "t11", ['[data-tool="Wall"]', "#wall-height", "#readout"])
save("SAMPLE wall finish", "360.0000 SF")
f("wall-height", "")
tool("Length")
C((5, 40), (25, 40))
f("slope-rise", "6")
f("slope-run", "12")
f("description", "SAMPLE sloped drain")
s.shot(p, "t12", ["#slope-rise", "#slope-run", "#readout"])
save("SAMPLE sloped drain", "22.3607 LF")
f("slope-rise", "")
f("slope-run", "")
tool("Length")
C((0, 24), (40, 24), (40, 0), (0, 0))
p.click("#close-loop")
print("perimeter", p.inner_text("#readout"))
save("SAMPLE room 101 base", "128.0000 LF")
print(errs)
s.close()
