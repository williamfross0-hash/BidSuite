"""Double-count check (design 8.3a, 8.4 check 12, a Warning; B68b; AT-T19 is passed in B80).

warnings(bid) lists, for the measurements on the register sheets and the bid's Takeoff
Detail lines:
- two count marks on the same spot (same sheet);
- count marks with the same tag within 1/4 inch on paper (18 PDF points; a symbol and its
  tag), same sheet;
- the same shape measured twice (same sheet, tool and geometry);
- two identical lines, in the same package or in different packages.

TODO(design): 8.3a "on the same spot" has no distance: read as exactly the same point;
1/4 inch applies only to marks with the same tag, as written.
TODO(design): 8.3a "two lines are identical": every T4 column and Tracked value is compared
except the Item ID, the package, the measurement link and the typical-copy mark (a typical
copy differs in Location, so it is not flagged).
"""

from decimal import Decimal
from itertools import combinations

from django.db.models import QuerySet

from app.estimating.models import Bid
from app.rules.tracked import Tracked
from app.takeoff.aids import register_sheets
from app.takeoff.contracts import POINTS_PER_INCH
from app.takeoff.models import TEXT_COLUMNS, DetailLine, Measurement

NEAR = POINTS_PER_INCH / 4  # 1/4 inch on paper
_SKIPPED = ("package",)
_TRACKED = ("raw_quantity", "waste", "units_per_purchase")

type Mark = tuple[Measurement, Decimal, Decimal]


def _marks(rows: QuerySet[Measurement]) -> list[Mark]:
    found = []
    for m in rows.filter(tool="Count"):
        for x, y in m.geometry.get("marks", []):
            found.append((m, Decimal(x), Decimal(y)))
    return found


def _mark_warnings(marks: list[Mark]) -> list[str]:
    found = []
    for (a, ax, ay), (b, bx, by_) in combinations(marks, 2):
        if a.sheet_id != b.sheet_id:
            continue
        where = f"{a.sheet.label}: {a.item_id} and {b.item_id}"
        if (ax, ay) == (bx, by_):
            found.append(f"{where}: two count marks on the same spot ({ax}, {ay})")
        elif a.tag and a.tag == b.tag and (ax - bx) ** 2 + (ay - by_) ** 2 <= NEAR**2:
            found.append(f"{where}: {a.tag} marks within 1/4 inch")
    return found


def _shape_warnings(rows: QuerySet[Measurement]) -> list[str]:
    found = []
    for a, b in combinations(rows.exclude(tool="Count"), 2):
        if a.sheet_id == b.sheet_id and a.tool == b.tool and a.geometry == b.geometry:
            found.append(f"{a.sheet.label}: {a.item_id} and {b.item_id}: same shape measured twice")
    return found


def _key(line: DetailLine) -> tuple[object, ...]:
    texts = tuple(getattr(line, n) for n in TEXT_COLUMNS if n not in _SKIPPED)
    values = []
    for name in _TRACKED:
        v: Tracked = getattr(line, name)
        values.append((v.value, v.marker))
    rest = (line.method, line.unit, line.confidence, line.sheet_id)
    return (*texts, *values, *rest)


def _line_warnings(bid: Bid) -> list[str]:
    seen: dict[tuple[object, ...], DetailLine] = {}
    found = []
    for line in DetailLine.objects.filter(bid=bid, superseded__isnull=True).order_by("item_id"):
        key = _key(line)
        first = seen.setdefault(key, line)
        if first is not line:
            where = "same package" if first.package == line.package else "different packages"
            found.append(f"{first.item_id} and {line.item_id}: identical lines ({where})")
    return found


def warnings(bid: Bid) -> tuple[str, ...]:
    """Every 8.3a double-count warning for the bid (empty when none)."""
    rows = (
        Measurement.objects.filter(bid=bid, sheet__in=register_sheets(bid.bid_id))
        .select_related("sheet")
        .order_by("pk")
    )
    return tuple(_mark_warnings(_marks(rows)) + _shape_warnings(rows) + _line_warnings(bid))
