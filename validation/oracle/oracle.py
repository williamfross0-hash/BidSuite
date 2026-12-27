"""The answer key. Works every number out from the master bid's own inputs and the written rules (design 5.1 values and
rounding, 7.6 estimate formulas, 7.4b T6, 7.7 bid form). It imports nothing from BidSuite and never reads BidSuite's results.

Rules used, each with its source:
  R1  quantity with waste = raw x (1 + waste), stored to 4 places, halves up          (8.2, 5.1)
  R2  labor hours = quantity / production rate                                        (7.6)
  R3  labor cost = hours x (base + fringe) x (1 + burden)                             (7.6)
  R4  material = quantity x unit cost; equipment = hours x rate                       (7.6)
  R5  direct cost = labor + material + equipment + subcontract + other                (7.6)
  R6  a stored value is rounded half-up to 4 places; a line is worked in full precision (5.1)
  R7  leveled quote = original + freight + tax + bond + adjustments                   (7.4c T7)
  R8  T6 amount: Fixed = rate; % of Cost = rate x base; Per Duration = rate x duration (7.4b T6)
  R9  % base "Total direct cost" = sum of T5; "plus indirects" adds the non-markup T6 rows; Overhead and Fee are markups (7.6)
  R10 price = cost + markups; markup % = markups / cost; margin = (price - cost) / price (7.6)
  R11 bid line selling = cost rollup + allocated indirects + allocated markup          (7.7)
  R12 unit rate = selling / owner quantity, rounded by the buyer's rule; extended = owner quantity x rate (7.7)
  R13 allocations are in proportion to cost, to the cent, and add up exactly           (7.7 step 2, 5.1)
  R14 money on the bid form is rounded half-up to the cent at the line; the total is the sum of rounded lines (5.1)
"""
from decimal import Decimal as D, ROUND_HALF_UP, getcontext
getcontext().prec = 28; getcontext().rounding = ROUND_HALF_UP
Q4, CENT = D("0.0001"), D("0.01")
r4 = lambda v: v.quantize(Q4, rounding=ROUND_HALF_UP)
cents = lambda v: v.quantize(CENT, rounding=ROUND_HALF_UP)
d = lambda s: D(str(s))
MARKUPS = {"Overhead", "Fee"}


def solve(m, labor, waste):
    """m: master bid; labor: {class: (base, fringe, burden %)} in force for the bid; waste: {unit: %}."""
    quotes = {}
    for q in m.get("quotes", []):
        lev = d(q["amount"]) + d(q["freight"]) + d(q["tax"]) + sum((d(a) for _, a in q.get("adjust", [])), D(0))
        quotes[q["ref"]] = r4(lev)                                                        # R7
    lines, t5 = {}, D(0)
    for i in m["items"]:
        qty = r4(d(i["raw_qty"]) * (1 + d(waste.get(i["unit"], "0")) / 100))               # R1
        o = {"qty": qty, "hours": None, "labor": None, "mat": None, "equip": None, "sub": None, "odc": None}
        parts = []
        if i.get("prod"):
            base, fringe, burden = (d(x) for x in labor[i["wage"]])
            hours = qty / d(i["prod"]); lab = hours * (base + fringe) * (1 + burden / 100)  # R2 R3
            o |= {"hours": r4(hours), "labor": r4(lab)}; parts.append(lab)
        if i.get("mat"): v = qty * d(i["mat"]); o["mat"] = r4(v); parts.append(v)           # R4
        if i.get("eqh"): v = d(i["eqh"]) * d(i["eqr"]); o["equip"] = r4(v); parts.append(v)
        q = next((q for q in m.get("quotes", []) if q["item"] == i["key"] and q.get("selected", True)), None)
        if q: o["sub"] = quotes[q["ref"]]; parts.append(o["sub"])
        if i.get("odc"): o["odc"] = d(i["odc"]); parts.append(o["odc"])
        o["direct"] = r4(sum(parts, D(0))); o["line"] = i["line"]; lines[i["key"]] = o; t5 += o["direct"]  # R5 R6
    rows, ind, mk = [], D(0), D(0)
    for k in m["markups"]:
        if k["basis"] == "Fixed": base, amt = None, d(k["rate"])
        elif k["basis"] == "Per Duration": base, amt = None, r4(d(k["rate"]) * d(k["duration"]))
        else:
            base = t5 if k["base"].startswith("Total direct") else t5 + ind                 # R9
            amt = r4(d(k["rate"]) * base)                                                   # R8
        rows.append({"cat": k["cat"], "base": base, "amount": amt})
        if k["cat"] in MARKUPS: mk += amt
        else: ind += amt
    cost = t5 + ind; price = cost + mk                                                      # R10
    form, roll = {}, {}
    for l in m["lines"]: roll[l["line"]] = sum((o["direct"] for o in lines.values() if o["line"] == l["line"]), D(0))
    for l in m["lines"]: form[l["line"]] = {"rollup": roll[l["line"]], "share_ind": cents(ind * roll[l["line"]] / t5), "share_mk": cents(mk * roll[l["line"]] / t5)}
    return {"quotes": quotes, "lines": lines, "t5": t5, "markups": rows, "indirects": ind, "markup": mk, "cost": cost, "price": price,
            "markup_pct": mk / cost, "margin": (price - cost) / price, "form": form}


def bid_line(l, rollup, alloc_ind, alloc_mk):
    """R11, R12 for one line from the allocations BidSuite chose (they are checked separately by R13)."""
    selling = rollup + alloc_ind + alloc_mk
    if l["kind"] == "UP":
        qty = d(l["owner_qty"]); rate = cents(selling / qty); ext = qty * rate
    else: rate = ext = selling
    return {"selling": r4(selling), "unit": r4(rate), "extended": r4(ext), "difference": r4(ext - selling), "cents": cents(ext)}
