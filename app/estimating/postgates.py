"""Gates G-8, G-9, G-14 and G-15 on the bid's gate list (design 4D.5; block B100).

Each is enforced where it blocks: G-9 by the AI gateway on every call (gateway.py), G-14 by
Purchasing's Initial Build (award.state), G-15 on each PO or subcontract package before
READY FOR AUTHORIZED RELEASE (purchasing.release.gate). None blocks the bid's own READY,
so none is a HOLD reason here (holds=False). Before B100 the gate list showed all four as
"check not built yet".

- G-8: "Nothing is blocked; the owner and Contracts Lead are notified" (closeout.notify does
  that when the result is recorded). Here: Not verified while a step 10 closeout deadline's
  day count is Not verified (closeout.day_count, with regulatory.current_ids read once).
- G-9: no redaction authorization record exists (4D.4 G, TODO in ai/production.py), so the
  gateway refuses every call that carries a redacted file. Shown Passed with that reason.
- G-14: award.state(bid). Before award: Passed, "applies after award". Open: Failed with
  "Award setup open, differences listed" reasons.
- G-15: counted by package status in one query; Not verified while a package is on HOLD,
  whose failed checks are listed on the package (4D.5 "Failed checks listed on the
  package"); not worked out here (11.6 asks for set-based queries; the 9.8 checklist is per
  package).
TODO(design): 4D.5 gives no bid-level wording for these three gates; the wording here is a
build choice.
"""

from __future__ import annotations

from collections import Counter

from app.estimating import award, evaluation, regulatory
from app.estimating.acceptance import Outcome, TestResult
from app.estimating.models import Bid, CloseoutDeadline
from app.rules.contracts import Marker
from app.rules.status import PoStatus

G8, G9, G14, G15 = "G-8", "G-9", "G-14", "G-15"


def g8(bid: Bid) -> TestResult:
    rows = list(CloseoutDeadline.objects.filter(bid=bid).select_related("regulatory_check"))
    if not rows:
        return TestResult(Outcome.PASSED, ("applies once the result is recorded (step 10)",))
    current = regulatory.current_ids(bid)
    unverified = []
    for row in rows:
        check = row.regulatory_check
        if check is None or regulatory.state(check, current)[0] is Marker.NOT_VERIFIED:
            unverified.append(f"{row.kind}: day count Not verified")
    if unverified:
        return TestResult(Outcome.NOT_VERIFIED, tuple(unverified))
    return TestResult(Outcome.PASSED, ("every closeout day count is verified",))


def g9(bid: Bid) -> TestResult:
    return TestResult(Outcome.PASSED, (
        "checked by the AI gateway on every AI call; redaction authorizations are not built "
        "yet, so any call that carries a redacted file is refused",
    ))  # fmt: skip


def g14(bid: Bid) -> TestResult:
    if award.setup_of(bid) is None:
        return TestResult(Outcome.PASSED, ("applies after award: the bid has not been awarded",))
    setup = award.state(bid)
    if setup.accepted:
        return TestResult(Outcome.PASSED, ("award setup accepted",))
    return TestResult(Outcome.FAILED, setup.reasons)


def g15(bid: Bid) -> TestResult:
    from app.purchasing.models import PoPackage  # purchasing imports estimating

    counts = Counter(PoPackage.objects.filter(bid=bid).values_list("status", flat=True))
    if not counts:
        return TestResult(Outcome.PASSED, ("no PO or subcontract packages yet",))
    listed = ", ".join(f"{n} {status}" for status, n in sorted(counts.items()))
    why = f"checked on each package before release (9.8): {listed}"
    if counts[PoStatus.HOLD.value]:
        return TestResult(Outcome.NOT_VERIFIED, (f"{why}; the failed checks are listed on each "
                                                 "package on HOLD",))  # fmt: skip
    return TestResult(Outcome.PASSED, (why,))


def load() -> None:
    """Called by apps.py."""
    names = dict(evaluation.GATES)
    for gate_id, check in ((G8, g8), (G9, g9), (G14, g14), (G15, g15)):
        evaluation.register(evaluation.Kind.GATE, gate_id, check, name=names[gate_id],
                            holds=False)  # fmt: skip
