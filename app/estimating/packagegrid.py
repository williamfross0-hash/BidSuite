"""The T11 package index grid (block B25b; design 7.4c T11, 4D.4 D, 11.6 grids).

The Product 3 Word "T11. Package index" on the B19a grid engine: its 17 headers word for
word in Word order (Appendix B Q24), one set of rows per bid version (7.4c extension
version_id); the grid shows and adds rows on the bid's latest version, as T10 and T12 do.
The 7.4c extension is_price_item and the B25b extension edition_explanation are row-form
inputs, not exported.

Rules (7.4c T11):
- Checked By "must differ from prepared_by (proposed; mirrors the Second Reviewer rule)":
  refused here and by the database CHECK package_item_checker_not_preparer.
- Signer "user (Authorized Official where a signature is required)": with Signature
  Required Y the signer is the bid's Authorized Official.
- Form Edition Required "Not verified until a regulatory_check (4D) exists": the marker is
  "" only when release.verified_editions() finds the 4D.4 D FormEdition check.

Build choices (B25b plan, standing approval 2026-11-30), each TODO(design):
- Checked By is recorded by the checker themselves (a check is the person's own act, as on
  T12); Check Date is set to that day and is not typed.
- Page Limit and Copies: a whole number of 1 or more, blank = Unknown (7.4c "+ _m").
- The required-edition marker is set when the row is saved; release check 10 reads the
  regulatory checks again when it runs.
"""

from typing import Any

from django.db import IntegrityError, transaction
from django.utils import timezone

from app.core.audit import audit_context
from app.core.models import User
from app.estimating import release
from app.estimating.grids import Column, Grid, GridInputError, register
from app.estimating.models import Bid, ComplianceReq, PackageItem
from app.estimating.transitions import is_authorized_official
from app.rules.contracts import Marker

YN = ("Y", "N")
NOT_VERIFIED = Marker.NOT_VERIFIED.value


def _yn(value: bool | None) -> str:
    return "" if value is None else ("Y" if value else "N")


def _signature(row: PackageItem) -> str:
    return _yn(row.signature_required)


def _price_item(row: PackageItem) -> str:
    return _yn(row.is_price_item)


def _check_date(row: PackageItem) -> str:
    return "" if row.check_date is None else row.check_date.isoformat()


def _edition_marker(row: PackageItem) -> str:
    return row.form_edition_required_m or "Verified (4D.4 D regulatory check)"


def _scope(bid: Bid) -> dict[str, Any]:
    return {"version": release.latest_version(bid)}


def _refusals(
    bid: Bid, user: User, values: dict[str, Any], row: PackageItem | None
) -> dict[str, str]:
    errors: dict[str, str] = {}
    checker, preparer = values["checked_by"], values["prepared_by"]
    if checker is not None and checker == preparer:
        errors["checked_by"] = "Checked By must differ from Prepared By (7.4c T11)"
    earlier = None if row is None else row.checked_by
    if checker is not None and checker != earlier and checker != user:
        errors["checked_by"] = "only the checker records their own check"
    if values["signature_required"] == "Y":
        signer = values["signer"]
        if signer is None or not is_authorized_official(bid, signer):
            errors["signer"] = "a required signature is the bid's Authorized Official's (7.4c T11)"
    return errors


