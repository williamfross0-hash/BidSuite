"""Entry grids for the scope records (block B54c; design 7.4f, 7.4 exclusion / allowance /
unresolved_scope, 7.4e quote_distribution, 11.6 grids).

Nine grids on the B19a engine. Each saves through the B54a / B54b service functions
(app/estimating/scope.py, scopeterms.py), so the bid-team, latest-version and F-10 rules
are kept in one place; their refusals come back per column (the column names are the
services' field names). Versioned tables (trade_package, scope_assignment, qualification)
show the latest bid version only. Nothing is deleted (records are never deleted).

TODO(design): 7.4f, 7.4 and 7.4e give these tables no Word or Product 3 template: the
headers are their field names, and the download-log template IDs are the section numbers.
TODO(design): make_or_buy_approval_id and released_by_approval_id reference approval_record
(not built): typed text. Allowance approval_id is not on the grid. Allowance in_gmp is the
"In GMP (Y/N)" column (B92b); blank is Unknown.
TODO(design): 7.4e does not say whether a quote_distribution row for an earlier package
revision may change: it is kept as sent (edits refused); the current revision gets its own
row. Package revisions are read-only here (scopeterms.issue_revision issues them).
"""

from typing import Any

from django.db.models import Model, OuterRef, Subquery

from app.core.models import Item, User
from app.estimating import scope, scopeterms
from app.estimating.grids import KEY_SEP, Column, Grid, GridInputError, register
from app.estimating.models import (
    COVERAGE,
    PACKAGE_PERFORMERS,
    QUALIFICATION_KINDS,
    RESPONSIBILITY,
    SCOPE_PERFORMERS,
    TREATMENTS,
    YES_NO_UNKNOWN,
    Allowance,
    Bid,
    BidPrime,
    ComplianceReq,
    Exclusion,
    PackageRevision,
    Qualification,
    QuoteDistribution,
    QuoteFlowdownException,
    QuoteLevel,
    QuoteScopeItem,
    Risk,
    ScopeAssignment,
    TradePackage,
    UnresolvedScope,
)
from app.estimating.release import latest_version

YN = ("Y", "N")
RESP = ("furnish", "install", "test", "warrant")


def _latest(bid: Bid) -> dict[str, Any]:
    return {"version": latest_version(bid)}


def _yn(name: str) -> Any:
    return lambda row: "Y" if getattr(row, name) else "N"


def _exists(bid: Bid, model: type[Model], field: str, value: str, column: str) -> None:
    """The engine does not parse a grid's first column: check it the way a ref is checked."""
    if not model._default_manager.filter(bid=bid, **{field: value}).exists():
        raise GridInputError({column: f"no {value} on this bid"})


def _parts(grid: Grid, row_id: str, row: Any) -> dict[str, str]:
    """A several-ID row's key: the saved row's, or the typed parts of a new row."""
    if row is not None:
        return {n: str(getattr(row, n)) for n in grid.key_names}
    typed = [n for n in grid.key_names if getattr(grid.column(n), "kind", "") != "formula"]
    return dict(zip(typed, row_id.split(KEY_SEP, len(typed) - 1), strict=True))


# ---- 7.4f trade_package, with its current revision (7.3b, B54b) -------------------------


def _current_revision() -> dict[str, Any]:
    latest = PackageRevision.objects.filter(
        bid=OuterRef("bid"), version=OuterRef("version"), package_id=OuterRef("package_id")
    ).order_by("-seq")
    return {"current_revision": Subquery(latest.values("revision")[:1])}


PACKAGE_TEXTS = (
    "scope_description",
    "inclusions_to_confirm",
    "exclusions_to_confirm",
    "drawing_refs",
    "work_package",
    "make_or_buy_basis",
)


def _save_package(bid: Bid, user: User, row_id: str, v: dict[str, Any], row: Any) -> Any:
    texts = {n: v[n] for n in (*PACKAGE_TEXTS, "make_or_buy_approval_id")}
    return scope.add_package(bid, row_id, v["title"], by=user, performer=v["performer"], **texts)


