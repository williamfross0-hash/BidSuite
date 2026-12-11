"""B43: Vendors, Search_Mode and quote slots (design 9.2, 9.2a, 9.2b).

Done when: AT-P1 (test_at_p1_vendors_list_only_never_outside_list), AT-P3
(test_at_p3_search_mode_guard), AT-P4 (test_at_p4_single_seller_restriction) and AT-P5
(test_at_p5_mandatory_seller_hold) pass; plus the slot rules
(test_b43_slots_one_current_lock_and_revision). SAMPLE data only.
"""

from datetime import date

import pytest
from django.db import IntegrityError, transaction
from test_b18a_steps import Team, _bid
from test_b20a_estimate import team  # noqa: F401
from test_b42a_purchasing import _awarded, _takeoff

from app.estimating.models import Bid
from app.purchasing.contracts import (
    DEFAULT_SEARCH_MODE,
    SLOT_NOT_APPLICABLE,
    EvidenceType,
    FallbackReason,
    HoldReason,
    ListedStatus,
    SearchMode,
)
from app.purchasing.initialbuild import start_purchasing
from app.purchasing.models import (
    ExceptionLink,
    PurchasingException,
    PurchasingItem,
    PurchasingWorkbook,
    Quote,
)
from app.purchasing.newitems import add_item
from app.purchasing.quotes import (
    QuoteRefused,
    place_quote,
    reserve_mandatory,
    revise_quote,
    set_lock,
)
from app.purchasing.vendors import (
    INVALID_MODE,
    NOT_IN_US,
    add_vendor,
    record_sam_check,
    search_gate,
    set_search_mode,
)

pytestmark = pytest.mark.django_db
OUTSIDE = "SAMPLE Outside Supply LLC"


def _started(people: Team, no: str) -> tuple[Bid, str, str]:
    """An awarded SAMPLE bid with Purchasing started; returns (bid, item_id, by)."""
    bid = _awarded(_bid(people, no))
    line = _takeoff(bid, people)
    by = str(people.estimator.pk)
    start_purchasing(bid.bid_id, by=by)
    return bid, line.item_id, by


def _item(bid: Bid, by: str, text: str) -> str:
    return add_item(bid.bid_id, prefix="MP", description=text, source="SAMPLE spec", by=by).item_id


def test_at_p1_vendors_list_only_never_outside_list(team: Team) -> None:  # noqa: F811
    bid, item, by = _started(team, "SAMPLE-B43-P1")
    assert PurchasingWorkbook.objects.get(bid=bid).search_mode == DEFAULT_SEARCH_MODE.value
    use = add_vendor(bid.bid_id, "SAMPLE Listed Valve Co", use_flag="Use", by=by)
    blank = add_vendor(bid.bid_id, "SAMPLE Unapproved Co", by=by)  # Use blank
    add_vendor(bid.bid_id, "SAMPLE Barred Inc", trading_names="SAMPLE Barred Online\n",
               use_flag="Do not use", by=by)  # fmt: skip
    set_search_mode(bid.bid_id, SearchMode.LIST_ONLY, by=by)

    q = place_quote(bid.bid_id, item, 1, supplier_name="", vendor_id=use.vendor_id, by=by,
                    evidence_type=EvidenceType.FORMAL)  # fmt: skip
    assert (q.listed_status, q.supplier_name) == (ListedStatus.LISTED.value, use.legal_name)
    for reason in (None, *FallbackReason):  # never an outside-list quote, with any reason
        with pytest.raises(QuoteRefused, match="Vendors list only"):
            place_quote(bid.bid_id, item, 2, supplier_name=OUTSIDE, fallback_reason=reason,
                        by=by)  # fmt: skip
    with pytest.raises(QuoteRefused, match="blank is not permission"):
        place_quote(bid.bid_id, item, 2, supplier_name="", vendor_id=blank.vendor_id, by=by)
    with pytest.raises(QuoteRefused, match="Vendor ID"):  # a listed name is no back door
        place_quote(bid.bid_id, item, 2, supplier_name="sample unapproved co", by=by)
    outside = Quote.objects.filter(bid=bid, listed_status=ListedStatus.OUTSIDE_LIST.value)
    assert not outside.exists()

    # Prioritize: an outside-list quote needs a fallback reason. Do not use (and its alias)
    # is refused in every mode.
    set_search_mode(bid.bid_id, SearchMode.PRIORITIZE, by=by)
    with pytest.raises(QuoteRefused, match="fallback reason"):
        place_quote(bid.bid_id, item, 2, supplier_name=OUTSIDE, by=by)
    q2 = place_quote(bid.bid_id, item, 2, supplier_name=OUTSIDE, by=by,
                     fallback_reason=FallbackReason.TOO_FEW)  # fmt: skip
    assert (q2.listed_status, q2.vendor_id) == (ListedStatus.OUTSIDE_LIST.value, None)
    set_search_mode(bid.bid_id, SearchMode.ANY_US, by=by)
    with pytest.raises(QuoteRefused, match="Do not use"):
        place_quote(bid.bid_id, item, 3, supplier_name=" sample barred online", by=by)
    assert place_quote(bid.bid_id, item, 3, supplier_name="SAMPLE Third Supply", by=by)


