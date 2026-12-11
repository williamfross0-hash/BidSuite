"""9.2b change rules that follow a change made elsewhere in BidSuite (B45a).

9.2b: "When a referenced row is withdrawn, superseded or reopened, the referring rows are
never deleted or silently changed. They are flagged, and the decision stays with a person."
The RFI log (T8), the document register (T2) and the Vendors rows are changed by pages and
services outside this module, so connect() hooks their saves (pre_save remembers the old
values, post_save applies the rule in the same transaction). The person is the row's
updated_by (or created_by); the change_log rows carry source "Change rules" and the event.

- RFI Answered or Closed: linked Exceptions (source_rfi_id) keep the original RFI ID, get
  review_flag "source RFI answered – review" and stay as they are; HOLD is not cleared
  (AT-P7). Withdrawn: review_flag "source RFI withdrawn – confirm whether issue remains".
- RFI reopened (Answered/Closed → Open): linked Closed Exceptions reopen, and HOLD is
  re-evaluated for every linked Item (AT-P8). The change_log row of the status change is
  the record of the reopen.
- Document superseded (superseded_by set) or changed by an addendum: every citation to it
  is marked stale, and one Exception "source superseded – recheck" is linked to the document
  and each affected Item, Submittal or Flowdown (cited, or a flowdown citing it as its
  source). Nothing is re-pointed (AT-P9). "Conditional" is shown by selection.item_flags.
- Vendor set to Do not use, or a SAM.gov exclusion recorded: its quotes are kept (flagged by
  selection.quote_flags); each item whose mandatory seller or selected quote is that vendor
  goes to HOLD with one Exception linked to the Item, its quotes and the Vendor (AT-P12).

TODO(design): 9.2b defines "HOLD is re-evaluated" nowhere. Built: an Item is set to HOLD
when an Exception linked to it is not Closed and has HOLD Yes; HOLD is never cleared by a
rule (a person clears it), as "HOLD is not cleared automatically" says for answered RFIs.
TODO(design): 9.2b gives no review_flag text for a reopened RFI. Built: "source RFI reopened
– review", set on every Exception of that RFI.
TODO(design): 9.2b has no "Conditional" item status (purchase_status follows the 5.3 PO
machine). Built: a derived flag while the "source superseded – recheck" Exception is open.
TODO(design): a superseded document with no citation and no flowdown opens no Exception
(nothing to recheck). Other 9.2b rules (item superseded, T1 applicability changed) are not
built here (not in B45's Done when).
"""

from typing import Any

from django.db import transaction
from django.db.models.signals import post_save, pre_save

from app.core.audit import audit_context
from app.core.models import User
from app.estimating.models import Bid, Document, Rfi
from app.purchasing.contracts import CitationRecord, ExceptionStatus, HoldReason, LinkedRecord
from app.purchasing.exceptions import link
from app.purchasing.models import (
    ExceptionLink,
    Flowdown,
    PurchasingException,
    PurchasingItem,
    PurchasingWorkbook,
    Quote,
    SourceCitation,
    Vendor,
)
from app.purchasing.vendors import SAM_EXCLUDED, log_exception

SOURCE = "Change rules"  # change_log source (6.1)
OPEN_RFI = ("", "Open")
ANSWERED_RFI = ("Answered", "Closed")
WITHDRAWN_RFI = "Withdrawn"
FLAG_ANSWERED = "source RFI answered – review"
FLAG_WITHDRAWN = "source RFI withdrawn – confirm whether issue remains"
FLAG_REOPENED = "source RFI reopened – review"
SUPERSEDED = "source superseded – recheck"
DO_NOT_USE = "Do not use"
_OLD = "_purchasing_old"
_RECHECKED = (CitationRecord.ITEM, CitationRecord.SUBMITTAL, CitationRecord.FLOWDOWN)


def _remember(*fields: str) -> Any:
    def receiver(sender: type[Any], instance: Any, **kwargs: Any) -> None:
        if instance._state.adding:
            setattr(instance, _OLD, None)
            return
        row = sender._default_manager.filter(pk=instance.pk).values(*fields).first()
        setattr(instance, _OLD, row)

    return receiver


def _person(instance: Any) -> User:
    user: User = instance.updated_by or instance.created_by
    return user


def _started(bid_id: Any) -> bool:
    return PurchasingWorkbook.objects.filter(bid_id=bid_id).exists()


def reevaluate_hold(bid: Bid, item_ids: set[str], user: User) -> list[str]:
    """Set HOLD on each item that an Exception not Closed with HOLD Yes is linked to."""
    held: list[str] = []
    for item_id in sorted(item_ids):
        issues = ExceptionLink.objects.filter(
            bid=bid, record_type=LinkedRecord.ITEM.value, record_id=item_id
        ).values_list("issue_id", flat=True)
        holding = PurchasingException.objects.filter(
            bid=bid, issue_id__in=list(issues), hold=True
        ).exclude(status=ExceptionStatus.CLOSED.value)
        item = PurchasingItem.objects.select_for_update().get(bid=bid, item_id=item_id)
        if holding.exists() and not item.hold:
            item.hold = True
            item.updated_by = user
            item.save()
            held.append(item_id)
    return held


