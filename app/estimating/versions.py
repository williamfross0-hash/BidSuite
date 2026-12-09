"""Gate G-11: a new bid version with copy-forward (block B59c1; design 4D.5 G-11, 4D.6
versioning rule, 7.4 bid_version; AT-C11).

4D.6: "Rows with version_id are copied forward when a bid_version is created. Their
provenance is preserved and approvals are never copied (gate G-11)." new_version() makes
the next bid_version (seq + 1, parent = the latest, status HOLD, no price approval, the
same prime) and runs every registered copier in registration order inside one
transaction. Each module that owns a version-scoped table registers its copier with
register_copy(name, fn); fn(old, new, by) returns the number of rows it copied.

Copied rows keep every column (value, marker, source, as-of, provenance, reasons) and
their original creator and creation time (4D.6 bid_capture_value entered_by/at are
created_by/at, B17c2a); updated_by is the person who made the version. Approval columns
are cleared. Steps and approvals are kept per bid (B18a), so the new version records the
7.3 change "Any change to the approved price" (steps 6 and 7 reopened, the Pricing
Approver approval cleared): the version needs a new price approval (AT-C11).

Built here: bid_capture_value, bid_threshold_tier, bid_rate, pricing_terms (B59a),
wage_decision and wage_rate (B59b; a Governing decision arrives Proposed, because its
Contracts Lead determination is an approval), and the T12 rows (reseeded, not copied).
TODO(design): the other version-scoped tables (regulation baseline and checks,
release_terms, T10, T9, T11, scope, ROM, cost proposal) register their copiers in B59c2.
TODO(design): 7.4 / 4D.5 name no designation for creating a version (the bid team), no
rule for which reasons may follow which (any 7.4 reason but Initial; 7.3a "Start next
phase" needs a Shortlisted outcome, not built), and no bid-level status change (bid.status
is left as it is; 7.3a "Bid-level status … is the latest version's status").

B60a (7.4 "subcontract bids: one version chain per prime", AT-V1): start_prime_chain()
opens a prime's chain with its own Initial version; new_version(..., prime=) continues
that chain (parent = the prime's latest version). seq stays unique per bid (max + 1).
TODO(design): 7.4 does not say how a prime's chain starts, whether it copies the bid's
Initial values (not copied), or which version the bid-level readers use with several
chains (they read the bid's highest seq).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from django.db import models, transaction

from app.core.audit import audit_context
from app.core.models import User
from app.estimating import evaluation, release, steps
from app.estimating.acceptance import TestResult
from app.estimating.grids import team_people
from app.estimating.models import (
    Bid,
    BidCaptureValue,
    BidPrime,
    BidRate,
    BidThresholdTier,
    BidVersion,
    ChangeEvent,
    PricingTerm,
    VersionReason,
    WageDecision,
    WageRate,
)

GATE_ID = "G-11"
STAMPS = ("created_by", "created_at", "updated_by", "updated_at")
GOVERNING, PROPOSED = "Governing", "Proposed"

type Copier = Callable[[BidVersion, BidVersion, User], int]

# name → copier, in registration order (a child table registers after its parent).
COPIERS: dict[str, Copier] = {}


class VersionRefused(Exception):
    """A new version refused; the message says why."""


@dataclass(frozen=True)
class NewVersion:
    version: BidVersion
    copied: dict[str, int]  # copier name → rows copied
    change: ChangeEvent


def register_copy(name: str, fn: Copier | None) -> None:
    """Register (or with None remove) a version-scoped table's copier."""
    COPIERS.pop(name, None)
    if fn is not None:
        COPIERS[name] = fn


def copy_row[M: models.Model](
    row: M, new: BidVersion, by: User, *, clear: Iterable[str] = (), **values: object
) -> M:
    """A copy of row on version new: every column kept (by attname, so Tracked companion
    columns come along), version and updated_by set, the named columns reset to their
    defaults, values applied; saved as a new row."""
    model = type(row)
    copy = model()
    for f in model._meta.concrete_fields:
        if f.name in ("updated_by", "updated_at"):
            continue
        setattr(copy, f.attname, getattr(row, f.attname))
    if any(f.name == "version" for f in model._meta.concrete_fields):
        copy.version = new  # type: ignore[attr-defined]
    for name in clear:
        cleared = model._meta.get_field(name)
        if not isinstance(cleared, models.Field):
            raise TypeError(f"{name} is not a column of {model.__name__}")
        setattr(copy, cleared.attname, cleared.get_default())
    for name, value in values.items():
        setattr(copy, name, value)
    copy.updated_by = by  # type: ignore[attr-defined]
    copy.save(force_insert=True)
    return copy


def copy_rows(
    model: type[models.Model],
    old: BidVersion,
    new: BidVersion,
    by: User,
    *,
    clear: Iterable[str] = (),
    order: str = "pk",
) -> int:
    """Copy every row of model on version old to version new (keyed by bid + version)."""
    found = model._default_manager.filter(version=old).order_by(order)
    count = 0
    for row in found:
        copy_row(row, new, by, clear=clear)
        count += 1
    return count


# --- built-in copiers ---


def _capture(old: BidVersion, new: BidVersion, by: User) -> int:
    # 4D.6 bid_capture_value.approval_id is an approval: never copied.
    return copy_rows(BidCaptureValue, old, new, by, clear=("approval_id",), order="field")