def test_b43_slots_one_current_lock_and_revision(team: Team) -> None:  # noqa: F811
    bid, item, by = _started(team, "SAMPLE-B43-SL")
    set_search_mode(bid.bid_id, SearchMode.ANY_US, by=by)
    first = place_quote(bid.bid_id, item, 1, supplier_name="SAMPLE Alpha Supply", by=by)
    assert first.quote_id == "QTE-0001" and first.is_current
    with pytest.raises(QuoteRefused, match="already holds slot 1"):  # distinct sellers
        place_quote(bid.bid_id, item, 2, supplier_name="sample alpha supply", by=by)
    second = place_quote(bid.bid_id, item, 1, supplier_name="SAMPLE Beta Supply", by=by)
    first.refresh_from_db()
    assert (first.is_current, second.quote_id) == (False, "QTE-0002")  # archived, kept

    revised = revise_quote(bid.bid_id, second.quote_id, by=by, notes="SAMPLE revision")
    second.refresh_from_db()
    assert (revised.quote_id, revised.supersedes_quote_id, revised.slot) == (
        "QTE-0003", "QTE-0002", 1)  # fmt: skip
    assert (second.is_current, revised.supplier_name) == (False, "SAMPLE Beta Supply")

    set_lock(bid.bid_id, revised.quote_id, True, by=by)
    with pytest.raises(QuoteRefused, match="locked"):
        place_quote(bid.bid_id, item, 1, supplier_name="SAMPLE Gamma Supply", by=by)
    with pytest.raises(QuoteRefused, match="locked"):
        revise_quote(bid.bid_id, revised.quote_id, by=by)
    with pytest.raises(QuoteRefused, match="Slot is 1, 2 or 3"):
        place_quote(bid.bid_id, item, 4, supplier_name="SAMPLE Gamma Supply", by=by)

    # The database itself keeps one Current record per Item ID and slot (9.2b).
    with pytest.raises(IntegrityError), transaction.atomic():
        Quote.objects.create(bid=bid, quote_id="QTE-9999", item_id=item, slot=1, is_current=True,
                             supplier_name="SAMPLE", created_by=team.manager)  # fmt: skip
    with pytest.raises(IntegrityError), transaction.atomic():  # Listed needs a Vendor ID
        Quote.objects.create(bid=bid, quote_id="QTE-9998", item_id=item, slot=2,
                             is_current=True, supplier_name="SAMPLE", created_by=team.manager,
                             listed_status=ListedStatus.LISTED.value)  # fmt: skip
    # The item's quote references point only at quotes of the same bid (9.2b).
    row = PurchasingItem.objects.get(bid=bid, item_id=item)
    row.selected_quote_id = "QTE-0404"
    with pytest.raises(IntegrityError), transaction.atomic():
        row.save()


def test_at_p3_search_mode_guard(team: Team) -> None:  # noqa: F811
    bid, item, by = _started(team, "SAMPLE-B43-P3")
    kept = place_quote(bid.bid_id, item, 1, supplier_name=OUTSIDE, by=by,
                       fallback_reason=FallbackReason.NOT_CARRIED)  # fmt: skip
    assert search_gate(bid.bid_id, by=by) == SearchMode.PRIORITIZE
    for bad in ("", "Any vendor", "any us vendor"):  # blank or not one of the three values
        assert search_gate(bid.bid_id, by=by, value=bad) is None
    logged = PurchasingException.objects.filter(bid=bid, description=INVALID_MODE)
    assert logged.count() == 1  # logged once while it stays open
    assert PurchasingWorkbook.objects.get(bid=bid).search_mode == SearchMode.PRIORITIZE.value

    # A blank B2 kept from a re-upload: no supplier search or quote; never broadened.
    PurchasingWorkbook.objects.filter(bid=bid).update(search_mode="")
    with pytest.raises(QuoteRefused, match=INVALID_MODE):
        place_quote(bid.bid_id, item, 2, supplier_name="SAMPLE Any Supply", by=by)
    assert logged.count() == 1
    assert PurchasingWorkbook.objects.get(bid=bid).search_mode == ""
    kept.refresh_from_db()
    assert kept.is_current  # existing research preserved
    assert Quote.objects.filter(bid=bid).count() == 1
    exc = logged.get()
    assert (exc.source_kind, exc.status, exc.hold) == ("New", "Open", False)


