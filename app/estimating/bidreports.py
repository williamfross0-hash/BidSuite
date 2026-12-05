"""Bid-team reports B1 Bid summary and B2 Version comparison (block B63c; design 7.9b B1 and
B2, 7.4c T9 and T12, 5.1, AT-RP10). Each builds a reports.ReportTable for one bid; nothing
is estimated or filled in (an absent value is Unknown) and every figure keeps its marker.

TODO(design): 7.9b B1 "for one bid version": T5, T6, T9 and exclusions are kept per bid, not
per version (B59c2), so every version's summary shows the same estimate, risks and
exclusions; qualifications, T10 and T12 are the version's own.
TODO(design): 7.9b B1 "top risks from T9" names no count or order: every T9 row, by most
likely exposure (largest first, Unknown last). "Contingency": the T6 Contingency rows and the
T9 amounts carried with treatment Contingency, each its own line.
TODO(design): 7.9b B1 "open material items with owners": open_item is not built and the
Missing Inputs panel's materiality is Unknown (4D.2): every Missing Inputs entry is listed
with its owner and materiality.
TODO(design): 7.9b B2 "lines": the version's T10 bid-form lines (bid_line), compared with
scope assignments (Item ID) and qualifications (Qualification ID); exclusions are per bid
(the same in every version), so no difference can show. "Change in total": the T10 total.
"""

from collections.abc import Callable, Iterable, Mapping
from decimal import Decimal

from django.db.models import Model

from app.core.models import User
from app.estimating import markups, missing
from app.estimating.grids import tracked_text
from app.estimating.models import (
    Bid,
    BidformLine,
    BidVersion,
    Exclusion,
    Markup,
    Qualification,
    ReleaseCheck,
    Risk,
    ScopeAssignment,
)
from app.estimating.reconcile import tracked
from app.estimating.reports import (
    BidReport,
    ReportRefused,
    ReportTable,
    money_text,
    register_bid,
    total_text,
)
from app.rules.contracts import Marker
from app.rules.tracked import Total, Tracked, total

SUMMARY_HEADERS = ("Section", "ID", "Description", "Owner", "Value", "Status or detail")
COMPARE_HEADERS = ("Section", "ID", "Change", "Field", "Old", "New")
PER_BID_NOTE = (
    "T5 estimate lines, T6 markups, T9 risks and exclusions are kept per bid, so every "
    "version shows the same ones; T10, qualifications, scope and T12 are per version."
)
HUNDRED = Tracked(Decimal(100), Marker.NONE)


def _version(bid: Bid, filters: Mapping[str, str], name: str, label: str) -> BidVersion:
    text = filters.get(name, "").strip()
    versions = BidVersion.objects.filter(bid=bid)
    if not text:
        found = versions.order_by("-seq").first()
    elif text.isdigit():
        found = versions.filter(seq=int(text)).first()
    else:
        found = None
    if found is None:
        raise ReportRefused(f"{label}: choose a version of this bid.")
    return found


def _person(user: User | None) -> str:
    if user is None:
        return "Unknown"
    return user.get_full_name() or user.get_username()


def percent(t: Tracked) -> str:
    """A fraction as a percentage rounded half-up to two places, marker kept (5.1)."""
    if t.value is None:
        return tracked_text(t)
    return f"{tracked_text((t * HUNDRED).to_cents())} %"


def _t10_total(version: BidVersion) -> Total:
    lines = BidformLine.objects.filter(bid_id=version.bid_id, version=version)
    return total(tracked(ln, "extended").to_cents() for ln in lines)


def _risk_order(r: Risk) -> tuple[bool, Decimal]:
    likely = tracked(r, "likely")
    return (likely.value is None, -(likely.value or Decimal(0)))


