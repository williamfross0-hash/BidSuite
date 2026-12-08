"""Frozen contracts for app.servicequote (design 7.11, 7.4b T5-S, 4D.4 G, 9.6).

Written by block B33a, the module's first block. Typed enums, dataclasses and signatures
only, no logic. Later blocks import them and never change them (CLAUDE.md 4).

A service quote is an estimating Bid with one ServiceQuote header (B33 plan): 7.11 says the
path "reuses the rules engine, compliance matrix (T1), quote leveling (T7 ...) and
approvals", which all hang on a bid. Its routing, bid type, team, T1 rows and approvals are
the bid's. Its lines are T5-S rows keyed by an SVC- Item ID (6.2, 7.11).
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from typing import TYPE_CHECKING, Protocol

from app.rules.tracked import Tracked

if TYPE_CHECKING:
    from app.core.models import User
    from app.estimating.models import Bid


def _unknown() -> Tracked:
    return Tracked.unknown("not entered")


# ---- 7.4b Lists used by T5-S, spelled exactly as in Product 3 ----
class Process(StrEnum):
    """7.4b Lists "Process" (T5-S column J, Process Step)."""

    CRITICAL_CLEAN = "Critical Clean"
    OXYGEN_CLEAN = "Oxygen Clean"
    ULTRASONIC_CLEAN = "Ultrasonic Clean"
    PASSIVATION = "Passivation"
    FIELD_CLEAN = "Field Clean"
    AM_PART_CLEAN = "AM Part Clean"
    FABRICATION = "Fabrication"
    WELDING = "Welding"
    BLAST_AND_PAINT = "Blast and Paint"


class TestType(StrEnum):
    """7.4b Lists "Test" (T5-S column K, Test Type)."""

    NONE = "None"
    HYDROSTATIC = "Hydrostatic"
    PNEUMATIC = "Pneumatic"
    CRYOGENIC_COLDSHOCK = "Cryogenic/Coldshock"
    BUBBLE_POINT = "Bubble Point"
    VALVE_RECERTIFICATION = "Valve Recertification"


class ShopField(StrEnum):
    """7.4b Lists "ShopField" (T5-S column N)."""

    SHOP = "Shop"
    FIELD = "Field"


class LineMarker(StrEnum):
    """7.4b Lists "Marker" (T5-S column AE); "" = no marker."""

    NONE = ""
    UNKNOWN = "Unknown"
    NOT_VERIFIED = "Not verified"


class QuoteStrategy(StrEnum):
    """7.11 step 4: the three pricing strategies a service quote uses, named as the B23
    strategies register them (7.5): Lump Sum per lot, Unit Price per part, T&M for field
    service."""

    LUMP_SUM = "Lump sum / FFP"
    UNIT_PRICE = "Unit price"
    TIME_AND_MATERIALS = "T&M / labor-hour"


class Deliverable(StrEnum):
    """9.6 quality and contract data deliverables a service quote prices (T5-S column W
    "Documentation (CoC/Test Report/FAI)", 9.6 CDRL)."""

    COC = "CoC"
    TEST_REPORT = "Test Report"
    FAI = "FAI"
    CDRL = "CDRL"


# ---- intake (7.11 step 1) ----
@dataclass(frozen=True)
class QuoteIntake:
    """The service-quote header on a bid. The buyer and funding_source are the bid's routing
    (Q1, 4D.4 A); the parts list, drawings, SF 18 / SF 1449 are bid files (7.11 step 1)."""

    customer: str
    rfq_po_ref: str = ""
    po_terms: str = ""
    strategy: QuoteStrategy | None = None  # None = not chosen yet (price Unknown)


# ---- T5-S line (7.4b, 31 columns A-AE) ----
TEXT_COLUMNS: tuple[str, ...] = (
    "customer",  # B
    "rfq_po_ref",  # C
    "part",  # D Part or Assembly
    "part_number",  # E
    "material",  # G
    "customer_spec",  # H Required Specification (customer-supplied); "" = Unknown
    "cleanliness_requirement",  # I; "" = Unknown
    "process",  # J, Process list
    "test_type",  # K, Test list
    "test_medium",  # M; "" = Unknown
    "shop_field",  # N, ShopField list
    "lab_source",  # U Lab Analysis Source (In-house / Outside Quote ID)
    "documentation",  # W Documentation (CoC/Test Report/FAI)
    "lead_time",  # AC
    "trial_id",  # AD, a cleaning trial of this quote (7.11 step 5)
    "marker",  # AE, LineMarker
)

# Inputs (Tracked): F, L, O, P, R, S, T, V, X, Y, Z, AA.
TRACKED_INPUTS: tuple[str, ...] = (
    "quantity",  # F
    "test_pressure",  # L
    "labor_hours",  # O
    "labor_rate",  # P ($/hr)
    "clean_room_cost",  # R Clean-Room or Test-Stand Cost
    "consumables_cost",  # S
    "lab_cost",  # T Lab Analysis Cost
    "packaging_cost",  # V
    "documentation_cost",  # X
    "mobilization_cost",  # Y (Field)
    "crew_days",  # Z (Field)
    "equipment_cost",  # AA
)

# Formula columns, never typed: Q = O*P; AB = Q+R+S+T+V+X+Y+AA (7.4b T5-S).
FORMULA_COLUMNS: tuple[str, ...] = ("labor_cost", "line_total")

# The cost elements AB adds (7.4b T5-S AB), in column order.
TOTAL_COLUMNS: tuple[str, ...] = (
    "labor_cost",
    "clean_room_cost",
    "consumables_cost",
    "lab_cost",
    "packaging_cost",
    "documentation_cost",
    "mobilization_cost",
    "equipment_cost",
)


@dataclass(frozen=True)
class LineInputs:
    """One T5-S line as typed: texts by TEXT_COLUMNS name, Tracked inputs by
    TRACKED_INPUTS name. A value not given is Unknown, never 0 (5.1)."""

    texts: Mapping[str, str] = field(default_factory=dict)
    values: Mapping[str, Tracked] = field(default_factory=dict)


@dataclass(frozen=True)
class LineCosts:
    """The T5-S formula columns of one line."""

    labor_cost: Tracked  # Q
    line_total: Tracked  # AB


class LineRefused(Exception):
    """A T5-S line was refused; errors maps a column name ("" = the line) to the reason."""

    def __init__(self, errors: Mapping[str, str]) -> None:
        self.errors = dict(errors)
        super().__init__("; ".join(f"{k or 'line'}: {v}" for k, v in self.errors.items()))


class QuoteRefused(Exception):
    """A service-quote action was refused (not the bid team, no header, bad input)."""


# ---- pricing (7.11 step 4, 7.5) ----
@dataclass(frozen=True)
class PricingTerms:
    """Inputs the B23 strategies need besides the lines, each Unknown until given:
    the buyer's rounding step (Unit Price), material handling as a fraction and the ceiling
    (T&M), the escalation bearer (Lump Sum)."""

    rounding: Decimal | None = None
    material_handling: Tracked = field(default_factory=_unknown)
    ceiling: Tracked = field(default_factory=_unknown)
    escalation_bearer: str = ""


@dataclass(frozen=True)
class PricedServiceLine:
    item_id: str
    per_part_rate: Tracked  # Unit Price only; else Not applicable
    extended: Tracked


@dataclass(frozen=True)
class QuotePrice:
    strategy: QuoteStrategy | None
    price: Tracked
    lines: tuple[PricedServiceLine, ...] = ()
    findings: tuple[str, ...] = ()  # the strategy's HOLD / route / risk messages


# ---- cleaning trials (7.11 step 5) ----
@dataclass(frozen=True)
class TrialInputs:
    """A trial: the parts cleaned at no cost, its results and the process it proves."""

    parts: str
    results: str = ""  # "" = Unknown until recorded
    process_proven: str = ""  # "" = Unknown until recorded


# ---- T12-S release checklist and the quote letter (7.11 step 6; built by B33c) ----
@dataclass(frozen=True)
class ReleaseCheck:
    """One T12-S check: passed is None when it cannot be decided (Unknown = not passed)."""

    check: str
    passed: bool | None
    detail: str = ""
    applies: bool = True  # False: shown under "Not applicable to this bid" (11.2a)


# ---- signatures ----
class OpenQuote(Protocol):
    """open_quote(): the bid team adds the service-quote header to a bid."""

    def __call__(self, bid_id: uuid.UUID, intake: QuoteIntake, *, by: User) -> uuid.UUID: ...


class ComputeLine(Protocol):
    """compute(): Q and AB from a line's Tracked inputs (5.1 arithmetic)."""

    def __call__(self, values: Mapping[str, Tracked], /) -> LineCosts: ...


