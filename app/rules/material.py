"""The material test (design 5.4; block B08).

5.4: "'Material' = affects responsiveness, eligibility, a certification or
representation, bid security, legal or ethical compliance, or cost/schedule beyond the
company threshold (post-award: contract compliance replaces responsiveness and bid
security). If no threshold is set, the item's materiality is Unknown and the program
prompts for the threshold (captured in 4D.3 and 4D.4 A; gate G-1)."

Decided at the B08 plan (2026-11-27): "beyond" means strictly greater than the
threshold; cost and schedule have separate thresholds, passed in by the caller (the
company Defaults page, 4D.3, is not built yet). Impacts and thresholds are Tracked, so
an Unknown impact gives Unknown, never "not material". A Not applicable impact or
threshold raises NotApplicableFactor, as 5.1 says for comparisons.

TODO(design): 4D.3 / 4D.4 A (not read in B08) set the threshold names and units.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from app.rules.tracked import Marker, Tracked

__all__ = ["MaterialFactor", "MaterialResult", "is_material"]


class MaterialFactor(StrEnum):
    RESPONSIVENESS = "responsiveness"
    ELIGIBILITY = "eligibility"
    CERTIFICATION_OR_REPRESENTATION = "certification or representation"
    BID_SECURITY = "bid security"
    LEGAL_OR_ETHICAL_COMPLIANCE = "legal or ethical compliance"
    CONTRACT_COMPLIANCE = "contract compliance"  # post-award only


_PRE_AWARD_ONLY = frozenset({MaterialFactor.RESPONSIVENESS, MaterialFactor.BID_SECURITY})
_POST_AWARD_ONLY = frozenset({MaterialFactor.CONTRACT_COMPLIANCE})


@dataclass(frozen=True)
class MaterialResult:
    """material is True, False, or None for Unknown."""

    material: bool | None
    reasons: tuple[str, ...]
    threshold_needed: tuple[str, ...] = ()  # thresholds the program must prompt for


def _beyond(impact: Tracked, threshold: Tracked) -> bool | None:
    """impact > threshold; None when either is Unknown."""
    not_beyond = threshold.ge(impact)
    return None if not_beyond is None else not not_beyond


def is_material(
    factors: Iterable[MaterialFactor],
    *,
    cost_impact: Tracked,
    schedule_impact: Tracked,
    cost_threshold: Tracked | None,
    schedule_threshold: Tracked | None,
    post_award: bool = False,
) -> MaterialResult:
    """Apply the 5.4 material test to one item."""
    chosen = frozenset(factors)
    wrong = chosen & (_PRE_AWARD_ONLY if post_award else _POST_AWARD_ONLY)
    if wrong:
        phase = "after award" if post_award else "before award"
        names = ", ".join(sorted(f.value for f in wrong))
        raise ValueError(f"{names} does not apply {phase} (5.4)")

    reasons = [f"affects {f.value}" for f in sorted(chosen)]
    unknown: list[str] = []
    needed: list[str] = []
    for label, impact, threshold in (
        ("cost", cost_impact, cost_threshold),
        ("schedule", schedule_impact, schedule_threshold),
    ):
        if threshold is None or threshold.value is None:
            if threshold is not None and threshold.marker is Marker.NOT_APPLICABLE:
                threshold.ge(impact)  # raises NotApplicableFactor (5.1)
            needed.append(label)
            unknown.append(f"{label} threshold not set")
            continue
        answer = _beyond(impact, threshold)
        if answer is None:
            unknown.append(f"{label} impact Unknown")
        elif answer:
            reasons.append(f"{label} beyond the company threshold")

    if reasons:
        return MaterialResult(True, tuple(reasons), tuple(needed))
    if unknown:
        return MaterialResult(None, tuple(unknown), tuple(needed))
    return MaterialResult(False, ("no material factor; within thresholds",))
