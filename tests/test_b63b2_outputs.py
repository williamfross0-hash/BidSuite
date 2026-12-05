"""Block B63b2: bid outputs, second part (design 7.9 Outputs, 7.4, 7.4f, 4D.4 B, 7.5, 5.1,
5.6; AT-E22 for the subcontract scope letter, flowdown review and price-cut request record
per prime, the JV split record and the GMP breakdown). SAMPLE data only.

AT-E22 is test_at_e22_outputs_per_bid_version in tests/test_b63b1_outputs.py; it calls
at_e22_b63b2() below for these five outputs.
"""

import io
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest
from django.conf import settings as django_settings
from openpyxl import load_workbook
from pytest_django.fixtures import Settings as SettingsWrapper
from test_b17b_wizard import _client
from test_b17c1_parties import _start
from test_b18a_steps import Team
from test_b18a_steps import team as team
from test_b19a_grids import _file
from test_b20a_estimate import _item
from test_b22_quotes import _quote
from test_b54b_scope_terms import _t1
from test_b59a_pricing_inputs import _payment, _t

from app.core.contracts import Designation
from app.estimating import bidrecords, outputs, partyoutputs, pricingterms, scope, scopeterms
from app.estimating.contracts import BidRole, TeamAssignment
from app.estimating.models import Bid, BidOutput, BidPrime, BidVersion
from app.estimating.outputs import Context, OutputRefused
from app.estimating.parties import JvEntry, PartnerEntry, PrimeEntry, start_parties
from app.estimating.rawdata import banner
from app.estimating.versions import new_version, start_prime_chain
from app.exports.xlsx import read_workbook

pytestmark = pytest.mark.django_db

ALPHA, BRAVO = "SAMPLE Prime Alpha", "SAMPLE Prime Bravo"
SUPPLIER = "SAMPLE Mech Supply"  # B22 _quote's bidder; quoted 10000
GMP_AMOUNTS = (
    ("gmp.cost_of_work", "100000"),
    ("gmp.general_conditions", "8000"),
    ("gmp.fee", "6000"),
    ("gmp.allowances", "2500"),
)  # gmp.contingency is left Unknown


def _bytes(row: BidOutput) -> bytes:
    return (Path(django_settings.BIDSUITE_FILES_ROOT) / row.file.path).read_bytes()


def _sheet(data: bytes, name: str) -> list[tuple[str, ...]]:
    book = load_workbook(io.BytesIO(data))
    return [tuple(str(c or "") for c in r) for r in book[name].iter_rows(values_only=True)]


def _party_bid(team: Team, role: BidRole, bid_no: str, **parties: object) -> Bid:
    """A SAMPLE subcontract or JV bid with B18a's bid team (as B60a's _sub_bid)."""
    members = (
        TeamAssignment(str(team.reviewer.pk), Designation.SECOND_REVIEWER),
        TeamAssignment(str(team.pricing.pk), Designation.PRICING_APPROVER),
        TeamAssignment(str(team.official.pk), Designation.AUTHORIZED_OFFICIAL),
        TeamAssignment(str(team.lead.pk)),
    )
    start = replace(_start(team, role, bid_no), team=members)
    return Bid.objects.get(bid_id=start_parties(start, by=str(team.estimator.pk), **parties))  # type: ignore[arg-type]


