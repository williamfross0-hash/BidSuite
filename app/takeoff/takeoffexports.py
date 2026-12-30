"""The takeoff as XML and as a summary PDF (design 8.9.4 Exports; block T15; AT-T44).

    /bids/<bid_id>/takeoff/export/xml/       GET: one element per current line
    /bids/<bid_id>/takeoff/export/summary/   GET: the Takeoff summary PDF

Only the bid team downloads them; each download, allowed or refused, is one download-log row
with the SHA-256 of the bytes sent, as the takeoff workbook's (8.5). Both hold the current
lines and the bid's marking banner (4C). Totals use total() (5.1): a total that includes an
Unknown is the known subtotal plus the count of Unknown lines, and those lines are listed.

FIELDS are the names of the 8.9.4 takeoff data feed, which will use the same list.
The bid's custom columns (8.9.4; T13b) follow them: a <column name="…"> each in the XML, and
their own tables in the PDF.
"""

import hashlib
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from xml.etree import ElementTree as ET

from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponse
from django.http.response import HttpResponseBase
from django.template.loader import render_to_string
from django.utils import timezone
from django.views.decorators.http import require_GET

from app.core.audit import record_download
from app.core.pdflock import html_to_pdf
from app.estimating import cuidesignation
from app.estimating.grids import tracked_text
from app.estimating.models import Bid
from app.estimating.pages import _open_bid
from app.estimating.rawdata import banner
from app.rules.contracts import Marker
from app.rules.tracked import Total, Tracked, total
from app.takeoff import columnvalues
from app.takeoff.customcolumns import of_bid
from app.takeoff.detail import current_lines, quantity_with_waste
from app.takeoff.download import file_name
from app.takeoff.models import DetailLine

NO_LOCATION = "No location given"
COLUMNS_ACROSS = 6


def _raw(line: DetailLine) -> Tracked:
    value: Tracked = getattr(line, "raw_quantity")  # noqa: B009
    return value


def layer_of(line: DetailLine) -> str:
    """A measured line's layer (8.9.3: the package's own when none is named); "" by hand."""
    return (line.measurement.layer or line.package) if line.measurement else ""


def sheet_of(line: DetailLine) -> str:
    return line.sheet_ref or (str(line.sheet) if line.sheet else "")


# 8.9.4 Takeoff data feed: Item ID, package, description, location, layer, tag, quantity,
# quantity with waste, unit, confidence, sheet.
FIELDS: tuple[tuple[str, Callable[[DetailLine], str | Tracked]], ...] = (
    ("item_id", lambda ln: ln.item_id),
    ("package", lambda ln: ln.package),
    ("description", lambda ln: ln.description),
    ("location", lambda ln: ln.location),
    ("layer", layer_of),
    ("tag", lambda ln: ln.measurement.tag if ln.measurement else ""),
    ("quantity", _raw),
    ("quantity_with_waste", quantity_with_waste),
    ("unit", lambda ln: ln.unit),
    ("confidence", lambda ln: ln.confidence),
    ("sheet", sheet_of),
)


def export_lines(bid: Bid) -> list[DetailLine]:
    return list(current_lines(bid).select_related("measurement", "sheet").order_by("item_id"))


def quantity_text(line: DetailLine) -> str:
    return tracked_text(_raw(line))


def _clean(text: str) -> str:
    """Text without the control characters XML 1.0 does not allow."""
    return "".join(c for c in text if c in "\t\n\r" or (c >= " " and c not in "\ufffe\uffff"))


def _fill(node: ET.Element, value: str | Tracked) -> None:
    if not isinstance(value, Tracked):
        node.text = _clean(value)
        return
    plain = None if value.value is None else f"{value.value.normalize():f}"
    node.text = str(value.marker.value) if plain is None else plain
    if value.marker is not Marker.NONE:
        node.set("marker", str(value.marker.value))


def to_xml(bid: Bid) -> bytes:
    """Every current line as a <line>; an Unknown is the word Unknown, never 0. A quantity
    whose marker is not plain says so in its marker attribute."""
    root = ET.Element(
        "takeoff",
        bid=_clean(bid.bid_no),
        name=_clean(bid.name),
        exported=timezone.localtime().isoformat(timespec="seconds"),
    )
    if marking := banner(bid):
        root.set("marking", marking.upper())
        for label, words in cuidesignation.lines(bid):
            ET.SubElement(root, "designation", label=label).text = _clean(words)
    lines = export_lines(bid)
    custom = columnvalues.rows_for(bid, lines)
    for line in lines:
        node = ET.SubElement(root, "line")
        for name, read in FIELDS:
            value = read(line)
            child = ET.SubElement(node, name)
            _fill(child, value)
        for cell in custom[line.pk]:
            child = ET.SubElement(node, "column", name=_clean(cell.column["name"]))
            _fill(child, cell.text if cell.value is None else cell.value)
    ET.indent(root)
    out: bytes = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    return out


