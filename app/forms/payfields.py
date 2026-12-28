"""The pay application fields a mapped form may take (block B158; bsbugs BS-088; design 7.10,
7.12): the figures of the bid's last issued application, and its lines by number ("Pay line 3:
This period"), so an owner's or a licensed payment form fills from the schedule of values.
"""

from app.estimating import billing
from app.estimating.models import AwardSetup, Bid
from app.forms.contracts import FilledValue, FormRefused
from app.rules.tracked import Tracked

LINES = 40  # line numbers offered to the mapper; a longer application is refused, never cut
HEAD = {
    "original": "Pay application: original contract sum",
    "changes": "Pay application: net change by approved changes",
    "to_date": "Pay application: contract sum to date",
    "done": "Pay application: total completed and stored",
    "retainage_work": "Pay application: retainage on completed work",
    "retainage_stored": "Pay application: retainage on stored materials",
    "retainage": "Pay application: total retainage",
    "earned": "Pay application: total earned less retainage",
    "before": "Pay application: less earlier applications",
    "due": "Pay application: payment due now",
    "balance": "Pay application: balance to finish with retainage",
}
NUMBER, PERIOD, CONTRACT = (
    "Pay application: number",
    "Pay application: period to",
    "Contract number",
)
COLUMNS = {
    "scheduled": "Scheduled value",
    "previous": "Billed before",
    "this_period": "This period",
    "stored": "Stored now",
    "done": "Completed and stored",
    "percent": "Percent complete",
    "balance": "Balance to finish",
    "retainage": "Retainage",
}
TOTALS = {k: f"Pay lines, total: {v}" for k, v in COLUMNS.items() if k != "percent"}


def line_name(number: int, column: str) -> str:
    return f"Pay line {number}: {column}"


NAMES: tuple[str, ...] = (
    NUMBER, PERIOD, CONTRACT, *HEAD.values(), *TOTALS.values(),
    *(line_name(n, c) for n in range(1, LINES + 1)
      for c in ("Item number", "Description", *COLUMNS.values())),
)  # fmt: skip


def _money(value: Tracked) -> str:
    cents = value.to_cents().value
    return "" if cents is None or not billing.confirmed(value) else f"{cents:,.2f}"


def values(bid: Bid) -> dict[str, FilledValue]:
    """Every pay application field that has a confirmed value on this bid."""
    found: dict[str, str] = {}
    setup = AwardSetup.objects.filter(bid=bid).first()
    if setup is not None:
        found[CONTRACT] = setup.contract_number
    app = billing.last_issued(bid)
    if app is not None:
        sums = billing.sums(app)
        found[NUMBER], found[PERIOD] = str(app.number), f"{app.period_to:%m/%d/%Y}"
        found |= {words: _money(getattr(sums, key)) for key, words in HEAD.items()}
        for key, words in TOTALS.items():
            parts = [getattr(x, key) for x in sums.lines]
            found[words] = _money(billing._add(parts, "no contract line"))
        for n, x in enumerate(sums.lines, start=1):
            found[line_name(n, "Item number")] = x.line.key
            found[line_name(n, "Description")] = x.line.description
            for key, words in COLUMNS.items():
                value: Tracked = getattr(x, key)
                share = "" if value.value is None else f"{value.value * 100:.1f}%"
                found[line_name(n, words)] = share if key == "percent" else _money(value)
    source = "award setup" if app is None else f"pay application {app.number}"
    return {k: FilledValue("", v, source) for k, v in found.items() if v}


def check_room(bid: Bid, used: list[str]) -> None:
    """Refuse a form with fewer lines than the application has: a line is never left off."""
    mapped = [int(name.split(":")[0].rsplit(" ", 1)[1]) for name in used
              if name.startswith("Pay line ")]  # fmt: skip
    app = billing.last_issued(bid)
    if not mapped or app is None:
        return
    held = app.lines.count()
    if held > max(mapped):
        raise FormRefused(
            f"pay application {app.number} has {held} lines and this form is mapped for "
            f"{max(mapped)}: use a form with more lines, or the workbook made by BidSuite"
        )