def _tiers(old: BidVersion, new: BidVersion, by: User) -> int:
    return copy_rows(BidThresholdTier, old, new, by, order="tier_no")


def _rates(old: BidVersion, new: BidVersion, by: User) -> int:
    return copy_rows(BidRate, old, new, by, order="key")


def _pricing(old: BidVersion, new: BidVersion, by: User) -> int:
    return copy_rows(PricingTerm, old, new, by, order="field_key")


def _wages(old: BidVersion, new: BidVersion, by: User) -> int:
    """wage_decision with new IDs and the supersedes chain remapped, then its rates.
    The Contracts Lead determination (governs) is not copied: Governing → Proposed."""
    found = list(WageDecision.objects.filter(version=old).order_by("created_at", "wd_id"))
    new_ids: dict[uuid.UUID, WageDecision] = {}
    count = 0
    for d in found:  # a successor is created after the decision it supersedes
        copy = copy_row(
            d,
            new,
            by,
            clear=("governs", "applicability_check"),
            wd_id=uuid.uuid4(),
            status=PROPOSED if d.status == GOVERNING else d.status,
            supersedes=new_ids.get(d.supersedes_id) if d.supersedes_id else None,
        )
        new_ids[d.wd_id] = copy
        count += 1
    for rate in WageRate.objects.filter(decision__in=found).order_by("decision", "classification"):
        copy_row(rate, new, by, decision=new_ids[rate.decision_id])
        count += 1
    return count


def _release(old: BidVersion, new: BidVersion, by: User) -> int:
    """T12: results and evidence belong to the version they were checked on; the new
    version gets the 21 seed rows (B25a seed)."""
    release.seed(new, by=by)
    return len(release.CHECK_IDS)


def _versions(bid: Bid, prime: BidPrime | None = None) -> BidVersion:
    found = bid.versions.select_for_update()
    if prime is not None:
        found = found.filter(bid_prime=prime)
    latest = found.order_by("-seq").first()
    if latest is None:
        raise VersionRefused(
            "the bid has no version" if prime is None else "this prime has no version chain yet"
        )
    return latest


def _next_seq(bid: Bid) -> int:
    top = bid.versions.order_by("-seq").values_list("seq", flat=True).first()
    return (top or 0) + 1


def start_prime_chain(bid: Bid, prime: BidPrime, *, by: User) -> BidVersion:
    """7.4: open one prime's version chain with its own Initial version (HOLD)."""
    if by.pk not in {u.pk for u in team_people(bid)}:
        raise VersionRefused("only the bid team starts a prime's version chain")
    if prime.bid_id != bid.bid_id:
        raise VersionRefused("that prime is not on this bid")
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        if bid.versions.select_for_update().filter(bid_prime=prime).exists():
            raise VersionRefused("this prime already has its version chain")
        return BidVersion.objects.create(
            bid=bid,
            seq=_next_seq(bid),
            reason=VersionReason.INITIAL,
            bid_prime=prime,
            created_by=by,
        )


def new_version(
    bid: Bid,
    reason: str,
    *,
    by: User,
    detail: str,
    prime: BidPrime | None = None,
    phase: str | None = None,
    price_required: bool | None = None,
) -> NewVersion:
    """G-11: create the next bid_version and copy the latest version's values forward.
    phase and price_required (B61b, 7.3a.5 "Start next phase") set the new row's 7.3a.6
    values before the copiers run; without them the row inherits the parent's."""
    if by.pk not in {u.pk for u in team_people(bid)}:
        raise VersionRefused("only the bid team creates a new bid version")
    if reason not in {r.value for r in VersionReason} or reason == VersionReason.INITIAL:
        raise VersionRefused("choose a reason other than Initial (7.4 bid_version.reason)")
    if not detail.strip():
        raise VersionRefused("describe why the new version is needed")
    text = detail.strip()
    with transaction.atomic(), audit_context(person=str(by.pk), source="user", reason=text):
        old = _versions(bid, prime)
        new = BidVersion.objects.create(
            bid=bid,
            seq=_next_seq(bid),
            parent_version=old,
            reason=reason,
            bid_prime_id=old.bid_prime_id,
            created_by=by,
            **({} if phase is None else {"procurement_phase": phase}),
            **({} if price_required is None else {"price_required": price_required}),
        )
        copied = {name: fn(old, new, by) for name, fn in COPIERS.items()}
        change = steps.record_new_version(
            bid, by=str(by.pk), detail=f"New bid version {new.seq} ({reason}): {text}"
        )
        return NewVersion(new, copied, change)


def _g11(bid: Bid) -> TestResult:
    """G-11 holds nothing (4D.5 "While missing": —): copy-forward happens by construction
    inside new_version()."""
    return TestResult.passed()


def load() -> None:
    for name, fn in (
        ("bid_capture_value", _capture),
        ("bid_threshold_tier", _tiers),
        ("bid_rate", _rates),
        ("pricing_terms", _pricing),
        ("wage_decision", _wages),
        ("release_check", _release),
    ):
        register_copy(name, fn)
    evaluation.register(
        evaluation.Kind.GATE,
        GATE_ID,
        _g11,
        name="New bid version created",
        holds=False,
        owner="Bid team",
    )
