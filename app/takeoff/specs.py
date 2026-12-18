"""Specification register (design 8.3c; block B80a).

The estimator uploads the project specifications as a bid document (T2). AI task TKO-05
(app.ai.spectask) proposes one row per section; an accepted row becomes a spec_section row
here (add_section). A takeoff line's Material/Spec Ref can then be picked from the register
(options, set_line_ref). Accepted sections fill the specification slot of the takeoff
templates (app.ai.tkotasks); with none the slot stays Unknown.

TODO(design): 8.3c names the spec_section columns but not their types: pages is a list of
page numbers, products a list of {text, page} and requirements a list of {kind, text, page}
(kind Testing, Inspection or Submittal). One section number is kept once per document.
TODO(design): 8.3c "picked from the register": set_line_ref takes a section number that is in
the register; a line's reference is still free text in the T4 workbook (8.2), so a typed
reference outside the register is not refused there. B91b: the manual line form offers the
register's sections as a pick list (options()); a typed value is still accepted there.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING

from django.db import IntegrityError, transaction

from app.estimating.models import Document
from app.takeoff.detail import change_line
from app.takeoff.models import DetailLine, SpecSection

if TYPE_CHECKING:
    from app.core.models import User
    from app.estimating.models import Bid

REQUIREMENT_KINDS = ("Testing", "Inspection", "Submittal")


class SpecRefused(ValueError):
    """A specification register change the 8.3c rules do not allow."""


def _page(value: object, what: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise SpecRefused(f"{what}: give its page number")
    return value


def add_section(
    bid: Bid,
    *,
    section_number: str,
    title: str,
    doc_id: str,
    pages: Iterable[int],
    products: Iterable[Mapping[str, object]] = (),
    requirements: Iterable[Mapping[str, object]] = (),
    source: str,
    by: User,
) -> SpecSection:
    """Add one accepted section to the bid's specification register."""
    number, name = section_number.strip(), title.strip()
    if not number or not name:
        raise SpecRefused("A section needs its number and title")
    if not Document.objects.filter(bid=bid, doc_id=doc_id).exists():
        raise SpecRefused(f"{doc_id} is not a document in this bid's register (T2)")
    cited = sorted({_page(p, f"Section {number}") for p in pages})
    if not cited:
        raise SpecRefused(f"Section {number}: cite the page it is on")
    items = [{"text": str(p.get("text", "")).strip(), "page": _page(p.get("page"), "A product")}
             for p in products]  # fmt: skip
    needs = []
    for r in requirements:
        if r.get("kind") not in REQUIREMENT_KINDS:
            raise SpecRefused(f"A requirement is {', '.join(REQUIREMENT_KINDS)}")
        page = _page(r.get("page"), f"The {r['kind']} requirement")
        needs.append({"kind": r["kind"], "text": str(r.get("text", "")).strip(), "page": page})
    try:
        with transaction.atomic():
            return SpecSection.objects.create(
                bid=bid, section_number=number, title=name, doc_id=doc_id, pages=cited,
                products=items, requirements=needs, accepted_by=by, source=source,
                created_by=by,
            )  # fmt: skip
    except IntegrityError:
        raise SpecRefused(f"Section {number} of {doc_id} is already in the register") from None


def sections(bid: Bid) -> list[SpecSection]:
    """The bid's specification register, by section number."""
    return list(SpecSection.objects.filter(bid=bid).order_by("section_number", "doc_id"))


def options(bid: Bid) -> list[tuple[str, str]]:
    """What a takeoff line's Material/Spec Ref can be picked from: (number, "number title")."""
    return [(s.section_number, str(s)) for s in sections(bid)]


def section(bid: Bid, section_number: str) -> SpecSection:
    found = SpecSection.objects.filter(bid=bid, section_number=section_number.strip()).first()
    if found is None:
        raise SpecRefused(f"Section {section_number} is not in this bid's register")
    return found


def set_line_ref(line: DetailLine, section_number: str, *, by: User) -> DetailLine:
    """Pick the line's Material/Spec Ref from the register (the section number)."""
    found = section(line.bid, section_number)
    return change_line(line, by=by, values={"material_spec": found.section_number})


def blank_ref_lines(bid: Bid) -> list[DetailLine]:
    """Current takeoff lines whose Material/Spec Ref is blank (TKO-05 may propose one)."""
    rows = DetailLine.objects.filter(bid=bid, material_spec="", superseded__isnull=True)
    return list(rows.order_by("item_id"))