def test_at_p4_single_seller_restriction(team: Team) -> None:  # noqa: F811
    bid, item, by = _started(team, "SAMPLE-B43-P4")
    seller = add_vendor(bid.bid_id, "SAMPLE Sole Source Co", use_flag="Use", by=by)
    place_quote(bid.bid_id, item, 2, supplier_name="SAMPLE Earlier Supply", by=by,
                fallback_reason=FallbackReason.TOO_FEW)  # fmt: skip
    q1 = reserve_mandatory(bid.bid_id, item, supplier_name="SAMPLE Sole Source Co", by=by,
                           requirement_source="SAMPLE contract clause H-1",
                           single_seller=True)  # fmt: skip
    slots = {q.slot: q for q in Quote.objects.filter(bid=bid, item_id=item, is_current=True)}
    assert (q1.slot, q1.mandatory_seller, q1.vendor_id) == (1, True, seller.vendor_id)
    assert slots[2].slot_not_applicable_reason == SLOT_NOT_APPLICABLE
    assert slots[3].slot_not_applicable_reason == SLOT_NOT_APPLICABLE
    assert SLOT_NOT_APPLICABLE == "Not applicable – contract source restriction"
    assert slots[2].supplier_name == "" and q1.hold_reason is None
    with pytest.raises(QuoteRefused, match="contract source restriction"):
        place_quote(bid.bid_id, item, 3, supplier_name="SAMPLE Other Supply", by=by,
                    fallback_reason=FallbackReason.TOO_FEW)  # fmt: skip
    with pytest.raises(QuoteRefused, match="reserved"):
        place_quote(bid.bid_id, item, 1, supplier_name="SAMPLE Other Supply", by=by,
                    fallback_reason=FallbackReason.TOO_FEW)  # fmt: skip
    with pytest.raises(QuoteRefused, match="contract or an approval"):
        reserve_mandatory(bid.bid_id, item, supplier_name="SAMPLE X", requirement_source=" ",
                          by=by)  # fmt: skip
    assert not PurchasingItem.objects.get(bid=bid, item_id=item).hold


def test_at_p5_mandatory_seller_hold(team: Team) -> None:  # noqa: F811
    bid, sam_item, by = _started(team, "SAMPLE-B43-P5")
    us_item = _item(bid, by, "SAMPLE pump seal kit")
    list_item = _item(bid, by, "SAMPLE strainer")
    calm_item = _item(bid, by, "SAMPLE gauge")
    excluded = add_vendor(bid.bid_id, "SAMPLE Excluded Mfg", use_flag="Use", by=by)
    record_sam_check(bid.bid_id, excluded.vendor_id, registration="Active",
                     exclusion="Excluded", checked=date(2026, 12, 11), by=by)  # fmt: skip
    add_vendor(bid.bid_id, "SAMPLE Fine Gauges", use_flag="Use", by=by)
    need = "SAMPLE contract clause H-2"

    q_sam = reserve_mandatory(bid.bid_id, sam_item, supplier_name="", by=by,
                              vendor_id=excluded.vendor_id, requirement_source=need)  # fmt: skip
    q_us = reserve_mandatory(bid.bid_id, us_item, supplier_name="SAMPLE Overseas Works",
                             us_presence=NOT_IN_US, requirement_source=need, by=by)  # fmt: skip
    set_search_mode(bid.bid_id, SearchMode.LIST_ONLY, by=by)
    q_list = reserve_mandatory(bid.bid_id, list_item, supplier_name="SAMPLE Unlisted Valves",
                               requirement_source=need, by=by)  # fmt: skip
    q_calm = reserve_mandatory(bid.bid_id, calm_item, supplier_name="sample fine gauges",
                               requirement_source=need, by=by)  # fmt: skip

    cases = [(sam_item, q_sam, HoldReason.SAM_EXCLUDED),
             (us_item, q_us, HoldReason.OUTSIDE_US),
             (list_item, q_list, HoldReason.NOT_ON_STRICT_LIST)]  # fmt: skip
    for item, quote, reason in cases:
        quote.refresh_from_db()
        assert (quote.slot, quote.is_current, quote.mandatory_seller) == (1, True, True)
        assert quote.hold_reason == reason.value  # stays in Quote 1 as reference
        assert PurchasingItem.objects.get(bid=bid, item_id=item).hold
        exc = PurchasingException.objects.get(
            bid=bid, links__record_type="Quote", links__record_id=quote.quote_id
        )
        assert exc.hold and reason.value in exc.description
        assert ExceptionLink.objects.filter(bid=bid, issue_id=exc.issue_id, record_type="Item",
                                            record_id=item).exists()  # fmt: skip
    # Unaffected items continue: a listed Use seller is not held.
    assert q_calm.hold_reason is None and q_calm.listed_status == ListedStatus.LISTED.value
    assert not PurchasingItem.objects.get(bid=bid, item_id=calm_item).hold
    assert PurchasingException.objects.filter(bid=bid, hold=True).count() == 3
