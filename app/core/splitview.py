"""Split view: the document or drawing beside the grid (design 11.2a; B83d2b2).

The takeoff grid, quote leveling (register grid "quotes") and compliance (register grid
"compliance") pages offer a picker, a GET select named ``doc``, of the bid's current files
(core BidFile with bid_ref = the bid and superseded False, by name). The chosen file opens
beside the grid through the B13b checked download (bid_file_download), so every opening is
permission-checked and logged; this module adds no download route. A PDF is drawn page by
page by the takeoff asset splitview.mjs with the vendored PDF.js (B35b); any other file gets
a link to its checked download.

A ``doc`` that is not a current file of this bid (another bid's file, a superseded revision,
an unknown or malformed ID) is refused beside the picker as a fix (11.2a "Errors that say the
fix", B83d2b1 pattern) and no link to it is shown. The template core/splitview.html draws the
picker (part "pick") and the document side (part "doc") the same way on the three pages.

Unsaved work (B83e; Bill's follow-up to B83d2b2): on the takeoff grid the rows are typed into
the page's POST form and kept nowhere else, so a GET picker lost them. There the picker is
drawn inside that form (``posted``): its Show button posts every typed row with the choice,
the page draws the rows again unsaved, and the chosen ``doc`` rides along with every later
post. On quote leveling and compliance each cell saves itself when it loses focus (B83b), so
the GET picker stays; the grid page waits for those saves before it changes the document.

TODO(design): 11.2a names no way to tell a drawing from another file: a file whose name ends
in ".pdf" is drawn; every other file is offered as a link. The picker lists every current
file of the bid (11.2a names no category filter).
"""

from collections.abc import Iterable
from typing import Any

from django.urls import reverse

from app.core.fixes import say
from app.core.models import BidFile

PICK = "doc"
HEADER = "Document beside the grid"
ENTER = "Choose one of this bid's current files from the list, or No document"


def current_files(bid_ref: str) -> list[BidFile]:
    """The bid's current files (never a superseded revision), by name."""
    return list(BidFile.objects.filter(bid_ref=bid_ref, superseded=False).order_by("name"))


def _refusal(bid_ref: str, doc: str) -> str:
    """Why ``doc`` is not offered: a superseded revision of this bid, or not a file of it.
    Another bid's file and an unknown ID read the same, so nothing about other bids shows."""
    if (
        doc.isdigit()
        and BidFile.objects.filter(bid_ref=bid_ref, file_id=int(doc), superseded=True).exists()
    ):
        return say(HEADER, "that file is an earlier revision that a newer upload replaced", ENTER)
    return say(HEADER, "that file is not a current file of this bid", ENTER)


def split_view(
    bid_ref: str, doc: str, keep: Iterable[tuple[str, str]] = (), posted: bool = False
) -> dict[str, Any]:
    """The picker and document side for one page.

    ``doc`` is the page's ?doc= value ("" = no document); ``keep`` the other query pairs the
    picker form carries so the grid stays as it is shown (filters, sort, columns, view).
    ``posted`` draws the picker inside the page's own POST form (the takeoff grid, B83e).
    """
    files = current_files(bid_ref)
    doc = doc.strip()
    chosen = next((f for f in files if doc.isdigit() and f.file_id == int(doc)), None)
    error = _refusal(bid_ref, doc) if doc and chosen is None else ""
    url = ""
    if chosen is not None:
        url = reverse("bid_file_download", kwargs={"bid_ref": bid_ref, "file_id": chosen.file_id})
    return {
        "files": files,
        "doc": str(chosen.file_id) if chosen is not None else "",
        "chosen": chosen,
        "error": error,
        "url": url,
        "is_pdf": chosen is not None and chosen.name.lower().endswith(".pdf"),
        "keep": [(k, v) for k, v in keep if k not in (PICK, "page")],
        "posted": posted,
        # The takeoff assets (B35b pages.asset, signed-in only): no static-files setting.
        "module": reverse("takeoff_asset", args=["splitview.mjs"]),
        "pdfjs": reverse("takeoff_asset", args=["pdfjs/pdf.min.mjs"]),
        "worker": reverse("takeoff_asset", args=["pdfjs/pdf.worker.min.mjs"]),
    }


def query_pairs(get: Any) -> list[tuple[str, str]]:
    """Every (name, value) pair of a QueryDict, repeated names kept (e.g. col=)."""
    return [(k, v) for k, values in get.lists() for v in values]
