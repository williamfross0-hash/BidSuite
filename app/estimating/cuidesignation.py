"""The CUI designation indicator (4C marking; block B103).

A bid that holds CUI prints, under its marking banner on the first page or sheet of an
export, the designation indicator: Controlled by, Controlled by office, CUI category,
Distribution/dissemination control and POC (the DoDI 5200.48 form). A bid-team member
enters the values from the contract's own marking instructions and names where they came
from; nothing is guessed. A blank value prints as "Unknown" (5.1: Unknown is never left
out silently). A change is a new row; the old row is marked superseded, never edited.

TODO(design): 4C gives the banner only; these fields, their labels and their place are the
build's (recommended from the CUI marking guide Bill sent on 2026-12-09).
"""

from __future__ import annotations

from django.db import transaction

from app.core.audit import audit_context
from app.core.models import User
from app.estimating.grids import team_people
from app.estimating.models import Bid, CuiDesignation
from app.rules.categories import InformationCategory

LABELS = (
    ("controlled_by", "Controlled by"),
    ("controlled_by_office", "Controlled by (office)"),
    ("categories", "CUI category"),
    ("dissemination", "Distribution/dissemination control"),
    ("poc", "POC"),
)


class DesignationRefused(Exception):
    """A designation that cannot be recorded, with the reason in words."""


def holds_cui(bid: Bid) -> bool:
    return bid.categories.filter(category=InformationCategory.CUI.value).exists()


def current(bid: Bid) -> CuiDesignation | None:
    return (
        CuiDesignation.objects.filter(bid=bid, superseded_by=None).order_by("-created_at").first()
    )


def record(user: User, bid: Bid, *, source: str, **values: str) -> CuiDesignation:
    """Record the bid's designation indicator; the current one, if any, is superseded."""
    if user.pk not in {u.pk for u in team_people(bid)}:
        raise DesignationRefused("Only the bid team records the CUI designation.")
    if not holds_cui(bid):
        raise DesignationRefused("The bid holds no CUI, so it needs no CUI designation.")
    if not source.strip():
        raise DesignationRefused(
            "Name where the values came from, for example the contract's DD 254 or its "
            "marking instructions."
        )
    unknown = set(values) - {name for name, _ in LABELS}
    if unknown:
        raise DesignationRefused(f"Unknown field: {', '.join(sorted(unknown))}.")
    with transaction.atomic(), audit_context(person=str(user.pk), source="user"):
        old = current(bid)
        row = CuiDesignation.objects.create(
            bid=bid,
            created_by=user,
            source=source.strip(),
            **{name: values.get(name, "").strip() for name, _ in LABELS},
        )
        if old is not None:
            old.superseded_by = row
            old.updated_by = user
            old.save(update_fields=["superseded_by", "updated_by", "updated_at"])
    return row


def lines(bid: Bid) -> list[tuple[str, str]]:
    """The designation indicator as (label, value) lines, or [] when the bid holds no CUI.
    With no recorded designation every value is Unknown."""
    if not holds_cui(bid):
        return []
    row = current(bid)
    return [(label, (getattr(row, name) if row else "") or "Unknown") for name, label in LABELS]


def text(bid: Bid) -> str:
    """The indicator as one block of text, one "Label: value" line each ("" without CUI)."""
    return "\n".join(f"{label}: {value}" for label, value in lines(bid))