class SaveLine(Protocol):
    """save_line(): create (item_id None: the next SVC-<NNNN>) or change a T5-S line;
    returns its Item ID. Raises LineRefused."""

    def __call__(self, bid: Bid, item_id: str | None, inputs: LineInputs, *, by: User) -> str: ...


class PriceQuote(Protocol):
    """price_quote(): the quote's price through its B23 strategy."""

    def __call__(self, bid: Bid, terms: PricingTerms, /) -> QuotePrice: ...


class RecordTrial(Protocol):
    """record_trial(): a new cleaning trial on the quote; returns its trial ID."""

    def __call__(self, bid: Bid, trial: TrialInputs, *, by: User) -> str: ...


class SeedCatalog(Protocol):
    """seed_catalog(): the service catalog; the example steps load only with the example
    pack (1A). Returns the number of steps added; seeding again adds nothing."""

    def __call__(self, *, example_pack: bool) -> int: ...


class ReleaseChecklist(Protocol):
    """T12-S (B33c): every check for the quote, in order."""

    def __call__(self, bid: Bid, /) -> tuple[ReleaseCheck, ...]: ...


class GenerateQuoteLetter(Protocol):
    """The quote letter (B33c): refused unless every applicable T12-S check passed; returns
    the stored file's ID."""

    def __call__(self, bid: Bid, *, by: User) -> str: ...
