"""Applications for payment after award (block B158; bsbugs BS-088; design 7.12, 7.13, 5.1).

One application per billing period. Its lines are the awarded version's Base lines (sov.schedule)
and one line per contract change with an owner-approved amount (ChangeAmount). The person types
the work done this period, or the percent complete to date, and the materials stored now.
Everything else is worked out here:

  total done and stored = earlier work + this period + stored now
  retainage             = work x its percent, and stored materials x their percent
  earned less retainage = total - retainage
  due now               = earned less retainage - the same figure on the last issued application
  balance to finish     = contract sum to date - earned less retainage

Every line is rounded to the cent and totals add the rounded lines (5.1). An application is
issued only when every value is confirmed; an Unknown is never billed as zero. Issued ones are
never edited, and only one draft is open at a time. Nothing is certified or signed here.

TODO(design): 7.12 names the schedule of values "for pay applications" and gives no
application, columns or retainage rule (owner request 2026-12-28). Built: one retainage percent
for work and one for stored materials, for every line; any bid-team member prepares and issues;
an option is billed once it is an approved change.
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date

from django.db import transaction
from django.utils import timezone

from app.core.audit import audit_context
from app.core.models import User
from app.estimating import sov
from app.estimating.models import (
    Bid,
    BidTeamMember,
    ChangeAmount,
    ContractChange,
    PayApplication,
    PayApplicationLine,
)
from app.estimating.reconcile import tracked
from app.estimating.reports import ReportRefused
from app.estimating.typed import EntryRefused, amount, percent, put
from app.rules.contracts import Marker
from app.rules.status import BidStatus
from app.rules.tracked import Tracked, total

SOURCE = "Pay application"
NOT_BILLED = "no work billed on this line this period"
NONE_STORED = "no materials stored on this line"
FIRST = "first application: nothing billed before"


@dataclass(frozen=True)
class LineSums:
    line: PayApplicationLine
    scheduled: Tracked
    previous: Tracked
    this_period: Tracked
    stored: Tracked
    done: Tracked  # earlier + this period + stored
    percent: Tracked
    balance: Tracked
    retainage: Tracked


@dataclass(frozen=True)
class Sums:
    lines: tuple[LineSums, ...]
    original: Tracked
    changes: Tracked
    to_date: Tracked
    done: Tracked
    retainage_work: Tracked
    retainage_stored: Tracked
    retainage: Tracked
    earned: Tracked
    before: Tracked
    due: Tracked
    balance: Tracked


def _team(bid: Bid, by: User) -> None:
    if not BidTeamMember.objects.filter(bid=bid, user=by).exists():
        raise EntryRefused("only the bid team prepares pay applications")


def _add(values: list[Tracked], empty: str) -> Tracked:
    return total(values).as_tracked() if values else Tracked.known_zero(empty)


def approved(change: ContractChange) -> ChangeAmount | None:
    rows = ChangeAmount.objects.filter(change=change, stage=ChangeAmount.Stage.APPROVED.value)
    return rows.order_by("-created_at").first()


def applications(bid: Bid) -> list[PayApplication]:
    return list(PayApplication.objects.filter(bid=bid).order_by("number"))


def last_issued(bid: Bid, before: int | None = None) -> PayApplication | None:
    rows = PayApplication.objects.filter(bid=bid, issued_at__isnull=False)
    if before is not None:
        rows = rows.filter(number__lt=before)
    return rows.order_by("-number").first()


def _billable(value: Tracked) -> Tracked:
    """A line the bid form marks Not applicable has nothing to bill."""
    if value.marker is Marker.NOT_APPLICABLE:
        return Tracked.known_zero(value.reason or "not applicable on the bid form")
    return value


def _wanted(bid: Bid) -> list[tuple[str, bool, str, Tracked]]:
    """(key, is a change, description, scheduled value) of every line the contract has now."""
    try:
        found = sov.schedule(bid)
    except ReportRefused as exc:
        raise EntryRefused(str(exc)) from exc
    rows = [(x.bid_line, False, x.description, _billable(x.value)) for x in found.lines
            if x.line_type == "Base"]  # fmt: skip
    for change in ContractChange.objects.filter(bid=bid).order_by("change_no"):
        agreed = approved(change)
        if agreed is not None:
            value = tracked(agreed, "amount").to_cents()
            rows.append((change.change_no, True, change.description, value))
    return rows


def refresh(app: PayApplication, *, by: User) -> None:
    """Bring a draft's lines up to the contract: new approved changes, corrected amounts."""
    if app.issued_at is not None:
        raise EntryRefused("this application is issued: it is not changed")
    earlier = last_issued(app.bid, app.number)
    before = {} if earlier is None else {ln.key: ln for ln in earlier.lines.all()}
    held = {ln.key: ln for ln in app.lines.all()}
    for position, (key, is_change, text, value) in enumerate(_wanted(app.bid), start=1):
        line = held.get(key) or PayApplicationLine(application=app, key=key, created_by=by)
        if key not in held:
            old = before.get(key)
            done = (
                Tracked.known_zero(FIRST)
                if old is None
                else tracked(old, "previous") + tracked(old, "this_period")
            )
            blank = Tracked.unknown("not entered")
            put(line, {"previous": done, "this_period": blank, "stored": blank})
        line.position, line.is_change, line.description = position, is_change, text
        put(line, {"scheduled": value})
        line.updated_by = by
        line.save()