def summary(user: User, bid: Bid, filters: Mapping[str, str]) -> ReportTable:
    """B1 Bid summary for one version (AT-RP10)."""
    version = _version(bid, filters, "version", "Version")
    ps = markups.price_summary(bid)
    rows: list[tuple[str, ...]] = [
        ("Price", "T5", "Total direct cost", "", total_text(ps.direct), ""),
        ("Price", "T6", "Indirects", "", total_text(ps.indirects), ""),
        ("Price", "T6", "Markups", "", total_text(ps.markups), ""),
        ("Price", "7.6", "Cost (direct + indirects)", "", money_text(ps.cost), ""),
        ("Price", "7.6", "Price", "", money_text(ps.price), ""),
        ("Price", "7.6", "Markup on cost", "", percent(ps.markup), ""),
        ("Price", "7.6", "Margin on revenue", "", percent(ps.margin), ""),
    ]
    t10 = _t10_total(version)
    rows.append(("Price", "T10", "Bid form total (this version)", "", total_text(t10), ""))
    t6 = Markup.objects.filter(bid=bid, category="Contingency")
    contingency = [tracked(m, "amount") for m in t6]
    risks = sorted(Risk.objects.filter(bid=bid).select_related("owner"), key=_risk_order)
    carried = [tracked(r, "carried") for r in risks if r.treatment == "Contingency"]
    rows += [
        ("Contingency", "T6", "Contingency rows", "", total_text(total(contingency)), ""),
        ("Contingency", "T9", "Risk carried as contingency", "", total_text(total(carried)), ""),
    ]
    for r in risks:
        detail = f"Treatment {r.treatment or 'Unknown'}; material {r.material}; {r.status}"
        likely, kept = money_text(tracked(r, "likely")), money_text(tracked(r, "carried"))
        value = f"likely {likely}; carried {kept}"
        rows.append(("Risk (T9)", r.risk_id, r.description, _person(r.owner), value, detail))
    for e in Exclusion.objects.filter(bid=bid).order_by("exclusion_id"):
        rows.append(("Exclusion", e.exclusion_id, e.description, e.owner, "", e.reason))
    for q in Qualification.objects.filter(bid=bid, version=version).order_by("qual_id"):
        shown = "Disclosed" if q.disclosed else "Not disclosed"
        rows.append(("Qualification", q.qual_id, q.text, "", q.kind, shown))
    for m in missing.missing_inputs(bid):
        detail = f"{m.step_words}; materiality {m.materiality}"
        rows.append(("Open item", m.field_key, m.label, m.owner, m.marker, detail))
    checks = ReleaseCheck.objects.filter(bid=bid, version=version).select_related("checked_by")
    results = {"Pass": 0, "Fail": 0, "N/A": 0, "": 0}
    for c in checks.order_by("check_id"):
        results[c.result if c.result in results else ""] += 1
        detail = f"N/A: {c.na_reason}" if c.result == "N/A" else str(c.check_date or "")
        rows.append(("Release check (T12)", c.check_id, c.check_text, _person(c.checked_by)
                     if c.checked_by else "", c.result or "Not checked", str(detail)))  # fmt: skip
    totals = (
        ("Price", money_text(ps.price)),
        ("Margin on revenue", percent(ps.margin)),
        ("Bid form total (this version)", total_text(t10)),
        ("Release checks (T12)", f"Pass {results['Pass']}, Fail {results['Fail']}, "
         f"N/A {results['N/A']}, not checked {results['']}"),
    )  # fmt: skip
    return ReportTable(
        "B1",
        "Bid summary",
        f"{bid.bid_no} version {version.seq} ({version.status})",
        SUMMARY_HEADERS,
        tuple(rows),
        totals,
        notes=(PER_BID_NOTE,),
    )


Field = tuple[str, Callable[[Model], str]]


def _plain(name: str) -> Field:
    return name, lambda row: str(getattr(row, name) if getattr(row, name) is not None else "")


def _tracked(name: str, money: bool = False) -> Field:
    show = money_text if money else tracked_text
    return name, lambda row: show(tracked(row, name))


T10_FIELDS = (
    _plain("description"),
    _tracked("owner_qty"),
    _tracked("internal_qty"),
    _plain("unit"),
    _tracked("unit_price", True),
    _tracked("extended", True),
)
SCOPE_FIELDS = tuple(
    _plain(n)
    for n in (
        "package_id", "performer", "furnish", "install", "test", "warrant",
        "exclusion_id", "allowance_id", "basis",
    )
)  # fmt: skip
QUAL_FIELDS = tuple(_plain(n) for n in ("kind", "text", "applies_to", "bid_prime_id", "disclosed"))


def _diff(
    section: str,
    old: Iterable[Model],
    new: Iterable[Model],
    key: str,
    fields: tuple[Field, ...],
    names: tuple[str, str],
) -> list[tuple[str, ...]]:
    """Every added, removed and changed row, one line per field, with old and new values."""
    before = {str(getattr(r, key)): r for r in old}
    after = {str(getattr(r, key)): r for r in new}
    out: list[tuple[str, ...]] = []
    for rid in sorted(before.keys() | after.keys()):
        a, b = before.get(rid), after.get(rid)
        for name, show in fields:
            if a is None and b is not None:
                out.append((section, rid, "Added", name, f"Not in {names[0]}", show(b)))
            elif b is None and a is not None:
                out.append((section, rid, "Removed", name, show(a), f"Not in {names[1]}"))
            elif a is not None and b is not None and show(a) != show(b):
                out.append((section, rid, "Changed", name, show(a), show(b)))
    return out


def comparison(user: User, bid: Bid, filters: Mapping[str, str]) -> ReportTable:
    """B2 Version comparison (AT-RP10): T10 lines, scope assignment, qualifications, total."""
    new = _version(bid, filters, "to", "Compare to")
    if not filters.get("from", "").strip():
        raise ReportRefused("Compare from: choose the earlier version.")
    old = _version(bid, filters, "from", "Compare from")
    if old.pk == new.pk:
        raise ReportRefused("Choose two different versions.")
    names = (f"version {old.seq}", f"version {new.seq}")
    rows: list[tuple[str, ...]] = []
    for section, model, key, fields in (
        ("Bid form line (T10)", BidformLine, "bid_line", T10_FIELDS),
        ("Scope assignment", ScopeAssignment, "item_id", SCOPE_FIELDS),
        ("Qualification", Qualification, "qual_id", QUAL_FIELDS),
    ):
        rows += _diff(
            section,
            model.objects.filter(bid=bid, version=old),
            model.objects.filter(bid=bid, version=new),
            key,
            fields,
            names,
        )
    before, after = _t10_total(old), _t10_total(new)
    change = after.as_tracked() - before.as_tracked()
    totals = (
        (f"Total, {names[0]}", total_text(before)),
        (f"Total, {names[1]}", total_text(after)),
        ("Change in total", money_text(change)),
    )
    return ReportTable(
        "B2",
        "Version comparison",
        f"{bid.bid_no} {names[0]} → {names[1]}",
        COMPARE_HEADERS,
        tuple(rows),
        totals,
        notes=(PER_BID_NOTE,),
    )


register_bid(BidReport("B1", "Bid summary", summary, ("version",)))
register_bid(BidReport("B2", "Version comparison", comparison, ("from", "to")))
