"""G-11 copy-forward for the remaining version-scoped tables (block B59c2; design 4D.6
versioning rule, 4D.5 G-11, 7.4, 7.4c T10/T11, 7.4f, 7.4g, 7.5b).

4D.6: "Rows with version_id are copied forward when a bid_version is created. Their
provenance is preserved and approvals are never copied (gate G-11)." Each copier is
registered with versions.register_copy() after B59c1's own copiers, parents before
children (composite FKs are triggers on SQLite and constraints on PostgreSQL), and runs
inside versions.new_version()'s transaction.

Copied: regulation_baseline and regulatory_check (new IDs; a check keeps its verification
against the copied baseline; the bid-start size standard is such a check), release_terms,
bidform_line (T10), package_item (T11), trade_package, scope_assignment, qualification,
package_revision, rom_estimate, rom_line, rom_plug, cost_proposal, cost_element,
cost_indirect_rate and (B72b) cost_proposal_compliance. Approvals cleared: bidform_line
explanation_approval (with its
difference_category, which the bidform_line_explained CHECK ties to it),
trade_package make_or_buy_approval_id, rom_estimate approval_id (an Accepted Plug ROM is
Draft again, 7.4g CHECK "purpose <> 'Plug' OR approval_id IS NOT NULL OR status =
'Draft'"). Not copied (approval records): bid_tier_override, rom_plug_approval,
bid_approval, wage_determination. rom_plug is the plug's record, not an approval: it is
copied so gate G-13 holds the new version until the plug is approved again (B59c2 plan).

TODO(design): 7.4c T9 risk and 7.4 exclusion and allowance carry version_id but are keyed
(bid_id, <id>) (B21b, B54a), so a copy would repeat the key: they stay bid-level rows read
by every version. Keying them by version is a model change for its own block.
TODO(design): 7.4c T11 Checked By / Check Date are read as a check, not an approval
record, and are copied; T10 explanation text is kept (provenance) while its approval and
category are cleared, so AT-S6 needs the Pricing Approver again on an approved difference.
"""

from __future__ import annotations

import uuid

from app.core.models import User
from app.estimating import costcompliance, versions
from app.estimating.models import (
    BidformLine,
    BidVersion,
    CostElement,
    CostIndirectRate,
    CostProposal,
    PackageItem,
    PackageRevision,
    PricingTerm,
    Qualification,
    RegulationBaseline,
    RegulatoryCheck,
    ReleaseTerms,
    RomEstimate,
    RomLine,
    RomPlug,
    ScopeAssignment,
    TradePackage,
)
from app.estimating.versions import copy_row, copy_rows

PLUG, ACCEPTED, DRAFT = "Plug", "Accepted", "Draft"
JOC_CHECK = "joc.book_edition_check"  # pricing term naming a regulatory_check (B59a)


def _regulatory(old: BidVersion, new: BidVersion, by: User) -> int:
    """Baselines (new IDs, created_at kept, so the newest stays current), then checks with
    their baseline remapped; the JOC book-edition pricing term follows its check."""
    baselines: dict[uuid.UUID, RegulationBaseline] = {}
    for b in RegulationBaseline.objects.filter(version=old).order_by("created_at", "baseline_id"):
        baselines[b.baseline_id] = copy_row(b, new, by, baseline_id=uuid.uuid4())
    checks: dict[str, str] = {}
    found = RegulatoryCheck.objects.filter(version=old).order_by("created_at", "check_id")
    for c in found:
        copy = copy_row(
            c,
            new,
            by,
            check_id=uuid.uuid4(),
            baseline=baselines.get(c.baseline_id) if c.baseline_id else None,
        )
        checks[str(c.check_id)] = str(copy.check_id)
    for term in PricingTerm.objects.filter(version=new, field_key__startswith=JOC_CHECK):
        if term.text_value.strip() in checks:
            term.text_value, term.updated_by = checks[term.text_value.strip()], by
            term.save()
    return len(baselines) + len(checks)


def _release_terms(old: BidVersion, new: BidVersion, by: User) -> int:
    return copy_rows(ReleaseTerms, old, new, by, order="created_at")


def _bidform(old: BidVersion, new: BidVersion, by: User) -> int:
    # 7.4 explanation_approval_id is an approval: cleared with its category (CHECK).
    clear = ("explanation_approval", "difference_category")
    return copy_rows(BidformLine, old, new, by, clear=clear, order="bid_line")


def _package_items(old: BidVersion, new: BidVersion, by: User) -> int:
    return copy_rows(PackageItem, old, new, by, order="pkg_item_id")


def _scope(old: BidVersion, new: BidVersion, by: User) -> int:
    """trade_package before the rows that reference it (scope_assignment, package_revision,
    rom_estimate); make_or_buy_approval_id is an approval (7.4f)."""
    count = copy_rows(
        TradePackage, old, new, by, clear=("make_or_buy_approval_id",), order="package_id"
    )
    count += copy_rows(ScopeAssignment, old, new, by, order="item_id")
    count += copy_rows(Qualification, old, new, by, order="qual_id")
    return count + copy_rows(PackageRevision, old, new, by, order="seq")


def _rom(old: BidVersion, new: BidVersion, by: User) -> int:
    """rom_estimate (approval_id cleared; an Accepted Plug ROM is Draft again), its lines,
    then rom_plug (its approvals are not copied, so G-13 holds until they are recorded)."""
    count = 0
    for rom in RomEstimate.objects.filter(version=old).order_by("rom_id"):
        status = DRAFT if rom.purpose == PLUG and rom.status == ACCEPTED else rom.status
        copy_row(rom, new, by, clear=("approval_id",), status=status)
        count += 1
    count += copy_rows(RomLine, old, new, by, order="rom_id")
    return count + copy_rows(RomPlug, old, new, by, order="rom_id")


def _cost_proposal(old: BidVersion, new: BidVersion, by: User) -> int:
    """7.5b header (keyed by version; data_check follows the copied regulatory_check),
    then its elements and indirect rates with new IDs. The certificate is a bid_approval
    and is not copied."""
    proposal = CostProposal.objects.filter(version=old).first()
    if proposal is None:
        return 0
    check = None
    if proposal.data_check is not None:
        src = proposal.data_check
        check = RegulatoryCheck.objects.filter(
            version=new,
            subject_type=src.subject_type,
            citation=src.citation,
            created_at=src.created_at,
        ).first()
    copy = copy_row(proposal, new, by, data_check=check)
    count = 1
    for el in CostElement.objects.filter(proposal=proposal).order_by("created_at", "line_id"):
        copy_row(el, new, by, line_id=uuid.uuid4(), proposal=copy)
        count += 1
    for rate in CostIndirectRate.objects.filter(proposal=proposal).order_by(
        "created_at", "rate_id"
    ):
        copy_row(rate, new, by, rate_id=uuid.uuid4(), proposal=copy)
        count += 1
    return count


COPIES = (
    ("regulatory_check", _regulatory),
    ("release_terms", _release_terms),
    ("bidform_line", _bidform),
    ("package_item", _package_items),
    ("scope", _scope),
    ("rom_estimate", _rom),
    ("cost_proposal", _cost_proposal),
    ("cost_proposal_compliance", costcompliance.copy_forward),  # B72b, after its header
)


def load() -> None:
    """Register after versions.load() (B59c1's copiers run first)."""
    for name, fn in COPIES:
        versions.register_copy(name, fn)
