"""Missing Inputs panel (block B57c; design 4D.2 5, 4D.7, 4D.3).

4D.2 5 "Every capture field that is required and still Unknown or Not verified is listed
for the bid, ordered by: whether it blocks the current or next step; due date from the T3
calendar; materiality. Each entry shows the owner designation, the step blocked, why the
value is needed (with a source cite) and the default if one exists. Unaffected work
continues, and non-blocking gaps are recorded, not asked (Purchasing §15)."
4D.3 "A required setting with no value shows in the Missing Inputs panel": the company-side
list app.core.timing.missing_inputs() (B15c6a) is added after the bid's own entries.

"Required" = a registry required_rule that starts with "Required". Values are read with
capture.resolve(); fields kept in their own tables (bid team, regulatory checks, redaction
authorization, T5-S lines) are reported by their own gates and services, not here. The
derived bid type is Not verified until the Contracts Lead confirms it (4D.4 A).

TODO(design): 4D.2 5 "due date from the T3 calendar" and "materiality": T3 rows and amounts
are not linked to capture fields, so both are Unknown for registry entries; the order falls
back to blocking, then the step needed, then the label.
TODO(design): "Required if the location is outside the US": the location is free text, so
whether the condition holds is Unknown until the bid team records where the work is on the Bid
facts page (B129); for work in the United States the host-country verifier is not asked for.
TODO(design): 4D.7 2/4 (AI missing_inputs, EST-02 merge, the gateway's refusal) belong to
the AI blocks; they can merge their entries into this list.
B29b: register_entries() lets a source add whole lines (EST-02's accepted lines). They come
after the bid's registry entries in the source's own order (4D.7 4 "prioritized"); a line
whose key is a registry field is left out, since the registry entry is the live one.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date

from app.core import timing
from app.core.contracts import Designation
from app.estimating import capture, steps
from app.estimating.models import Bid, CaptureField, StepDefinition, StepState
from app.rules.contracts import Marker

BLOCKS = "Blocks"
UNKNOWN = "Unknown"
NO_DEFAULT_RULES = frozenset({"", "none", "None", UNKNOWN})
# The registry names no owner, but only this designation can set it (bids.set_routing_fact).
OWNERS = {"evaluated_price_rule": Designation.CONTRACTS_LEAD.value}
MISSING = (Marker.UNKNOWN, Marker.NOT_VERIFIED)

# Services whose capture fields live in their own tables add their own entries (B59a: the
# 7.5a pricing inputs): fn(bid) -> (field_key, marker, why) for each missing registry key.
Source = Callable[[Bid], Iterable[tuple[str, Marker, str]]]
SOURCES: dict[str, Source] = {}


def register_source(name: str, fn: Source | None) -> None:
    """Add (or with None remove) a source of Missing Inputs entries."""
    if fn is None:
        SOURCES.pop(name, None)
    else:
        SOURCES[name] = fn


@dataclass(frozen=True)
class MissingEntry:
    """One line of the Missing Inputs panel."""

    label: str
    field_key: str
    marker: str  # "Unknown" or "Not verified"
    owner: str  # designation, or "Unknown"
    step: int | None  # step blocked; None = Unknown
    step_name: str
    blocks: bool  # registry gate "Blocks"; False = recorded, not asked
    blocks_now: bool  # blocks the current or the next step
    due: date | None  # T3 due date; None = Unknown
    materiality: str
    why: str
    cite: str
    default: str
    url: str = ""

    @property
    def step_words(self) -> str:
        return UNKNOWN if self.step is None else f"Step {self.step} {self.step_name}"

    @property
    def effect(self) -> str:
        if not self.blocks:
            return "Recorded, not asked"
        return "Blocks the current or next step" if self.blocks_now else "Blocks a later step"


def current_step(bid: Bid) -> int | None:
    """The lowest step not yet accepted (None when every step is accepted)."""
    open_steps = [n for n, s in steps.states(bid).items() if s != StepState.ACCEPTED.value]
    return min(open_steps) if open_steps else None


def _default(rule: str) -> str:
    return "No default" if rule.strip() in NO_DEFAULT_RULES else rule


def _entry(
    spec: CaptureField, marker: Marker, now: int | None, names: dict[int, str], why: str = ""
) -> MissingEntry:
    step = spec.needed_by_step
    blocks = spec.gate == BLOCKS
    blocks_now = blocks and now is not None and step is not None and step in (now, now + 1)
    return MissingEntry(
        label=spec.label,
        field_key=spec.field_key,
        marker=marker.value,
        owner=OWNERS.get(spec.field_key, spec.owner_designation) or UNKNOWN,
        step=step,
        step_name=names.get(step, "") if step is not None else "",
        blocks=blocks,
        blocks_now=blocks_now,
        due=None,
        materiality=UNKNOWN,
        why=why or spec.required_rule,
        cite=spec.source_cite,
        default=_default(spec.default_rule),
    )


def _at_home(bid: Bid) -> bool:
    return capture.resolve(bid, "host_country").value == capture.HOME_COUNTRY


def _bid_entries(bid: Bid) -> Iterable[MissingEntry]:
    now = current_step(bid)
    names = dict(StepDefinition.objects.values_list("number", "name"))
    required = CaptureField.objects.filter(required_rule__startswith="Required").order_by(
        "field_key"
    )
    for spec in required:
        try:
            found = capture.resolve(bid, spec.field_key)
        except capture.CaptureRefused:
            continue  # kept in its own table: its own gate or service reports it
        if spec.field_key == "host_country_verifier" and _at_home(bid):
            continue
        if spec.field_key == "bid_type" and found.known and not bid.bid_type_confirmed:
            why = "Derived from the routing; the Contracts Lead has not confirmed it (4D.4 A)"
            yield _entry(spec, Marker.NOT_VERIFIED, now, names, why)
        elif not found.known and found.marker in MISSING:
            yield _entry(spec, found.marker, now, names)
    extra = [entry for fn in SOURCES.values() for entry in fn(bid)]
    specs = CaptureField.objects.in_bulk([key for key, _m, _w in extra])
    for key, marker, why in extra:
        if key in specs:
            yield _entry(specs[key], marker, now, names, why)


def _company_entries() -> Iterable[MissingEntry]:
    for item in timing.missing_inputs():
        yield MissingEntry(
            label=item.text,
            field_key="",
            marker=UNKNOWN,
            owner="Administrator",
            step=None,
            step_name="",
            blocks=False,
            blocks_now=False,
            due=None,
            materiality=UNKNOWN,
            why="A required company setting has no value (4D.3)",
            cite="4D.3",
            default="No default",
            url=item.url,
        )


def _order(e: MissingEntry) -> tuple[bool, bool, date, bool, int, str]:
    return (
        not e.blocks_now,
        e.due is None,
        e.due or date.max,
        e.step is None,
        e.step if e.step is not None else 0,
        e.label,
    )


EntrySource = Callable[[Bid], Iterable[MissingEntry]]
ENTRY_SOURCES: dict[str, EntrySource] = {}


def register_entries(name: str, fn: EntrySource | None) -> None:
    """Add (or with None remove) a source of whole Missing Inputs lines (B29b, EST-02)."""
    if fn is None:
        ENTRY_SOURCES.pop(name, None)
    else:
        ENTRY_SOURCES[name] = fn


def _added_entries(bid: Bid) -> Iterable[MissingEntry]:
    found = [entry for fn in ENTRY_SOURCES.values() for entry in fn(bid)]
    keys = {e.field_key for e in found}
    registry = set(
        CaptureField.objects.filter(field_key__in=keys).values_list("field_key", flat=True)
    )
    return [e for e in found if e.field_key not in registry]


def missing_inputs(bid: Bid) -> list[MissingEntry]:
    """The bid's Missing Inputs, in 4D.2 5 order, then the lines added by sources (EST-02),
    then the company settings still blank."""
    bid_entries = sorted(_bid_entries(bid), key=_order)
    return bid_entries + list(_added_entries(bid)) + list(_company_entries())
