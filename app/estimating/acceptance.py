"""Acceptance-test framework for the step engine (design 7.3, Appendix D3; block B18a).

7.3: "class AcceptanceTest(Protocol): one class per A3 'Acceptance test' cell", with
evaluate(ctx: BidContext) -> TestResult. Each step's test is looked up by the step
definition's acceptance_test_id. A block that builds a step's records registers the real
test with register(); until then the step's test is NotBuiltYet, whose result is
"Not verified" (never a silent pass) and is recorded on the step approval and shown.

TODO(design): D3 gives the test text but no IDs, and AT-S1 is a service-quote test; IDs
are "D3-S<n>", except step 6, which keeps "AT-S6" as 7.3 names it.
"""

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from app.estimating.models import Bid, StepDefinition


class Outcome(StrEnum):
    PASSED = "Passed"
    FAILED = "Failed"
    NOT_VERIFIED = "Not verified"  # the step's test is not built yet


@dataclass(frozen=True)
class TestResult:
    """What a step's acceptance test found; reasons say why it failed or is Not verified."""

    outcome: Outcome
    reasons: tuple[str, ...] = ()

    __test__ = False  # not a pytest class

    @classmethod
    def passed(cls) -> TestResult:
        return cls(Outcome.PASSED)

    @classmethod
    def failed(cls, reasons: list[str] | tuple[str, ...]) -> TestResult:
        if not reasons:
            raise ValueError("a failed test needs at least one reason")
        return cls(Outcome.FAILED, tuple(reasons))

    @classmethod
    def not_verified(cls, reason: str) -> TestResult:
        return cls(Outcome.NOT_VERIFIED, (reason,))

    @property
    def ok(self) -> bool:
        """True when the step may be accepted (passed, or Not verified and recorded)."""
        return self.outcome is not Outcome.FAILED


@dataclass(frozen=True)
class BidContext:
    """What a test reads. Later blocks read the bid's own rows from here (4D.6)."""

    bid: Bid
    step: StepDefinition


class AcceptanceTest(Protocol):
    """One class per A3 "Acceptance test" cell (7.3)."""

    id: str

    def evaluate(self, ctx: BidContext) -> TestResult: ...


class NotBuiltYet:
    """Stand-in until the block that builds the step's records registers the real test."""

    def __init__(self, test_id: str, text: str) -> None:
        self.id = test_id
        self.text = text

    def evaluate(self, ctx: BidContext) -> TestResult:
        return TestResult.not_verified(f"{self.id} not built yet: {self.text}")


_REGISTRY: dict[str, AcceptanceTest] = {}


def register(test: AcceptanceTest) -> AcceptanceTest:
    """Register a step's acceptance test by its id (later blocks call this)."""
    _REGISTRY[test.id] = test
    return test


def unregister(test_id: str) -> None:
    _REGISTRY.pop(test_id, None)


def test_for(step: StepDefinition) -> AcceptanceTest:
    """The registered test for a step, or NotBuiltYet with the D3 test text."""
    found = _REGISTRY.get(step.acceptance_test_id)
    if found is None:
        return NotBuiltYet(step.acceptance_test_id, step.acceptance_test)
    return found


test_for.__test__ = False  # type: ignore[attr-defined]


# Gates that hold a step's acceptance (4D.5 "Blocks" column), by step number (B50).
# A guard returns the reasons the step is held; none = not held.
Guard = Callable[[Bid], list[str]]
_GUARDS: dict[int, dict[str, Guard]] = {}


def register_guard(step: int, gate_id: str, guard: Guard | None) -> None:
    """Add (or with None remove) a gate's hold on a step's acceptance."""
    if guard is None:
        _GUARDS.get(step, {}).pop(gate_id, None)
    else:
        _GUARDS.setdefault(step, {})[gate_id] = guard


def run(bid: Bid, step: StepDefinition) -> TestResult:
    """The step's test; a failing guard makes it Failed with the gate's reasons."""
    result = test_for(step).evaluate(BidContext(bid, step))
    held = [
        f"{gate_id}: {reason}"
        for gate_id, guard in _GUARDS.get(step.number, {}).items()
        for reason in guard(bid)
    ]
    if not held:
        return result
    kept = result.reasons if result.outcome is Outcome.FAILED else ()
    return TestResult.failed((*kept, *held))