PACKAGES = Grid(
    key="trade-packages",
    template="7.4f",
    title="Trade packages",
    model=TradePackage,
    scope=_latest,
    annotate=_current_revision,
    initial=lambda bid: {"performer": "Unknown"},
    save=_save_package,
    columns=(
        Column("package_id", "Package ID", required=True),
        Column("title", "Title", required=True),
        Column("scope_description", "Scope Description"),
        Column("inclusions_to_confirm", "Inclusions to Confirm"),
        Column("exclusions_to_confirm", "Exclusions to Confirm"),
        Column("drawing_refs", "Drawing Refs"),
        Column("work_package", "Work Package"),
        Column("performer", "Performer", "choice", (*PACKAGE_PERFORMERS, "Unknown"), required=True),
        Column("make_or_buy_basis", "Make-or-Buy Basis"),
        Column("make_or_buy_approval_id", "Make-or-Buy Approval ID"),
        Column(
            "current_revision",
            "Current Revision",
            "formula",
            formula="the package's latest released revision (7.3b), read-only",
            read=lambda r: r.current_revision or "None released",
        ),
    ),
)


# ---- 7.4f scope_assignment ---------------------------------------------------------------


def _save_assignment(bid: Bid, user: User, row_id: str, v: dict[str, Any], row: Any) -> Any:
    _exists(bid, Item, "item_id", row_id, "item_id")
    return scope.assign(
        bid,
        row_id,
        v["performer"],
        by=user,
        package_id=v["package_id"],
        exclusion_id=v["exclusion_id"],
        allowance_id=v["allowance_id"],
        basis=v["basis"],
        split_explanation=v["split_explanation"],
        **{n: v[n] for n in RESP},
    )


ASSIGNMENTS = Grid(
    key="scope-assignments",
    template="7.4f",
    title="Scope assignments",
    model=ScopeAssignment,
    scope=_latest,
    initial=lambda bid: {n: "Unknown" for n in ("performer", *RESP)},
    save=_save_assignment,
    columns=(
        Column("item_id", "Item ID", required=True),
        Column("package_id", "Package ID", "ref", target=TradePackage, target_id="package_id"),
        Column("performer", "Performer", "choice", SCOPE_PERFORMERS, required=True),
        *(Column(n, n.title(), "choice", RESPONSIBILITY, required=True) for n in RESP),
        Column("exclusion_id", "Exclusion ID", "ref", target=Exclusion, target_id="exclusion_id"),
        Column("allowance_id", "Allowance ID", "ref", target=Allowance, target_id="allowance_id"),
        Column("basis", "Basis"),
        Column("split_explanation", "Split Explanation"),
    ),
)


# ---- 7.4 exclusion, allowance, unresolved_scope -----------------------------------------


def _save_exclusion(bid: Bid, user: User, row_id: str, v: dict[str, Any], row: Any) -> Any:
    return scope.add_exclusion(
        bid,
        row_id,
        v["description"],
        v["reason"],
        v["owner"],
        by=user,
        item_id=v["item_id"],
        bid_item=v["bid_item"],
        disclosed=v["disclosed_in_package"] == "Y",
    )


EXCLUSIONS = Grid(
    key="exclusions",
    template="7.4",
    title="Exclusions",
    model=Exclusion,
    initial=lambda bid: {"disclosed_in_package": "Y"},
    save=_save_exclusion,
    columns=(
        Column("exclusion_id", "Exclusion ID", required=True),
        Column("item_id", "Item ID", "ref", target=Item, target_id="item_id"),
        Column("bid_item", "Bid Item"),
        Column("description", "Description", required=True),
        Column("reason", "Reason", required=True),
        Column("owner", "Owner", required=True),
        Column(
            "disclosed_in_package",
            "Disclosed in Package (Y/N)",
            "choice",
            YN,
            required=True,
            read=_yn("disclosed_in_package"),
        ),
    ),
)