def _sub_bid(team: Team, bid_no: str) -> tuple[Bid, BidPrime, BidPrime, BidVersion]:
    """Two primes; Alpha's chain starts (version 2) and gets the scope records, then
    Bravo's chain starts (version 3)."""
    primes = [PrimeEntry(ALPHA, "SAMPLE mechanical piping"),
              PrimeEntry(BRAVO, "SAMPLE piping and insulation")]  # fmt: skip
    bid = _party_bid(team, BidRole.SUBCONTRACTOR, bid_no, primes=primes)
    alpha, bravo = (BidPrime.objects.get(bid=bid, prime_name=n) for n in (ALPHA, BRAVO))
    by = team.estimator
    a1 = start_prime_chain(bid, alpha, by=by)
    _item(bid, team, "MP-EST-0101")
    scope.assign(bid, "MP-EST-0101", "Subcontract", by=by, furnish="Sub", install="Sub",
                 test="Company", warrant="Sub")  # fmt: skip
    scopeterms.add_qualification(bid, "Q-1", "Clarification", "SAMPLE: day shift only",
                                 by=by, bid_prime_id=alpha.pk)  # fmt: skip
    scopeterms.add_qualification(bid, "Q-2", "Assumption", "SAMPLE: Bravo laydown area",
                                 by=by, bid_prime_id=bravo.pk)  # fmt: skip
    scopeterms.add_qualification(bid, "Q-3", "Assumption", "SAMPLE: hidden", by=by,
                                 disclosed=False)  # fmt: skip
    scope.add_exclusion(bid, "EX-1", "SAMPLE: pipe insulation", "SAMPLE: by others", "Owner",
                        by=by)  # fmt: skip
    _t1(bid, by, "R-FD", "SAMPLE flowdown clause")
    _quote(bid, team, "LV-001", _file(bid, "SAMPLE quote LV-001.pdf", by).pk)
    scopeterms.add_flowdown_exception(bid, "LV-001", "R-FD", "SAMPLE takes exception", by=by)
    cut = bidrecords.record_price_cut(alpha, "SAMPLE prime asks 3 % off", by=by)
    letter = _file(bid, "SAMPLE-price-cut-decision.pdf", by)
    bidrecords.decide_price_cut(cut, "Countered", str(letter.file_id), by=team.pricing,
                                basis="SAMPLE scope reduced")  # fmt: skip
    start_prime_chain(bid, bravo, by=by)
    return bid, alpha, bravo, a1


def _jv_gmp_bid(team: Team, bid_no: str) -> Bid:
    """A SAMPLE JV bid paid as a GMP: four components, contingency Unknown, one allowance."""
    jv = JvEntry("SAMPLE JV LLC", "SAMPLE Partner A", "SAMPLE Partner B", (
        PartnerEntry("SAMPLE Partner A", Decimal("60"), "SAMPLE piping", "SAMPLE 60/40"),
        PartnerEntry("SAMPLE Partner B"),  # share Unknown
    ))  # fmt: skip
    bid = _party_bid(team, BidRole.JV, bid_no, jv=jv)
    _payment(bid, "GMP")
    by = team.estimator
    for key, amount in GMP_AMOUNTS:
        pricingterms.record_term(bid, "GMP", key, by=by, value=_t(amount))
    for key, text in (("gmp.contingency_owner", "SAMPLE Owner"),
                      ("design_basis.drawing_set", "SAMPLE M-series"),
                      ("design_basis.revision", "SAMPLE Rev 2"),
                      ("design_basis.maturity", "SAMPLE 60 % CD")):  # fmt: skip
        pricingterms.record_term(bid, "GMP", key, by=by, text=text)
    allowance = scope.add_allowance(bid, "AL-1", "SAMPLE valve allowance", "SAMPLE basis",
                                    "Owner", _t("2500"), by=by)  # fmt: skip
    allowance.in_gmp = True
    allowance.save()
    scope.add_exclusion(bid, "EX-9", "SAMPLE: controls", "SAMPLE: by owner", "Owner", by=by)
    return bid


def _version_of(row: BidOutput, bid: Bid, seq: int, kind: str, prime: str = "") -> None:
    """The output records its version: row, file name and (workbooks) _bidsuite / Read Me."""
    assert (row.bid_id, row.version.seq, row.kind) == (bid.bid_id, seq, kind)
    who = f"_{prime.replace(' ', '_')}" if prime else ""
    assert (
        row.file.name
        == f"{outputs.FILE_STEM[kind][0]}_{bid.bid_no}{who}_v{seq}." + (outputs.FILE_STEM[kind][1])
    )
    data = _bytes(row)
    if outputs.FILE_STEM[kind][1] == "pdf":
        assert data.startswith(b"%PDF")
        return
    assert read_workbook(data).meta["version"] == str(seq)
    readme = dict((r[0], r[1]) for r in _sheet(data, "Read Me")[1:])
    assert readme["Bid version"].startswith(f"Version {seq} (")
    assert readme["Output"] == outputs.WORDS[kind]


