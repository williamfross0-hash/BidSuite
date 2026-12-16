"""Form fill review: blank-field warnings and their Not applicable marking (7.10; block B81b).

7.10: "Before a filled form is downloaded or placed in the package, the program lists every
fillable field it left blank, other than the signature, certification and bond-execution
fields that are always left blank, with the bid field that would fill it. Each blank field
is a warning on the Package page until it is filled or marked Not applicable with a
reason." (AT-F3). The list is the newest fill's FormFill.blanks (B31c), which never holds a
signature, certification or bond-execution field (B31b fill_form lists Fill and Not mapped
fields only). A field filled by a later fill drops out because only the newest fill of each
form (and of each amendment's SF 30) is read. The review runs in code; no AI.
A warning adds no release check (7.10 names none).
"""

from dataclasses import dataclass

from django.db import IntegrityError, transaction

from app.core.models import User
from app.estimating.models import Bid, BidTeamMember
from app.forms.contracts import FormRefused
from app.forms.fills import latest_fills
from app.forms.models import AmendmentAck, BlankNotApplicable, FormFill

WARNING = "Warning"
NOT_APPLICABLE = "Not applicable"


@dataclass(frozen=True)
class BlankReview:
    """One blank field of a form's newest fill and where it stands (7.10)."""

    fill: FormFill
    pdf_field: str
    label: str
    bid_field: str
    reason: str  # why the filler left it blank
    status: str  # WARNING or NOT_APPLICABLE
    na_reason: str  # the person's reason when Not applicable, else ""


def _key(form_id: str, ack_id: object, pdf_field: str) -> tuple[str, str, str]:
    return form_id, str(ack_id or ""), pdf_field


def review(bid: Bid) -> list[BlankReview]:
    """Every blank fillable field of the bid's newest fills, with its status."""
    marks = {
        _key(m.form_id, m.ack_id, m.pdf_field): m.reason
        for m in BlankNotApplicable.objects.filter(bid=bid)
    }
    rows: list[BlankReview] = []
    for fill in latest_fills(bid):
        for blank in fill.blanks:
            na = marks.get(_key(fill.form_id, fill.ack_id, str(blank.get("pdf_field", ""))))
            rows.append(
                BlankReview(
                    fill=fill,
                    pdf_field=str(blank.get("pdf_field", "")),
                    label=str(blank.get("label", "")),
                    bid_field=str(blank.get("bid_field", "")),
                    reason=str(blank.get("reason", "")),
                    status=WARNING if na is None else NOT_APPLICABLE,
                    na_reason=na or "",
                )
            )
    return rows


def warnings(bid: Bid) -> list[BlankReview]:
    """The blank fields still open: neither filled by the newest fill nor marked."""
    return [r for r in review(bid) if r.status == WARNING]


def mark_not_applicable(
    bid: Bid, fill_id: int, pdf_field: str, reason: str, *, by: User
) -> BlankNotApplicable:
    """The bid team marks one listed blank field of a newest fill Not applicable."""
    if not BidTeamMember.objects.filter(bid=bid, user=by).exists():
        raise FormRefused("only the bid team marks a blank field Not applicable")
    reason = reason.strip()
    if not reason:
        raise FormRefused("give the reason the field is Not applicable")
    fill = next((f for f in latest_fills(bid) if f.fill_id == fill_id), None)
    if fill is None:
        raise FormRefused("choose a blank field of the newest fill of a form on this bid")
    if not any(b.get("pdf_field") == pdf_field for b in fill.blanks):
        raise FormRefused("that field was not left blank on this fill")
    ack: AmendmentAck | None = fill.ack
    try:
        with transaction.atomic():
            return BlankNotApplicable.objects.create(
                bid=bid,
                form_id=fill.form_id,
                ack=ack,
                pdf_field=pdf_field,
                reason=reason,
                marked_by=by,
            )
    except IntegrityError:
        raise FormRefused("that field is already marked Not applicable") from None