def _save_allowance(bid: Bid, user: User, row_id: str, v: dict[str, Any], row: Any) -> Any:
    return scope.add_allowance(
        bid,
        row_id,
        v["description"],
        v["basis"],
        v["owner"],
        v["amount"],
        by=user,
        item_id=v["item_id"],
        in_gmp=None if not v["in_gmp"] else v["in_gmp"] == "Y",
    )


def _gmp(row: Any) -> str:
    return "" if row.in_gmp is None else ("Y" if row.in_gmp else "N")


ALLOWANCES = Grid(
    key="allowances",
    template="7.4",
    title="Allowances",
    model=Allowance,
    save=_save_allowance,
    columns=(
        Column("allowance_id", "Allowance ID", required=True),
        Column("item_id", "Item ID", "ref", target=Item, target_id="item_id"),
        Column("description", "Description", required=True),
        Column("basis", "Basis", required=True),
        Column("amount", "Amount", "tracked"),
        Column("owner", "Owner", required=True),
        Column("in_gmp", "In GMP (Y/N)", "choice", YN, read=_gmp),
    ),
)


def _save_unresolved(bid: Bid, user: User, row_id: str, v: dict[str, Any], row: Any) -> Any:
    return scope.add_unresolved(
        bid,
        row_id,
        v["description"],
        by=user,
        treatment=v["treatment"],
        owner=v["owner"],
        allowance_id=v["allowance_id"],
        exclusion_id=v["exclusion_id"],
        risk_id=v["risk_id"],
    )


UNRESOLVED = Grid(
    key="unresolved-scope",
    template="7.4",
    title="Unresolved scope",
    model=UnresolvedScope,
    initial=lambda bid: {"treatment": "Unknown"},
    save=_save_unresolved,
    columns=(
        Column("scope_id", "Scope ID", required=True),
        Column("description", "Description", required=True),
        Column("treatment", "Treatment", "choice", TREATMENTS, required=True),
        Column("owner", "Owner"),
        Column("allowance_id", "Allowance ID", "ref", target=Allowance, target_id="allowance_id"),
        Column("exclusion_id", "Exclusion ID", "ref", target=Exclusion, target_id="exclusion_id"),
        Column("risk_id", "Risk ID", "ref", target=Risk, target_id="risk_id"),
    ),
)


# ---- 7.4f quote_scope_item and quote_flowdown_exception (keyed by two IDs) ---------------


def _save_coverage(bid: Bid, user: User, row_id: str, v: dict[str, Any], row: Any) -> Any:
    key = _parts(COVERAGE_GRID, row_id, row)
    _exists(bid, QuoteLevel, "level_id", key["level_id"], "level_id")
    return scope.mark_quote_scope(
        bid, key["level_id"], key["item_id"], v["coverage"], by=user, note=v["note"]
    )


COVERAGE_GRID = Grid(
    key="quote-coverage",
    template="7.4f",
    title="Quote coverage by Item ID",
    model=QuoteScopeItem,
    keys=("level_id", "item_id"),
    save=_save_coverage,
    columns=(
        Column("level_id", "Level ID", required=True),
        Column("item_id", "Item ID", "ref", required=True, target=Item, target_id="item_id"),
        Column("coverage", "Coverage", "choice", COVERAGE, required=True),
        Column("note", "Note"),
    ),
)


def _save_flowdown(bid: Bid, user: User, row_id: str, v: dict[str, Any], row: Any) -> Any:
    key = _parts(FLOWDOWN, row_id, row)
    _exists(bid, QuoteLevel, "level_id", key["level_id"], "level_id")
    return scopeterms.add_flowdown_exception(
        bid, key["level_id"], key["req_id"], v["exception"], by=user
    )


FLOWDOWN = Grid(
    key="flowdown-exceptions",
    template="7.4f",
    title="Quote flowdown exceptions",
    model=QuoteFlowdownException,
    keys=("level_id", "req_id"),
    save=_save_flowdown,
    columns=(
        Column("level_id", "Level ID", required=True),
        Column("req_id", "Req ID", "ref", required=True, target=ComplianceReq, target_id="req_id"),
        Column("exception", "Exception", required=True),
    ),
)


