"""Filled forms stored as bid files, with their blank-field lists (7.10, 4C; block B31c).

7.10 form fill review: "Before a filled form is downloaded or placed in the package, the
program lists every fillable field it left blank, other than the signature, certification
and bond-execution fields that are always left blank, with the bid field that would fill
it." Each fill (B31b) is stored as the next revision of "<form no> <bid no> filled.pdf"
(SF 30: "<form no> <amendment no> <bid no> filled.pdf", one file per amendment) through the
B63b1 output store, so it is listed on the Documents page and its download is the checked,
logged B13b download; the blank list is kept in a FormFill row shown on the Forms page.

TODO(design): 4C malware scanning is for uploads; a filled form is a generated file and is
not scanned (as B63b1 outputs), so the B13a attestation and clamd scan are not applied.
TODO(design): 7.10 "each blank field is a warning on the Package page until it is filled or
marked Not applicable with a reason" (AT-F3) is a later block; here the list is shown only.
"""

import re
from collections.abc import Callable
from dataclasses import asdict

from django.db import transaction

from app.core.models import User
from app.estimating.models import Bid
from app.estimating.outputs import _store
from app.forms.contracts import FilledForm, FormRefused
from app.forms.fill import SF18, SF24, SF30, SF1442, SF1449
from app.forms.mapper import PREFIX, fill_mapped
from app.forms.models import AmendmentAck, FormFill
from app.forms.offer import fill_sf24, fill_sf30, fill_sf1442
from app.forms.quotefill import fill_sf18, fill_sf1449

FILLERS: dict[str, Callable[[Bid, User], FilledForm]] = {
    SF1442.form_id: lambda bid, by: fill_sf1442(bid, by=by),
    SF24.form_id: lambda bid, by: fill_sf24(bid, by=by),
    SF18.form_id: lambda bid, by: fill_sf18(bid, by=by),  # B32a
    SF1449.form_id: lambda bid, by: fill_sf1449(bid, by=by),  # B32a
}


def file_name(form: FilledForm, bid: Bid, ack: AmendmentAck | None = None) -> str:
    """The stored name; a refill of the same form (and amendment) is its next revision."""
    parts = [form.form_no, ack.amendment_no if ack is not None else "", bid.bid_no, "filled.pdf"]
    return re.sub(r"[/\\\x00-\x1f]", "-", " ".join(p for p in parts if p))


def store_fill(bid: Bid, form_id: str, *, by: User, ack: AmendmentAck | None = None) -> FormFill:
    """Fill one form (B31b), store it as a bid file and record its blank list."""
    if form_id == SF30.form_id:
        if ack is None or ack.bid_id != bid.bid_id:
            raise FormRefused("choose an amendment of this bid")
        form = fill_sf30(ack, by=by)
    elif form_id in FILLERS:
        ack, form = None, FILLERS[form_id](bid, by)
    elif form_id.startswith(PREFIX):  # B32b: a published customer form (form mapper)
        ack, form = None, fill_mapped(bid, form_id, by=by)
    else:
        raise FormRefused("unknown form")
    with transaction.atomic():
        stored = _store(bid, file_name(form, bid, ack), form.pdf, by)
        return FormFill.objects.create(
            bid=bid,
            form_id=form.form_id,
            ack=ack,
            file=stored,
            blanks=[asdict(b) for b in form.blanks],
            created_by=by,
        )


def latest_fills(bid: Bid) -> list[FormFill]:
    """The newest stored fill of each form (and of each amendment's SF 30)."""
    seen: set[tuple[str, object]] = set()
    rows: list[FormFill] = []
    fills = FormFill.objects.filter(bid=bid).select_related("file", "ack", "created_by")
    for row in fills.order_by("-created_at", "-fill_id"):
        key = (row.form_id, row.ack_id)
        if key not in seen:
            seen.add(key)
            rows.append(row)
    return sorted(rows, key=lambda r: (r.form_id, str(r.ack_id or "")))