def at_e22_b63b2(team: Team) -> None:
    """AT-E22 for the B63b2 outputs (called by test_at_e22_outputs_per_bid_version)."""
    by = team.estimator
    bid, alpha, bravo, a1 = _sub_bid(team, "SAMPLE-B63B2-E22-SUB")
    per_prime = ("scope-letter", "flowdown-review", "price-cut-record")
    first = {k: outputs.generate(bid, k, by=by, prime=alpha) for k in per_prime}
    for kind, row in first.items():
        _version_of(row, bid, a1.seq, kind, ALPHA)
    alpha.refresh_from_db()
    assert alpha.scope_letter_attachment_id == str(first["scope-letter"].file_id)
    assert alpha.flowdown_review_attachment_id == str(first["flowdown-review"].file_id)

    # Scope letter (7.4f F-6): assignments, Alpha's and bid-wide disclosed qualifications,
    # disclosed exclusions; no supplier name, quote number or price (5.6, 7.9c).
    letter = partyoutputs.scope_letter_html(Context(bid, a1, by, first["scope-letter"].created_at,
                                                    banner(bid), alpha))  # fmt: skip
    assert 'id="version">Version 2 (Initial)' in letter and ALPHA in letter
    assert "MP-EST-0101" in letter and "SAMPLE: day shift only" in letter
    assert "SAMPLE: pipe insulation" in letter
    for absent in ("Bravo laydown", "SAMPLE: hidden", SUPPLIER, "10000", "LV-001"):
        assert absent not in letter
    review = _sheet(_bytes(first["flowdown-review"]), "Flowdown Review")
    assert next(r for r in review if r[0] == "R-FD")[8] == "LV-001: SAMPLE takes exception"
    cuts = partyoutputs.price_cut_html(Context(bid, a1, by, first["price-cut-record"].created_at,
                                               banner(bid), alpha))  # fmt: skip
    assert "SAMPLE prime asks 3 % off" in cuts and "Countered" in cuts
    assert "(Pricing Approver)" in cuts and "SAMPLE scope reduced" in cuts

    # A new version of Alpha's chain: new outputs record it; Bravo's chain is its own.
    a2 = new_version(bid, "BAFO", by=by, detail="SAMPLE Alpha BAFO", prime=alpha).version
    second = outputs.generate(bid, "scope-letter", by=by, prime=alpha)
    _version_of(second, bid, a2.seq, "scope-letter", ALPHA)
    assert not BidOutput.objects.get(pk=first["scope-letter"].pk).file.superseded
    other = outputs.generate(bid, "scope-letter", by=by, prime=bravo)
    _version_of(other, bid, 3, "scope-letter", BRAVO)  # Bravo's chain started at version 3
    assert other.version.bid_prime_id == bravo.pk

    # JV split record and GMP breakdown, each for the bid's latest version.
    jv = _jv_gmp_bid(team, "SAMPLE-B63B2-E22-JV")
    split = outputs.generate(jv, "jv-split", by=by)
    gmp = outputs.generate(jv, "gmp-breakdown", by=by)
    _version_of(split, jv, 1, "jv-split")
    _version_of(gmp, jv, 1, "gmp-breakdown")
    html = partyoutputs.jv_split_html(Context(jv, split.version, by, split.created_at, ""))
    assert "SAMPLE JV LLC" in html and "60 %" in html
    assert "Unknown – 60 % known + 1 Unknown" in html  # an Unknown share is never 0
    rows = {r[0]: r for r in _sheet(_bytes(gmp), "GMP Breakdown")[1:]}
    assert rows["Cost of work"][1] == "100000.00" and rows["Contingency"][1] == "Unknown"
    assert rows["GMP total"][1] == "Unknown – 116500.00 known + 1 Unknown"
    assert rows["Contingency owner"][1] == "SAMPLE Owner"
    assert rows["Design basis revision"][1] == "SAMPLE Rev 2"
    assert rows["Allowances reconciled to the GMP breakdown"][1] == "Yes"
    assert rows["Hold"][1] == "GMP component Contingency Unknown"
    assert _sheet(_bytes(gmp), "Allowances")[1][4:7] == ("2500.00", "Owner", "Yes")
    assert _sheet(_bytes(gmp), "Exclusions")[1][0] == "EX-9"
    v2 = new_version(jv, "NegotiatedRevision", by=by, detail="SAMPLE GMP revision").version
    again = outputs.generate(jv, "gmp-breakdown", by=by)
    _version_of(again, jv, v2.seq, "gmp-breakdown")
    assert BidOutput.objects.filter(bid=jv).count() == 3


