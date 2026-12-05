"""Block B63b1: bid outputs, first part (design 7.9 Outputs, 4C; AT-E22 for the internal
estimate and basis of estimate, the compliance and evaluation cross-reference and the
release decision record). SAMPLE data only."""

import io
from pathlib import Path

import pytest
from openpyxl import load_workbook
from pytest_django.fixtures import Settings as SettingsWrapper
from test_b17b_wizard import _client
from test_b18a_steps import Team
from test_b18a_steps import team as team
from test_b61a_qualifications import REQ
from test_b61b_phases import _submitted
from test_b63b2_outputs import at_e22_b63b2

from app.core.models import BidFile
from app.estimating import outputs, phases, workbook
from app.estimating.models import Bid, BidCategory, BidOutput
from app.estimating.outputs import Context, OutputRefused
from app.estimating.rawdata import banner
from app.estimating.workbook import ImportRefused
from app.exports.xlsx import read_workbook
from app.rules.categories import InformationCategory

pytestmark = pytest.mark.django_db

KINDS = ("estimate-boe", "compliance-xref", "release-record")


def _bytes(row: BidOutput) -> bytes:
    from django.conf import settings

    return (Path(settings.BIDSUITE_FILES_ROOT) / row.file.path).read_bytes()


def _sheet(data: bytes, name: str) -> list[tuple[str, ...]]:
    book = load_workbook(io.BytesIO(data))
    return [tuple(str(c or "") for c in r) for r in book[name].iter_rows(values_only=True)]


def _two_versions(team: Team, bid_no: str) -> Bid:
    """B61b's SAMPLE Prequalification bid, submitted (version 1)."""
    bid, notice = _submitted(team, bid_no)
    BidCategory.objects.create(bid=bid, category=InformationCategory.FCI.value,
                               created_by=team.estimator)  # fmt: skip
    return bid


def _check(bid: Bid, row: BidOutput, seq: int, kind: str) -> None:
    """The output records its version: row, file name, file contents."""
    assert (row.bid_id, row.version.seq, row.kind) == (bid.bid_id, seq, kind)
    assert row.file.name.endswith(f"_v{seq}.{outputs.FILE_STEM[kind][1]}")
    assert row.file.bid_ref == str(bid.bid_id) and row.sha256 == row.file.sha256
    assert row.file.categories == [InformationCategory.FCI.value]  # marking banner kept (4C)
    data = _bytes(row)
    if kind == "release-record":
        assert data.startswith(b"%PDF")
        return
    book = read_workbook(data)
    assert book.meta["version"] == str(seq) and book.meta["kind"] == f"output-{kind}"
    readme = dict((r[0], r[1]) for r in _sheet(data, "Read Me")[1:])
    assert readme["Bid version"].startswith(f"Version {seq} (")
    assert readme["Output"] == outputs.WORDS[kind]


def test_at_e22_outputs_per_bid_version(team: Team, settings: SettingsWrapper,
                                        tmp_path: Path) -> None:  # fmt: skip
    """AT-E22: each output listed under Outputs in 7.9 that is built so far is generated
    for one bid version and records that version: here the internal estimate and basis of
    estimate, the compliance and evaluation cross-reference and the release decision
    record (B63b1); then at_e22_b63b2() for the subcontract scope letter, flowdown review
    and price-cut request record per prime, the JV split record and the GMP breakdown."""
    settings.BIDSUITE_FILES_ROOT = str(tmp_path)
    bid = _two_versions(team, "SAMPLE-B63B1-E22")
    first = {k: outputs.generate(bid, k, by=team.estimator) for k in KINDS}
    for kind, row in first.items():
        _check(bid, row, 1, kind)

    # The basis of estimate keeps markers: the SAMPLE line's Unknown quantity stays Unknown.
    boe = _sheet(_bytes(first["estimate-boe"]), "Basis of Estimate")
    qty = next(r for r in boe if r[0] == "MP-EST-0001" and r[2] == "Quantity")
    assert qty[3:5] == ("Unknown", "Unknown") and qty[5] == "SAMPLE: later phase"
    # The 7.9 import refuses an output (it is a record of a version, not the workbook).
    stored = first["estimate-boe"].file
    with pytest.raises(ImportRefused):
        workbook.import_workbook(bid, stored.file_id, by=team.estimator)

    # The cross-reference links T1 to the version's evaluation factor and claim.
    xref = _sheet(_bytes(first["compliance-xref"]), "Compliance")
    req = next(r for r in xref if r[0] == REQ)
    assert req[11] == "F-1" and req[9] == outputs.NONE  # no T11 row placed for it
    evals = _sheet(_bytes(first["compliance-xref"]), "Evaluation")
    assert evals[1][0] == "F-1" and evals[1][3] == REQ and "C-1 (PastPerformance" in evals[1][5]

    # The release record lists the version's T12 checks and the N/A ones with reasons.
    html = outputs.release_record_html(
        Context(bid, bid.versions.get(seq=1), team.estimator, first["release-record"].created_at,
                banner(bid))
    )  # fmt: skip
    assert 'id="version">Version 1 (Initial)' in html
    assert "N/A – SAMPLE: this phase requires no bid security" in html
    assert "SAMPLE-receipt.pdf (rev 1)" in html and "Submitted" in html

    # Version 2: new outputs record version 2; version 1's files and records are kept.
    notice = BidFile.objects.get(bid_ref=str(bid.bid_id), name="SAMPLE-phase-notice.pdf")
    phases.record_phase_outcome(bid, "Shortlisted", notice_file_id=str(notice.file_id),
                                by=team.manager)  # fmt: skip
    phases.start_next_phase(bid, by=team.manager, detail="SAMPLE: invited to Phase 2")
    second = {k: outputs.generate(bid, k, by=team.estimator) for k in KINDS}
    for kind, row in second.items():
        _check(bid, row, 2, kind)
        assert row.file.name != first[kind].file.name and not first[kind].file.superseded
    again = outputs.generate(bid, "release-record", by=team.estimator)  # same version again
    assert again.file.revision == 2 and again.file.name == second["release-record"].file.name
    assert BidFile.objects.get(file_id=second["release-record"].file_id).superseded
    assert BidOutput.objects.filter(bid=bid).count() == 7
    assert [o.version.seq for o in outputs.outputs_for(bid)][:4] == [2, 2, 2, 2]

    at_e22_b63b2(team)  # B63b2's five outputs (service-quote letter B33, forms B31/B32)


def test_b63b1_outputs_page(team: Team, settings: SettingsWrapper, tmp_path: Path) -> None:
    """The Outputs page generates for the latest version and lists each output with its
    version and a Documents download; the Documents page lists it (4C); refusals 400."""
    settings.BIDSUITE_FILES_ROOT = str(tmp_path)
    bid = _two_versions(team, "SAMPLE-B63B1-PAGE")
    client = _client(team.estimator, team.estimator_secret)
    url = f"/bids/{bid.bid_id}/outputs/"
    page = client.post(url, {"kind": "compliance-xref"})
    assert page.status_code == 200
    made = BidOutput.objects.get(bid=bid)
    body = page.content.decode()
    assert 'id="made"' in body and "Version 1" in body and 'id="help"' in body
    download = client.get(f"/bids/{bid.bid_id}/files/{made.file_id}/")
    assert download.status_code == 200
    docs = client.get(f"/bids/{bid.bid_id}/documents/").content.decode()
    assert made.file.name in docs
    assert client.post(url, {"kind": "price-list"}).status_code == 400
    with pytest.raises(OutputRefused, match="team"):
        outputs.generate(bid, "estimate-boe", by=team.outsider)
