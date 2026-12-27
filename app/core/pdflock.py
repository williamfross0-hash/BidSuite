"""One PDF library call at a time (B144, bsbugs BS-046).

The web process serves several requests at once in threads (Dockerfile, gunicorn --threads).
PDFium, under pypdfium2, is not thread-safe, not even for two different documents, so
install() puts one lock around every native PDFium call; that also covers calls pypdfium2
makes when an object is thrown away, and code written later. html_to_pdf() makes a PDF with
WeasyPrint under a lock of its own, because its thread safety is Not verified.
"""

from __future__ import annotations

import ctypes
import threading
from collections.abc import Callable
from functools import wraps
from typing import Any

_PDFIUM = threading.RLock()  # re-entrant: PDFium may call back into Python and in again
_WEASYPRINT = threading.Lock()
_NATIVE = ("FPDF", "FORM_", "FSDK_")  # PDFium's own names (the module also has memmove)


def _locked(native: Any) -> Callable[..., Any]:
    @wraps(native, assigned=("__name__",), updated=())
    def call(*args: Any) -> Any:
        with _PDFIUM:
            return native(*args)

    return call


def install() -> None:
    """Guard every PDFium function. pypdfium2 looks each one up in this module per call."""
    import pypdfium2.raw as pdfium_c  # type: ignore[import-untyped]

    for name in unguarded():
        setattr(pdfium_c, name, _locked(getattr(pdfium_c, name)))


def unguarded() -> list[str]:
    """PDFium functions without the lock (none after install())."""
    import pypdfium2.raw as pdfium_c

    native = ctypes._CFuncPtr  # type: ignore[attr-defined]
    found = vars(pdfium_c).items()
    return [n for n, v in found if n.startswith(_NATIVE) and isinstance(v, native)]


def html_to_pdf(html: str) -> bytes:
    from weasyprint import HTML  # type: ignore[import-untyped]  # loaded for PDFs (needs Pango)

    with _WEASYPRINT:
        pdf: bytes = HTML(string=html).write_pdf()
    return pdf