def on_rfi(sender: type[Rfi], instance: Rfi, **kwargs: Any) -> None:
    old = getattr(instance, _OLD, None)
    before, after = (old or {}).get("status"), instance.status
    if old is None or before == after:
        return
    excs = list(PurchasingException.objects.filter(bid=instance.bid, source_rfi_id=instance.rfi_id))
    if not excs:
        return
    reopened = after in OPEN_RFI and before in ANSWERED_RFI
    flag = (FLAG_ANSWERED if after in ANSWERED_RFI else FLAG_WITHDRAWN if after == WITHDRAWN_RFI
            else FLAG_REOPENED if reopened else "")  # fmt: skip
    if not flag:
        return
    user = _person(instance)
    reason = f"RFI {instance.rfi_id} {before or 'Open'} → {after or 'Open'}"
    with transaction.atomic(), audit_context(source=SOURCE, reason=reason):
        for exc in excs:
            exc.review_flag = flag
            if reopened and exc.status == ExceptionStatus.CLOSED.value:
                exc.status = ExceptionStatus.OPEN.value
            exc.updated_by = user
            exc.save()
        if reopened:
            items = ExceptionLink.objects.filter(
                bid=instance.bid, issue_id__in=[e.issue_id for e in excs],
                record_type=LinkedRecord.ITEM.value,
            ).values_list("record_id", flat=True)  # fmt: skip
            reevaluate_hold(instance.bid, set(items), user)


def on_document(sender: type[Document], instance: Document, **kwargs: Any) -> None:
    old = getattr(instance, _OLD, None)
    if old is None or not _started(instance.bid_id):
        return
    superseded = instance.superseded_by and instance.superseded_by != old["superseded_by"]
    addendum = (
        instance.changed_by_addendum and instance.changed_by_addendum != old["changed_by_addendum"]
    )
    if not (superseded or addendum):
        return
    cites = list(SourceCitation.objects.filter(bid=instance.bid, doc_id=instance.doc_id))
    affected = {(CitationRecord(c.record_type), c.record_id) for c in cites
                if c.record_type in _RECHECKED}  # fmt: skip
    flowdowns = Flowdown.objects.filter(bid=instance.bid, source_doc_id=instance.doc_id)
    affected |= {(CitationRecord.FLOWDOWN, f.flowdown_id) for f in flowdowns}
    if not affected:
        return
    user = _person(instance)
    event = (f"superseded by {instance.superseded_by}" if superseded
             else f"changed by addendum {instance.changed_by_addendum}")  # fmt: skip
    with transaction.atomic(), audit_context(source=SOURCE, reason=f"{instance.doc_id} {event}"):
        for cite in cites:
            if not cite.stale:
                cite.stale = True
                cite.updated_by = user
                cite.save()
        exc = log_exception(
            instance.bid, user, SUPERSEDED,
            evidence=f"Document {instance.doc_id} {event}",
            action_needed="Recheck each linked record against the current document; "
            "nothing was moved to the new document",
        )  # fmt: skip
        link(exc, LinkedRecord.DOCUMENT, instance.doc_id, user)
        for record_type, record_id in sorted(affected):
            link(exc, LinkedRecord(record_type.value), record_id, user)


def on_vendor(sender: type[Vendor], instance: Vendor, **kwargs: Any) -> None:
    old = getattr(instance, _OLD, None)
    if old is None:
        return
    reason = (HoldReason.DO_NOT_USE if instance.use_flag == DO_NOT_USE != old["use_flag"]
              else HoldReason.SAM_EXCLUDED
              if instance.sam_exclusion_status == SAM_EXCLUDED != old["sam_exclusion_status"]
              else None)  # fmt: skip
    if reason is None:
        return
    quotes = Quote.objects.filter(bid=instance.bid, vendor_id=instance.vendor_id)
    by_item: dict[str, set[str]] = {}
    for quote in quotes:
        item = PurchasingItem.objects.get(bid=instance.bid, item_id=quote.item_id)
        if (
            quote.is_current and quote.mandatory_seller
        ) or item.selected_quote_id == quote.quote_id:
            by_item.setdefault(quote.item_id, set()).add(quote.quote_id)
    if not by_item:
        return
    user = _person(instance)
    with (
        transaction.atomic(),
        audit_context(source=SOURCE, reason=f"{instance.vendor_id}: {reason.value}"),
    ):
        for item_id, quote_ids in sorted(by_item.items()):
            exc = log_exception(
                instance.bid, user, f"Mandatory or selected vendor {reason.value}",
                evidence=f"Vendor {instance.vendor_id} {instance.legal_name}",
                consequence="Item on HOLD; the quote is kept", hold=True,
                action_needed="Choose another supplier or record an approved exception (§8)",
            )  # fmt: skip
            for record_type, record_id in (
                (LinkedRecord.ITEM, item_id), (LinkedRecord.VENDOR, instance.vendor_id),
                *((LinkedRecord.QUOTE, q) for q in sorted(quote_ids)),
            ):  # fmt: skip
                link(exc, record_type, record_id, user)
        reevaluate_hold(instance.bid, set(by_item), user)


def connect() -> None:
    """Hook the T8, T2 and Vendors saves (app/purchasing/apps.py ready())."""
    for model, fields, rule, uid in (
        (Rfi, ("status",), on_rfi, "rfi"),
        (Document, ("superseded_by", "changed_by_addendum"), on_document, "document"),
        (Vendor, ("use_flag", "sam_exclusion_status"), on_vendor, "vendor"),
    ):
        pre_save.connect(_remember(*fields), sender=model, weak=False,
                         dispatch_uid=f"purchasing_old_{uid}")  # fmt: skip
        post_save.connect(rule, sender=model, dispatch_uid=f"purchasing_rule_{uid}")
