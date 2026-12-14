"""7.5b CAS and accounting-system checks in gate G-16 (block B72b; design 7.5b, 4D.4 D
regulatory_check, 4D.5 G-16; AT-CP3 first half).

7.5b: "Gate G-16 also covers three regulatory_checks on a cost proposal: whether Cost
Accounting Standards apply and, if so, the coverage and the disclosure-statement status;
whether the contract type needs an adequate accounting system and the evidence the
company holds; and the certified cost or pricing data threshold ...". This module keeps
the first two on the latest version's cost proposal (cost_proposal_compliance) and lists
what is still Unknown. costproposal.input_problems() adds that list on a cost-type
proposal, so G-16 holds step 6 acceptance and price approval (AT-CP3: "G-16 holds while
CAS applicability or accounting-system adequacy is Unknown on a cost-type proposal").

Unknown means: no regulatory_check named, the check Not verified (regulatory.state: not
checked, a field missing, no or an old baseline), or the check says it applies and the
coverage, disclosure-statement status or evidence is blank.

TODO(design): 7.5b says G-16 covers these "on a cost proposal" but AT-CP3 tests them "on a
cost-type proposal": built as holding on cost-type work only (CostProposal.cost_type_work);
on other cost proposals they are recorded but not required.
TODO(design): 7.5b names no owner for these records (the bid team, as B50's elements) and
no value lists for coverage or disclosure-statement status (free text).
The third check (the certified-data threshold row by regulation_baseline and expected
award date) is B73's: G-16 keeps a Not verified line for it (costproposal.gate).
"""

from __future__ import annotations

import uuid

from django.db import transaction

from app.core.audit import audit_context
from app.core.models import User
from app.estimating import regulatory
from app.estimating.grids import GridInputError, team_people
from app.estimating.models import (
    Bid,
    BidVersion,
    CostProposal,
    CostProposalCompliance,
    RegulatoryCheck,
)
from app.estimating.release import latest_version
from app.estimating.versions import copy_row

YES = "Yes"


def _header(bid: Bid, by: User) -> CostProposal:
    if by.pk not in {u.pk for u in team_people(bid)}:
        raise GridInputError({"": "only the bid team records the cost proposal's checks"})
    version = latest_version(bid)
    header = CostProposal.objects.filter(version=version).first() if version else None
    if header is None:
        raise GridInputError({"": "start the cost proposal for the latest bid version first"})
    return header


def _check(bid: Bid, check_id: str, field: str) -> RegulatoryCheck:
    try:
        key = uuid.UUID(str(check_id))
    except ValueError:
        key = None
    check = RegulatoryCheck.objects.filter(bid=bid, check_id=key).first() if key else None
    if check is None:
        raise GridInputError({field: "a regulatory_check of this bid is required (7.5b)"})
    return check


def _save(header: CostProposal, by: User, **values: object) -> CostProposalCompliance:
    with transaction.atomic(), audit_context(person=str(by.pk), source="user"):
        row = CostProposalCompliance.objects.filter(proposal=header).first()
        if row is None:
            row = CostProposalCompliance(proposal=header, bid=header.bid, created_by=by)
        else:
            row.updated_by = by
        for name, value in values.items():
            setattr(row, name, value)
        row.save()
    return row


def record_cas(
    bid: Bid,
    check_id: str,
    *,
    by: User,
    coverage: str = "",
    disclosure_status: str = "",
) -> CostProposalCompliance:
    """Name the regulatory_check that says whether CAS apply; when it says Yes, the
    coverage and disclosure-statement status are required."""
    header = _header(bid, by)
    check = _check(bid, check_id, "cas_check")
    if check.applies == YES:
        errors = {
            name: "required when CAS apply (7.5b)"
            for name, value in (("coverage", coverage), ("disclosure_status", disclosure_status))
            if not value.strip()
        }
        if errors:
            raise GridInputError(errors)
    return _save(
        header,
        by,
        cas_check=check,
        cas_coverage=coverage.strip(),
        disclosure_status=disclosure_status.strip(),
    )


def record_accounting_system(
    bid: Bid, check_id: str, *, by: User, evidence: str = ""
) -> CostProposalCompliance:
    """Name the regulatory_check that says whether the contract type needs an adequate
    accounting system; when it says Yes, the evidence the company holds is required."""
    header = _header(bid, by)
    check = _check(bid, check_id, "accounting_check")
    if check.applies == YES and not evidence.strip():
        raise GridInputError({"evidence": "required when an adequate system is needed (7.5b)"})
    return _save(header, by, accounting_check=check, accounting_evidence=evidence.strip())


def _unknown(label: str, check: RegulatoryCheck | None) -> str:
    if check is None:
        return f"{label} Unknown: no regulatory_check recorded"
    marker, why = regulatory.state(check)
    return f"{label} Unknown: regulatory_check Not verified ({why})" if why else ""


def problems(header: CostProposal) -> list[str]:
    """What keeps CAS applicability or accounting-system adequacy Unknown (7.5b)."""
    row = CostProposalCompliance.objects.filter(proposal=header).first()
    cas = row.cas_check if row else None
    system = row.accounting_check if row else None
    found = [_unknown("CAS applicability", cas), _unknown("Accounting-system adequacy", system)]
    if row is not None and cas is not None and not found[0] and cas.applies == YES:
        found += [
            f"CAS {label} not recorded"
            for label, value in (
                ("coverage", row.cas_coverage),
                ("disclosure-statement status", row.disclosure_status),
            )
            if not value
        ]
    if row is not None and system is not None and not found[1] and system.applies == YES:
        if not row.accounting_evidence:
            found.append("Accounting-system adequacy Unknown: no evidence recorded")
    return [f for f in found if f]


def _same_check(src: RegulatoryCheck | None, new: BidVersion) -> RegulatoryCheck | None:
    """The new version's copy of a check (B59c2 copies checks with new IDs)."""
    if src is None:
        return None
    return RegulatoryCheck.objects.filter(
        version=new, subject_type=src.subject_type, citation=src.citation,
        created_at=src.created_at,
    ).first()  # fmt: skip


def copy_forward(old: BidVersion, new: BidVersion, by: User) -> int:
    """G-11 copier, listed in versioncopy.COPIES after cost_proposal (B59c2); the record's
    checks follow the copied ones."""
    row = CostProposalCompliance.objects.filter(proposal__version=old).first()
    header = CostProposal.objects.filter(version=new).first()
    if row is None or header is None:
        return 0
    copy_row(
        row,
        new,
        by,
        proposal=header,
        cas_check=_same_check(row.cas_check, new),
        accounting_check=_same_check(row.accounting_check, new),
    )
    return 1