@dataclass(frozen=True)
class TotalRow:
    group: str
    unit: str
    lines: int
    quantity: str
    with_waste: str


def total_text(t: Total) -> str:
    """5.1: the known subtotal and the count of Unknown lines; never 0 for Unknown."""
    if t.component_count == t.not_applicable_count:
        return str(Marker.NOT_APPLICABLE.value)
    if t.component_count == t.unknown_count + t.not_applicable_count:
        return f"Unknown ({t.unknown_count})"
    text = f"{t.known_subtotal.normalize():f}"
    if t.unknown_count:
        text += f" known + {t.unknown_count} Unknown"
    return f"{text} ({t.not_verified_count} Not verified)" if t.not_verified_count else text


def totals_by(lines: Iterable[DetailLine], group: Callable[[DetailLine], str]) -> list[TotalRow]:
    """Quantity and Quantity with Waste by group and unit; units are never added together."""
    groups: dict[tuple[str, str], list[DetailLine]] = {}
    for line in lines:
        groups.setdefault((group(line), line.unit), []).append(line)
    return [
        TotalRow(
            name,
            unit,
            len(held),
            total_text(total(_raw(ln) for ln in held)),
            total_text(total(quantity_with_waste(ln) for ln in held)),
        )
        for (name, unit), held in sorted(groups.items())
    ]


def _custom_tables(bid: Bid, lines: list[DetailLine]) -> list[dict[str, object]]:
    """The custom columns, COLUMNS_ACROSS to a table so that they fit the page."""
    cells, names = columnvalues.rows_for(bid, lines), [c["name"] for c in of_bid(bid)]
    return [
        {
            "names": names[at : at + COLUMNS_ACROSS],
            "rows": [
                (ln, [c.shown for c in cells[ln.pk][at : at + COLUMNS_ACROSS]]) for ln in lines
            ],
        }
        for at in range(0, len(names) if lines else 0, COLUMNS_ACROSS)
    ]


def summary_context(bid: Bid) -> dict[str, object]:
    lines = export_lines(bid)
    rows: list[dict[str, object]] = [
        {
            "line": ln,
            "quantity": tracked_text(_raw(ln)),
            "with_waste": tracked_text(quantity_with_waste(ln)),
            "sheet": sheet_of(ln),
        }
        for ln in lines
    ]
    no_quantity = [
        r for r, ln in zip(rows, lines, strict=True) if _raw(ln).marker is Marker.UNKNOWN
    ]
    no_waste = [
        r
        for r, ln in zip(rows, lines, strict=True)
        if _raw(ln).value is not None and quantity_with_waste(ln).marker is Marker.UNKNOWN
    ]
    return {
        "bid": bid,
        "at": timezone.localtime().strftime("%d %b %Y %H:%M %Z"),
        "marking": banner(bid).upper(),
        "designation": cuidesignation.lines(bid),
        "packages": totals_by(lines, lambda ln: ln.package),
        "locations": totals_by(lines, lambda ln: ln.location.strip() or NO_LOCATION),
        "rows": rows,
        "custom": _custom_tables(bid, lines),
        "no_quantity": no_quantity,
        "no_waste": no_waste,
    }


def to_pdf(bid: Bid) -> bytes:
    return html_to_pdf(render_to_string("takeoff/summary_pdf.html", summary_context(bid)))


KINDS: dict[str, tuple[Callable[[Bid], bytes], str, str, str]] = {
    "xml": (to_xml, "Takeoff", "xml", "application/xml"),
    "summary": (to_pdf, "Takeoff_Summary", "pdf", "application/pdf"),
}


@require_GET
def export(request: HttpRequest, bid_id: uuid.UUID, kind: str) -> HttpResponseBase:
    make, stem, ending, content_type = KINDS[kind]
    ref = f"takeoff-{kind}:{bid_id}"
    try:
        opened = _open_bid(request, bid_id)
    except PermissionDenied:
        record_download(getattr(request.user, "pk", ""), ref, allowed=False, bid_id=str(bid_id),
                        detail={"reason": "not on the bid team"})  # fmt: skip
        raise
    if isinstance(opened, HttpResponse):
        record_download("", ref, allowed=False, bid_id=str(bid_id),
                        detail={"reason": "signed out"})  # fmt: skip
        return opened
    user, bid = opened
    data, name = make(bid), file_name(bid, stem=stem, ending=ending)
    detail = {"name": name, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
    record_download(user.pk, ref, allowed=True, bid_id=str(bid.bid_id), detail=detail)
    response = HttpResponse(data, content_type=content_type)
    response["Content-Disposition"] = f'attachment; filename="{name}"'
    response["X-Content-Type-Options"] = "nosniff"
    return response
