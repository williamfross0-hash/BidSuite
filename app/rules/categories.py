"""Information categories, compliance statements and the approval fingerprint (design 5.5).

Pure rule logic: no models. The bid record, its data-approval record and the company's
wording of C1 to C7 are stored by the owning modules; this module only names the
categories and statements and decides which statements a bid needs.
"""

import hashlib
import json
from collections.abc import Iterable
from enum import StrEnum


class InformationCategory(StrEnum):
    """The information categories each project records (5.5)."""

    PROPRIETARY_QUOTES = "Proprietary quotes"
    FCI = "FCI"
    CUI = "CUI"
    EXPORT_CONTROLLED = "Export-controlled"


# Categories that need a connector with the CUI/ITAR mark and are SearchRestricted (5.5).
RESTRICTED: frozenset[InformationCategory] = frozenset(
    {InformationCategory.CUI, InformationCategory.EXPORT_CONTROLLED}
)

# Shown on a field whose search is refused (5.5).
SEARCH_RESTRICTED_LABEL = "Not verified – search restricted"


class ComplianceStatement(StrEnum):
    """The compliance statements C1 to C7 held by the data-approval record (5.5).

    Only the identifiers live here; the wording is the company's to set in company
    settings (5.5).
    """

    C1 = "C1"  # category confirmed against the files' markings
    C2 = "C2"  # nothing classified
    C3 = "C3"  # distribution and NDA terms allow storage and processing
    C4 = "C4"  # storage allowed for the category
    C5 = "C5"  # the bid's connector approved for the category
    C6 = "C6"  # CUI safeguards (CUI and export-controlled bids)
    C7 = "C7"  # export-control access (export-controlled bids)


_ALWAYS = frozenset(
    {
        ComplianceStatement.C1,
        ComplianceStatement.C2,
        ComplianceStatement.C3,
        ComplianceStatement.C4,
        ComplianceStatement.C5,
    }
)


def _categories(values: Iterable[InformationCategory]) -> frozenset[InformationCategory]:
    result = frozenset(values)
    for value in result:
        if not isinstance(value, InformationCategory):
            raise TypeError(f"not an information category: {value!r}")
    return result


def required_statements(
    categories: Iterable[InformationCategory],
) -> frozenset[ComplianceStatement]:
    """The statements a bid with these categories must have ticked (5.5).

    C1 to C5 on every bid (design owner, B09 plan, 2026-11-27); C6 when the bid holds CUI
    or export-controlled information; C7 when it holds export-controlled information.
    """
    cats = _categories(categories)
    needed = set(_ALWAYS)
    if cats & RESTRICTED:
        needed.add(ComplianceStatement.C6)
    if InformationCategory.EXPORT_CONTROLLED in cats:
        needed.add(ComplianceStatement.C7)
    return frozenset(needed)


def search_restricted(categories: Iterable[InformationCategory]) -> bool:
    """True when a document or field tagged with these categories is SearchRestricted (5.5)."""
    return bool(_categories(categories) & RESTRICTED)


def approval_fingerprint(
    categories: Iterable[InformationCategory],
    connector_id: str | None,
    ticks: Iterable[ComplianceStatement],
) -> str:
    """SHA-256 fingerprint of the category, the connector and the ticks (5.5).

    Any change to one of them changes the fingerprint, which makes an earlier data
    approval stale. None means the bid has no AI connector. The canonical form (sorted
    JSON) is a build choice; the design names only what is fingerprinted.
    """
    cats = _categories(categories)
    marks = frozenset(ticks)
    for mark in marks:
        if not isinstance(mark, ComplianceStatement):
            raise TypeError(f"not a compliance statement: {mark!r}")
    if connector_id is not None and (not isinstance(connector_id, str) or not connector_id.strip()):
        raise ValueError("connector_id must be a non-empty string or None")
    canonical = json.dumps(
        {
            "categories": sorted(c.value for c in cats),
            "connector": connector_id,
            "ticks": sorted(m.value for m in marks),
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(canonical.encode("ascii")).hexdigest()
