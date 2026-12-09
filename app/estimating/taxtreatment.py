"""The tax_treatment pricing input (block B51b; design 7.4h, 4D.4 B, 9.3).

7.4h "Pricing inputs (4D.4 B) include tax_treatment: Taxable, Exempt with certificate,
Owner direct purchase, or Unknown. An exemption is never assumed (9.3)."

Build choices (B51b plan, standing approval 2026-12-09), each TODO(design):
- One row per bid version (4D.4 B pricing inputs are "per bid version"), recorded by the
  bid team on the latest version; a new version starts with none recorded.
- Exempt with certificate needs the certificate file of the bid (a database CHECK too).
- Not recorded, or recorded Unknown, is listed in the Missing Inputs panel (asked at step
  6). 7.4h does not say it holds gate G-4, so it does not; nothing reads a missing
  treatment as Exempt.
"""

from __future__ import annotations

from collections.abc import Iterable

from django.db import transaction

from app.core.audit import audit_context
from app.core.models import BidFile, User
from app.estimating import missing
from app.estimating.capture import latest_version
from app.estimating.grids import GridInputError, team_people
from app.estimating.models import TAX_TREATMENTS, Bid, TaxTreatment

EXEMPT = "Exempt with certificate"
UNKNOWN = "Unknown"
SOURCE = "tax_treatment"


def record(
    bid: Bid,
    treatment: str,
    *,
    by: User,
    certificate_id: int | str | None = None,
    source_ref: str = "",
) -> TaxTreatment:
    """Record the latest version's tax treatment (bid team only)."""
    version = latest_version(bid)
    if by not in team_people(bid):
        raise GridInputError({"": "only the bid team records pricing inputs"})
    errors: dict[str, str] = {}
    if version is None:
        errors[""] = "the bid has no version"
    if treatment not in TAX_TREATMENTS:
        errors["treatment"] = f"one of {', '.join(TAX_TREATMENTS)} (7.4h)"
    certificate = None
    if certificate_id not in (None, ""):
        certificate = BidFile.objects.filter(pk=certificate_id, bid_ref=str(bid.bid_id)).first()
        if certificate is None:
            errors["certificate_id"] = "not a file of this bid"
    if treatment == EXEMPT and certificate is None:
        errors.setdefault(
            "certificate_id", "an exemption needs its certificate file; it is never assumed (9.3)"
        )
    if errors or version is None:
        raise GridInputError(errors)
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        row = TaxTreatment.objects.filter(version=version).first() or TaxTreatment(
            bid=bid, version=version, created_by=by
        )
        row.treatment, row.certificate = treatment, certificate
        row.source_ref, row.updated_by = source_ref.strip(), by
        row.save()
    return row


def current(bid: Bid) -> str:
    """The latest version's tax treatment; Unknown when none is recorded."""
    row = TaxTreatment.objects.filter(version=latest_version(bid)).first()
    return row.treatment if row is not None else UNKNOWN


def missing_entries(bid: Bid) -> Iterable[missing.MissingEntry]:
    if current(bid) != UNKNOWN:
        return []
    return [
        missing.MissingEntry(
            label="Tax treatment",
            field_key=SOURCE,
            marker=UNKNOWN,
            owner="Unknown",
            step=6,
            step_name="",
            blocks=False,
            blocks_now=False,
            due=None,
            materiality=UNKNOWN,
            why="Taxable, Exempt with certificate or Owner direct purchase; an exemption is "
            "never assumed (9.3)",
            cite="7.4h; 4D.4 B",
            default="No default",
        )
    ]


def load() -> None:
    """Called by apps.py: the Missing Inputs entry."""
    missing.register_entries(SOURCE, missing_entries)