def start(bid: Bid, period_to: date, *, by: User) -> PayApplication:
    _team(bid, by)
    if bid.status != BidStatus.AWARDED.value:
        raise EntryRefused("pay applications open once the award is recorded")
    with transaction.atomic(), audit_context(person=str(by.pk), source=SOURCE):
        Bid.objects.select_for_update().get(pk=bid.pk)
        found = applications(bid)
        if found and found[-1].issued_at is None:
            raise EntryRefused(f"finish application {found[-1].number} first: it is a draft")
        last = found[-1] if found else None
        if last is not None and period_to <= last.period_to:
            raise EntryRefused(f"the period must end after {last.period_to:%d %b %Y}")
        app = PayApplication(bid=bid, number=len(found) + 1, period_to=period_to, created_by=by)
        blank = Tracked.unknown("not entered")
        kept = {n: blank if last is None else tracked(last, n)
                for n in ("retainage_work", "retainage_stored")}  # fmt: skip
        put(app, kept)
        app.save()
        refresh(app, by=by)
    return app


def _this_period(line: PayApplicationLine, text: str, label: str) -> Tracked:
    """The amount typed, or from "40 %" (complete to date) less the work billed before."""
    source = f"Entered on {SOURCE.lower()} {line.application.number}"
    if not text.strip().endswith("%"):
        return amount(text, label, source, zero=NOT_BILLED, negative=True, na=False).to_cents()
    share = percent(text, label, source, zero=NOT_BILLED)
    done = (tracked(line, "scheduled") * share).to_cents() - tracked(line, "previous")
    if done.value is None:
        raise EntryRefused(f"{label}: the scheduled value is Unknown, so type the amount instead")
    if done.value == 0:
        return Tracked.known_zero(NOT_BILLED)
    return Tracked(done.value, done.marker, source_ref=f"{source}: {text.strip()} complete to date")


def _line_sums(app: PayApplication, line: PayApplicationLine) -> LineSums:
    scheduled, previous, this, stored = (
        tracked(line, n) for n in ("scheduled", "previous", "this_period", "stored")
    )
    done = previous + this + stored
    kept = _retained(app, previous + this, stored)
    return LineSums(line, scheduled, previous, this, stored, done, done / scheduled,
                    scheduled - done, kept[0] + kept[1])  # fmt: skip


def _retained(app: PayApplication, work: Tracked, stored: Tracked) -> tuple[Tracked, Tracked]:
    return (
        (work * tracked(app, "retainage_work")).to_cents(),
        (stored * tracked(app, "retainage_stored")).to_cents(),
    )


def sums(app: PayApplication) -> Sums:
    lines = tuple(_line_sums(app, ln) for ln in app.lines.order_by("position"))
    parts = [_retained(app, ln.previous + ln.this_period, ln.stored) for ln in lines]
    original = _add([x.scheduled for x in lines if not x.line.is_change], "no contract line")
    changes = _add([x.scheduled for x in lines if x.line.is_change], "no approved change")
    done = _add([x.done for x in lines], "no contract line")
    work = _add([p[0] for p in parts], "no contract line")
    stored = _add([p[1] for p in parts], "no contract line")
    to_date, retainage = original + changes, work + stored
    earned = done - retainage
    earlier = last_issued(app.bid, app.number)
    before = Tracked.known_zero(FIRST) if earlier is None else sums(earlier).earned
    return Sums(lines, original, changes, to_date, done, work, stored, retainage, earned, before,
                earned - before, to_date - earned)  # fmt: skip