def save(bid: Bid, user: User, pkg_item_id: str, values: dict[str, Any], row: Any) -> PackageItem:
    """The grid's save hook: the T11 rules, then one save() on the latest version."""
    version = release.latest_version(bid)
    if version is None:
        raise GridInputError({"": "the bid has no version"})
    errors = _refusals(bid, user, values, row)
    if errors:
        raise GridInputError(errors)
    if row is None:
        row = PackageItem(bid=bid, version=version, pkg_item_id=pkg_item_id, created_by=user)
    else:
        row.updated_by = user
    saved: PackageItem = row
    earlier = row.checked_by_id
    for name in ("req_id", "item", "form_number", "form_edition_required", "form_edition_used"):
        setattr(row, name, values[name] or ("" if name != "req_id" else None))
    for name in ("volume", "format", "status", "edition_explanation"):
        setattr(row, name, values[name])
    for name in ("page_limit", "copies"):
        setattr(row, name, values[name])
        setattr(row, f"{name}_m", Marker.UNKNOWN.value if values[name] is None else "")
    row.signature_required = (
        None if not values["signature_required"] else values["signature_required"] == "Y"
    )
    row.is_price_item = values["is_price_item"] == "Y"
    if row.is_price_item and not version.price_required:  # 7.3a.6 trigger, G-3 (B61a)
        raise GridInputError({"is_price_item": "this bid version does not require a price"})
    row.signer, row.prepared_by, row.file = values["signer"], values["prepared_by"], values["file"]
    row.checked_by = values["checked_by"]
    if row.checked_by_id != earlier:
        row.check_date = None if row.checked_by is None else timezone.localdate()
    verified = release.verified_editions(bid, version, {pkg_item_id: row.form_edition_required})
    row.form_edition_required_m = "" if pkg_item_id in verified else NOT_VERIFIED
    try:
        with transaction.atomic(), audit_context(person=str(user.pk), source="user"):
            row.save()
    except IntegrityError as exc:
        raise GridInputError({"": f"refused by the database: {exc}"}) from exc
    return saved


def _form_warnings(bid: Bid) -> list[str]:
    """7.10 form fill review (B81b, AT-F3): each blank field of a filled form is a warning on
    the Package page until it is filled or marked Not applicable with a reason."""
    from app.forms.review import warnings  # forms imports estimating; read at call time

    return [
        f"{w.fill.file.name}: {w.label} is blank (bid field: {w.bid_field or 'none named'}; "
        f"{w.reason})"
        for w in warnings(bid)
    ]


def load() -> None:
    """Called by apps.py; the grid is registered when this module is imported."""


GRID = register(
    Grid(
        key="package",
        template="T11",
        title="Package index",
        notices=_form_warnings,  # B81b, 7.10: warnings only, no release check
        model=PackageItem,
        save=save,
        scope=_scope,
        prefetch=("signer", "prepared_by", "checked_by", "file"),
        columns=(
            Column("pkg_item_id", "Package Item ID", required=True),
            Column(
                "req_id", "Required By (Req ID)", "ref", target=ComplianceReq, target_id="req_id"
            ),
            Column("item", "Item", required=True),
            Column("form_number", "Form Number"),
            Column("form_edition_required", "Form Edition Required"),
            Column("form_edition_used", "Form Edition Used"),
            Column("volume", "Volume"),
            Column("format", "Format"),
            Column("page_limit", "Page Limit", "rank"),
            Column("copies", "Copies", "rank"),
            Column("signature_required", "Signature Required (Y/N)", "choice", YN, read=_signature),
            Column("signer", "Signer", "person"),
            Column("prepared_by", "Prepared By", "person"),
            Column("status", "Status"),
            Column("file", "File", "file"),
            Column("checked_by", "Checked By", "person"),
            Column(
                "check_date",
                "Check Date",
                "formula",
                formula="Set when Checked By is recorded (the day)",
                read=_check_date,
            ),
            Column(
                "form_edition_required_m",
                "Form Edition Required verification",
                "formula",
                formula="Not verified until a FormEdition regulatory check exists (4D.4 D)",
                read=_edition_marker,
                listed=False,
                export=False,
            ),
            Column(
                "edition_explanation",
                "Explanation when the edition used differs (T12 check 10)",
                listed=False,
                export=False,
            ),
            Column(
                "is_price_item",
                "Price item (Y/N)",
                "choice",
                YN,
                read=_price_item,
                listed=False,
                export=False,
            ),
        ),
    )
)