# ---- 7.4f qualification ------------------------------------------------------------------


def _save_qualification(bid: Bid, user: User, row_id: str, v: dict[str, Any], row: Any) -> Any:
    prime = BidPrime.objects.filter(bid=bid, prime_name=v["bid_prime"]).first()
    return scopeterms.add_qualification(
        bid,
        row_id,
        v["kind"],
        v["text"],
        by=user,
        applies_to=v["applies_to"],
        bid_prime_id=prime.pk if prime else None,
        permitted_req_id=v["permitted_req_id"],
        disclosed=v["disclosed"] == "Y",
    )


QUALIFICATIONS = Grid(
    key="qualifications",
    template="7.4f",
    title="Qualifications, clarifications, assumptions and substitutions",
    model=Qualification,
    scope=_latest,
    prefetch=("bid_prime",),
    initial=lambda bid: {"disclosed": "Y"},
    save=_save_qualification,
    columns=(
        Column("qual_id", "Qualification ID", required=True),
        Column("kind", "Kind", "choice", QUALIFICATION_KINDS, required=True),
        Column("text", "Text", required=True),
        Column("applies_to", "Applies To"),
        Column(
            "bid_prime",
            "Bid Prime",
            "ref",
            target=BidPrime,
            target_id="prime_name",
            read=lambda r: r.bid_prime.prime_name if r.bid_prime else "",
        ),
        Column(
            "permitted_req_id",
            "Permitted by Req ID",
            "ref",
            target=ComplianceReq,
            target_id="req_id",
        ),
        Column("disclosed", "Disclosed (Y/N)", "choice", YN, required=True, read=_yn("disclosed")),
    ),
)


# ---- 7.4e quote_distribution (keyed by package, revision and recipient) ------------------


def _save_distribution(bid: Bid, user: User, row_id: str, v: dict[str, Any], row: Any) -> Any:
    key = _parts(DISTRIBUTION, row_id, row)
    current = scopeterms.current_revision(scopeterms._package(bid, key["package"]))
    if row is not None and (current is None or row.package_revision != current.revision):
        raise GridInputError({"package_revision": "an earlier revision's row is kept as sent"})
    if row is None and current is not None:
        if QuoteDistribution.objects.filter(
            bid=bid, package_revision=current.revision, **key
        ).exists():
            raise GridInputError({"recipient": f"already recorded for {current.revision}"})
    return scopeterms.record_distribution(
        bid,
        key["package"],
        key["recipient"],
        by=user,
        sent_date=v["sent_date"],
        quote_level_id=v["quote_level_id"],
        covers_revision=v["covers_revision"],
        released_by_approval_id=v["released_by_approval_id"] or None,
    )


DISTRIBUTION = Grid(
    key="quote-distribution",
    template="7.4e",
    title="Quote distribution log",
    model=QuoteDistribution,
    keys=("package", "package_revision", "recipient"),
    initial=lambda bid: {"covers_revision": "Unknown"},
    save=_save_distribution,
    columns=(
        Column("package", "Package", required=True),
        Column(
            "package_revision",
            "Package Revision",
            "formula",
            formula="the package's current revision when recorded (7.3b)",
            read=lambda r: r.package_revision,
        ),
        Column("recipient", "Recipient", required=True),
        Column("sent_date", "Sent Date", "date"),
        Column("quote_level_id", "Quote Level ID", "ref", target=QuoteLevel, target_id="level_id"),
        Column("covers_revision", "Covers Revision", "choice", YES_NO_UNKNOWN, required=True),
        Column("released_by_approval_id", "Released by Approval ID"),
    ),
)

for _grid in (
    PACKAGES,
    ASSIGNMENTS,
    EXCLUSIONS,
    ALLOWANCES,
    UNRESOLVED,
    COVERAGE_GRID,
    FLOWDOWN,
    QUALIFICATIONS,
    DISTRIBUTION,
):
    register(_grid)


def load() -> None:
    """Called by apps.py; the grids are registered when this module is imported."""