def _over(sum_: LineSums) -> str:
    """Why a line cannot be billed so: more than its value, or less than nothing."""
    done, value = sum_.done.value, sum_.scheduled.value
    if done is None or value is None:
        return ""
    if (value >= 0 and done > value) or (value < 0 and done < value):
        return f"line {sum_.line.key}: more is billed than its value"
    if (value >= 0 and done < 0) or (value < 0 and done > 0):
        return f"line {sum_.line.key}: less than nothing is billed to date"
    return ""


def save(app: PayApplication, data: Mapping[str, str], *, by: User) -> None:
    """Save the whole draft in one go: the period, the retainage and every line."""
    _team(app.bid, by)
    if app.issued_at is not None:
        raise EntryRefused("this application is issued: it is not changed")
    source = f"Entered on {SOURCE.lower()} {app.number}"
    with transaction.atomic(), audit_context(person=str(by.pk), source=SOURCE):
        try:
            app.period_to = date.fromisoformat(data.get("period_to", ""))
        except ValueError:
            raise EntryRefused("give the date the period ends") from None
        earlier = last_issued(app.bid, app.number)
        if earlier is not None and app.period_to <= earlier.period_to:
            raise EntryRefused(f"the period must end after {earlier.period_to:%d %b %Y}")
        for name, label in (("retainage_work", "Retainage on work"),
                            ("retainage_stored", "Retainage on stored materials")):  # fmt: skip
            put(app, {name: percent(data.get(name, ""), label, source,
                                    zero="the contract holds no retainage")})  # fmt: skip
        app.updated_by = by
        app.save()
        refresh(app, by=by)
        for line in app.lines.order_by("position"):
            here = f"Line {line.key}"
            put(line, {
                "this_period": _this_period(line, data.get(f"this_{line.position}", ""), here),
                "stored": amount(data.get(f"stored_{line.position}", ""),
                                 f"{here}, stored materials", source, zero=NONE_STORED,
                                 na=False).to_cents(),
            })  # fmt: skip
            line.updated_by = by
            line.save()
        over = [why for x in sums(app).lines if (why := _over(x))]
        if over:
            raise EntryRefused("; ".join(over))


def missing(app: PayApplication) -> list[str]:
    """What stops a draft from being issued ([] = nothing)."""
    names = {"scheduled": "its value", "this_period": "the work this period",
             "stored": "the materials stored", "previous": "the work billed before"}  # fmt: skip
    why = [
        f"line {ln.key}: {words} is not confirmed"
        for ln in app.lines.order_by("position")
        for name, words in names.items()
        if not tracked(ln, name).usable
    ]
    for name, words in (("retainage_work", "retainage on work"),
                        ("retainage_stored", "retainage on stored materials")):  # fmt: skip
        if not tracked(app, name).usable:
            why.append(f"{words} is not entered")
    held = {ln.key: tracked(ln, "scheduled").value for ln in app.lines.all()}
    now = {key: value.value for key, _, _, value in _wanted(app.bid)}
    if held != now:
        why.append("the contract changed since the last save: press Save to bring the lines in")
    return why


def issue(app: PayApplication, *, by: User) -> None:
    """Fix the application's figures. A person still signs and sends it outside BidSuite."""
    _team(app.bid, by)
    if app.issued_at is not None:
        raise EntryRefused("this application is already issued")
    why = missing(app)
    if why:
        raise EntryRefused("not issued yet: " + "; ".join(why))
    with transaction.atomic(), audit_context(person=str(by.pk), source=SOURCE):
        app.issued_by, app.issued_at, app.updated_by = by, timezone.now(), by
        app.save()


def find(bid: Bid, application_id: uuid.UUID) -> PayApplication | None:
    return PayApplication.objects.filter(bid=bid, application_id=application_id).first()


def confirmed(value: Tracked) -> bool:
    return value.marker in (Marker.NONE, Marker.KNOWN_ZERO) and value.value is not None
