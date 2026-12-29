from lib import *

import docs

s = S()
W = "two_a"
B = q("select bid_id from bid where bid_no='SAMPLE-CLINIC-1'")
U = f"/bids/{B}/"
E = PPL["two_a"]
M = PPL["two_b"]


def do(P, path, v=None, button=None, **k):
    r = P.get(U + path).submit(v or {}, button=button, **k)
    if r.status not in (200, 201):
        print("!!", path, r.status, r.messages()[:4])
    return r


a = lambda name, u, marks, scroll=None, who=W: s.shot(s.go(who, U + u), name, marks, scroll)
s.shot(
    s.go(W, "/"),
    "b01",
    [
        "text=Do this next",
        "text=Then, in this order",
        "text=All your open bids",
        "#quick-menu",
        "#site-search",
    ],
)
p = s.go(W, U)
s.shot(p, "b07", ["main p strong", "text=What is holding this bid", "text=Steps", "#quick-menu"])
do(E, "", button="Start this step", action="/steps/0/start/")
s.shot(
    s.go("two_b", U + "data-handling/"),
    "b08",
    ["text=What is open on this bid", "[name=tick]", "text=Save the ticks", "text=Approve"],
    "[name=tick]",
)
f = M.get(U + "data-handling/").find_form("Save the ticks")[0]
do(M, "data-handling/", {"tick": [n.get("value") for n in f.fields()["tick"]]}, "Save the ticks")
do(M, "data-handling/", button="Approve")
s.shot(
    s.go("two_b", U + "bid-type/"),
    "b08t",
    ["[name=bid_type]", "[name=reason]", "text=Confirm bid type"],
)
do(M, "bid-type/", {"bid_type": "Commercial"}, "Confirm")
p = s.go(W, U + "files/upload/")
print(p.inner_text("main")[:500])
s.shot(
    p,
    "b09",
    ["[name=file]", "[name=category]", "[name=attest_unclassified]", "main button[type=submit]"],
)
pdf = lambda t, l: docs.pdf(t, l)
F = [
    ("SAMPLE_M-101_Rev0.pdf", open("SAMPLE_M-101_Rev0.pdf", "rb").read()),
    ("SAMPLE_M-101_Rev1.pdf", open("SAMPLE_M-101_Rev1.pdf", "rb").read()),
    (
        "SAMPLE_RFQ.pdf",
        pdf(
            "SAMPLE RFQ 101",
            ["Install HVAC in SAMPLE clinic.", "Lump sum price. Offers due as stated."],
        ),
    ),
    ("SAMPLE_Quote_Q-7.pdf", pdf("SAMPLE QUOTE Q-7", ["Controls package 18,400.00"])),
    ("SAMPLE_Evidence.pdf", pdf("SAMPLE evidence", ["Evidence for training."])),
]
r = do(
    E,
    "files/upload/",
    {"category": ["Proprietary quotes"], "attest_unclassified": "yes"},
    "Upload",
    files={"file": [(n, d, "application/pdf") for n, d in F]},
)
print(r.messages()[:6])
d = E.get(U + "documents/")
print(
    [
        (x.text.strip()[:30], x["href"][-6:])
        for x in d.soup.find_all("a", href=re.compile(r"/files/\d+/$"))
    ]
)
s.close()
