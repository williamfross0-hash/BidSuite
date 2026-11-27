"""B09: categories, statements, fingerprint and the other 5.5 guards. SAMPLE values only."""

import pytest

from app.rules.categories import (
    SEARCH_RESTRICTED_LABEL,
    approval_fingerprint,
    required_statements,
    search_restricted,
)
from app.rules.categories import ComplianceStatement as C
from app.rules.categories import InformationCategory as Cat
from app.rules.datagate import (
    ClassifiedImportRefused,
    ConfidentialQuoteError,
    SearchRestrictedError,
    require_not_classified,
    require_supplier_scope,
    require_web_search_allowed,
)

BASE = {C.C1, C.C2, C.C3, C.C4, C.C5}


def test_b09_category_names() -> None:
    assert [c.value for c in Cat] == ["Proprietary quotes", "FCI", "CUI", "Export-controlled"]
    assert [s.value for s in C] == [f"C{n}" for n in range(1, 8)]


def test_b09_required_statements() -> None:
    assert required_statements([]) == BASE
    assert required_statements([Cat.FCI, Cat.PROPRIETARY_QUOTES]) == BASE
    assert required_statements([Cat.CUI]) == BASE | {C.C6}
    assert required_statements([Cat.EXPORT_CONTROLLED]) == BASE | {C.C6, C.C7}
    with pytest.raises(TypeError):
        required_statements(["CUI"])  # type: ignore[list-item]


def test_b09_search_restricted() -> None:
    assert search_restricted([Cat.CUI])
    assert search_restricted([Cat.FCI, Cat.EXPORT_CONTROLLED])
    assert not search_restricted([Cat.FCI, Cat.PROPRIETARY_QUOTES])
    assert SEARCH_RESTRICTED_LABEL == "Not verified – search restricted"
    with pytest.raises(SearchRestrictedError):
        require_web_search_allowed([Cat.CUI])
    require_web_search_allowed([Cat.FCI])


def test_b09_fingerprint_stable_and_sensitive() -> None:
    a = approval_fingerprint([Cat.FCI, Cat.CUI], "sample-connector-1", [C.C1, C.C6])
    b = approval_fingerprint([Cat.CUI, Cat.FCI], "sample-connector-1", [C.C6, C.C1])
    assert a == b and len(a) == 64
    assert a != approval_fingerprint([Cat.FCI], "sample-connector-1", [C.C1, C.C6])
    assert a != approval_fingerprint([Cat.FCI, Cat.CUI], "sample-connector-2", [C.C1, C.C6])
    assert a != approval_fingerprint([Cat.FCI, Cat.CUI], "sample-connector-1", [C.C1])
    assert a != approval_fingerprint([Cat.FCI, Cat.CUI], None, [C.C1, C.C6])
    with pytest.raises(ValueError):
        approval_fingerprint([Cat.FCI], " ", [])
    with pytest.raises(TypeError):
        approval_fingerprint([Cat.FCI], None, ["C1"])  # type: ignore[list-item]


def test_b09_supplier_quote_never_in_another_suppliers_request() -> None:
    require_supplier_scope("sample-supplier-a", ["sample-supplier-a"])
    require_supplier_scope("sample-supplier-a", [])
    with pytest.raises(ConfidentialQuoteError):
        require_supplier_scope("sample-supplier-a", ["sample-supplier-a", "sample-supplier-b"])
    with pytest.raises(ConfidentialQuoteError):
        require_supplier_scope(None, ["sample-supplier-a"])


def test_b09_classified_import_refused_without_attestation() -> None:
    require_not_classified(True)
    with pytest.raises(ClassifiedImportRefused):
        require_not_classified(False)
