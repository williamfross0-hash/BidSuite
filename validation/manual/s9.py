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

p.on("dialog", lambda d: d.accept())
for kind, a, b, txt in (
    ("Note", (62, 56), None, "SAMPLE verify fire damper"),
    ("Arrow", (60, 40), (66, 38), "SAMPLE check size"),
    ("Cloud", (76, 2), (88, 16), "SAMPLE revised area"),
    ("Highlight", (5, 29), (38, 31), "SAMPLE phase 1"),
    ("Dimension", (0, 57), (50, 57), ""),
):
    tool(kind)
    f("markup-text", txt)
    C(a) if b is None else C(a, b)
    p.wait_for_timeout(900)
tool("Cloud")
s.shot(
    p,
    "t13",
    [
        '[data-tool="Note"]',
        '[data-tool="Arrow"]',
        '[data-tool="Cloud"]',
        '[data-tool="Highlight"]',
        '[data-tool="Dimension"]',
        "#markup-text",
    ],
)
tool("Ruler")
p.check("#snap")
C((0, 33), (40, 33))
s.shot(p, "t14", ['[data-tool="Ruler"]', "#snap", "#readout"])
print(p.inner_text("#readout"))
p.uncheck("#snap")
p.click("#clear")
# detail scale
p.click("#scale-check summary") if not p.evaluate(
    "document.getElementById('scale-check').open"
) else None
p.click("#scale-pick")
C((975, 317), (1155, 317), raw=True)
f("stated-scale", '1/4" = 1\'-0"')
f("written-value", "10'-0\"")
f("scale-view", "Detail 3")
s.shot(p, "t15", ["#scale-pick", "#stated-scale", "#written-value", "#scale-view", "#scale-save"])
p.click("#scale-save")
p.wait_for_timeout(2500)
print(p.text_content("#detail-checks"))
pack("PIPE")
tool("Length")
C((975, 292), (1155, 292), raw=True)
p.select_option("#scale-used", "Detail 3")
f("description", "SAMPLE support angle")
s.shot(p, "t16", ['[data-tool="Length"]', "#scale-used", "#readout"])
save("SAMPLE support angle", "10.0000 LF")
p.select_option("#scale-used", "")
p.check("#overlay-earlier")
p.wait_for_timeout(2500)
s.shot(p, "t17", ["#overlay-earlier", "#show-taken"])
p.uncheck("#overlay-earlier")
p.wait_for_timeout(1200)
p.click("#lists-link")
p.wait_for_timeout(900)
s.shot(p, "t18", [".highlight", ".redo", "#sheet-lines h2"])
it = p.evaluate(
    "[...document.querySelectorAll('#line-rows tr')].find(r=>r.textContent.includes('sloped')).dataset.item"
)
p.click(f'.redo[data-item="{it}"]')
p.wait_for_timeout(1200)
s.shot(p, "t19", ["#message", "#finish"])
p.click("#clear")
print(errs)
s.close()