def test_b63b2_refusals(team: Team, settings: SettingsWrapper, tmp_path: Path) -> None:
    """Per-prime outputs need a prime of the bid with a chain; JV and GMP outputs need a
    JV / GMP bid; a scope letter carrying a supplier's name is refused (5.6, 7.9c)."""
    settings.BIDSUITE_FILES_ROOT = str(tmp_path)
    by = team.estimator
    bid, alpha, bravo, _ = _sub_bid(team, "SAMPLE-B63B2-REF")
    with pytest.raises(OutputRefused, match="Choose one of this bid's primes"):
        outputs.generate(bid, "scope-letter", by=by)
    with pytest.raises(OutputRefused, match="not a prime"):
        outputs.generate(bid, "release-record", by=by, prime=alpha)
    with pytest.raises(OutputRefused, match="JV bids only"):
        outputs.generate(bid, "jv-split", by=by)
    with pytest.raises(OutputRefused, match="is GMP"):
        outputs.generate(bid, "gmp-breakdown", by=by)
    other, other_alpha, _, _ = _sub_bid(team, "SAMPLE-B63B2-REF2")
    with pytest.raises(OutputRefused, match="Choose one of this bid's primes"):
        outputs.generate(bid, "flowdown-review", by=by, prime=other_alpha)
    fresh = _party_bid(team, BidRole.SUBCONTRACTOR, "SAMPLE-B63B2-REF3",
                       primes=[PrimeEntry(ALPHA, "SAMPLE scope")])  # fmt: skip
    with pytest.raises(OutputRefused, match="no version chain"):
        outputs.generate(fresh, "scope-letter", by=by, prime=BidPrime.objects.get(bid=fresh))
    scope.add_exclusion(bid, "EX-2", f"SAMPLE valves by {SUPPLIER}", "SAMPLE", "Owner", by=by)
    with pytest.raises(OutputRefused, match="another supplier's name"):
        outputs.generate(bid, "scope-letter", by=by, prime=alpha)
    assert not BidOutput.objects.filter(bid=bid).exists()


def test_b63b2_outputs_page(team: Team, settings: SettingsWrapper, tmp_path: Path) -> None:
    """The Outputs page asks for a prime for per-prime outputs and lists the JV and GMP
    outputs under "Not applicable to this bid" on a subcontract bid (11.2a)."""
    settings.BIDSUITE_FILES_ROOT = str(tmp_path)
    bid, alpha, _, a1 = _sub_bid(team, "SAMPLE-B63B2-PAGE")
    client = _client(team.estimator, team.estimator_secret)
    url = f"/bids/{bid.bid_id}/outputs/"
    body = client.get(url).content.decode()
    assert 'id="prime-scope-letter"' in body and ALPHA in body
    assert 'id="not-applicable"' in body and "JV split record – Not a JV bid" in body
    assert 'id="generate-gmp-breakdown"' not in body
    page = client.post(url, {"kind": "price-cut-record", "prime": str(alpha.pk)})
    assert page.status_code == 200 and 'id="made"' in page.content.decode()
    made = BidOutput.objects.get(bid=bid)
    assert (made.kind, made.version_id) == ("price-cut-record", a1.pk)
    assert client.post(url, {"kind": "scope-letter"}).status_code == 400
