from lib import *
from ui import clean

B = q("select bid_id from bid where bid_no='SAMPLE-CLINIC-1'")
U = f"/bids/{B}/"
E = PPL["two_a"]
M = PPL["two_b"]
due = dt.date.fromisoformat(
    q(f"select (due_at at time zone 'America/New_York')::date from bid where bid_id='{B}'")
    or str(dt.date.today() + dt.timedelta(30))
)
T = str(dt.date.today())
s = S(1360, 1560)
FI = dict(
    x.split("|")
    for x in ["SAMPLE_RFQ.pdf|532", "SAMPLE_Quote_Q-7.pdf|533", "SAMPLE_Evidence.pdf|534", "R1|531"]
)


def do(P, path, v=None, button=None, **k):
    try:
        r = P.get(U + path).submit(v or {}, button=button, **k)
    except Exception as x:
        print("!!", path, type(x).__name__, str(x)[:300])
        return None
    bad = [clean(n.text)[:220] for n in r.soup.find_all(attrs={"role": "alert"})]
    if r.status not in (200, 201) or bad or r.url.rstrip("/").endswith("/new"):
        print("??", path, r.status, (bad or r.messages())[:3])
    return r


def fill(p, v):
    for k, x in v.items():
        l = p.locator(f'main [name="{k}"]').first
        if l.evaluate("e=>e.tagName") == "SELECT":
            o = l.evaluate(
                "(e,x)=>[...e.options].find(o=>o.value==x||o.textContent.trim()==x||o.textContent.trim().startsWith(x))?.value",
                x,
            )
            l.select_option(o)
        else:
            l.fill(x)


def row(g, v, name=None, marks=(), scroll=None, P=E, who="two_a"):
    if q("select 1") and name:
        p = s.go(who, U + f"grids/{g}/new/")
        fill(p, v)
        s.shot(p, name, marks, scroll)
    return do(P, f"grids/{g}/new/", v, "^Save")


pk = lambda k: PPL[k].pk
