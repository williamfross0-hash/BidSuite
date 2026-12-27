"""B65: connectors through the B27a gateway with the real provider clients and a fake network
(design 10.0, 5.5). AT-AI2 CUI/ITAR mark and approval staleness; AT-AI6 default and per-bid
connector. Every value is SAMPLE."""

from dataclasses import dataclass, replace
from datetime import date

import pytest
from django.test import override_settings
from test_b18a_steps import Team, _bid
from test_b18a_steps import team as team  # noqa: F401 (fixture)
from test_b27a_gateway import ALL, TASK, TICKS, Answer, Gate, Template
from test_b27b_registry import NEW_KEY, _logged
from test_b27b_registry import key_file as key_file  # noqa: F401 (fixture)
from test_b65_clients import PNG, PNG_URL, FakeNet

from app.ai import registry
from app.ai.clients import provider_clients
from app.ai.contracts import AiInput, AiTask, DataGateError, DataLocation, Service
from app.ai.gateway import Gateway
from app.ai.models import AiCallLog, AiConnector
from app.config.signin import SecurityProfile
from app.core.access import DbRoleTable
from app.core.models import AuditEvent
from app.core.signin import policy
from app.estimating.models import Bid
from app.rules.categories import InformationCategory
from app.rules.datagate import BidDataState, DataApprovalRecord, InstallAiPolicy

pytestmark = pytest.mark.django_db
CUI = InformationCategory.CUI
ANSWER = '{"quantity": "12"}'
# A SAMPLE task that may receive export-controlled input, and a SAMPLE TKO task with images.
CUI_TASK = AiTask("EST-98", "TPL-SAMPLE", "SP-SAMPLE", Answer, False, CUI)
TKO_TASK = AiTask(
    "TKO-01", "TPL-SAMPLE", "SP-SAMPLE", Answer, False, InformationCategory.FCI,
    needs_images=True,
)  # fmt: skip


@dataclass
class DbGate:
    """SAMPLE 5.5 inputs read from the connector rows: the bid's connector now (row) and the
    connector the data approval was given for (approved_row)."""

    categories: frozenset[InformationCategory]
    approver: str
    row: int
    approved_row: int

    def policy(self) -> InstallAiPolicy:
        return InstallAiPolicy(ALL)

    def _state(self, pk: int) -> BidDataState:
        view = AiConnector.objects.get(pk=pk).as_connector()
        return BidDataState(self.categories, TICKS, view)

    def state(self, bid: Bid) -> BidDataState:
        return self._state(self.row)

    def record(self, bid: Bid) -> DataApprovalRecord:
        return DataApprovalRecord.approve(
            self._state(self.approved_row), ticked_by=self.approver, approver=self.approver,
            on=date.today(),
        )  # fmt: skip


def _local(team: Team, name: str, *, image_input: bool = False) -> AiConnector:
    row = registry.add(
        team.admin, name=name, service=Service.LM_STUDIO, model="sample-model",
        data_location=DataLocation.ON_PREMISES, base_url="http://sample-gpu:1234/v1",
        image_input=image_input,
    )  # fmt: skip
    registry.enable(team.admin, row)
    return row


def _gateway(net: FakeNet, gate: object) -> Gateway:
    return Gateway(
        clients=provider_clients(net),
        templates={"TPL-SAMPLE": Template()},
        authority=DbRoleTable(),
        timeout_s=30,
        gate=gate,  # type: ignore[arg-type]
        require_start=False,  # B28b: tests of the gateway itself
    )


def test_at_ai2_cui_itar_mark_and_staleness(team: Team) -> None:
    """AT-AI2: a CUI bid cannot use an unmarked connector; removing a mark blocks AI on such
    bids; changing the bid's connector makes the data approval stale; the Standard profile
    shows no mark."""
    bid = _bid(team, "SAMPLE-B65-1")
    cui = AiInput(slots={"scope": "SAMPLE"}, categories=frozenset({CUI}))
    officer = str(team.compliance.pk)
    with override_settings(BIDSUITE_SIGNIN=replace(policy(), profile=SecurityProfile.ENCLAVE)):
        first = _local(team, "SAMPLE enclave A")
        net = FakeNet(content=ANSWER)
        gateway = _gateway(net, DbGate(frozenset({CUI}), officer, first.pk, first.pk))

        def run() -> None:
            first.refresh_from_db()
            gateway.run(CUI_TASK, bid, cui, team.estimator, first.as_connector())

        with pytest.raises(DataGateError, match="CUI/ITAR mark"):
            run()
        assert net.sent == []
        registry.set_mark_basis(team.admin, first, "SAMPLE: local server inside the boundary")
        registry.confirm_mark(team.compliance, first)
        run()
        assert len(net.sent) == 1 and net.sent[0].url.startswith("http://sample-gpu:1234/")
        registry.remove_mark(team.admin, first, "SAMPLE basis withdrawn")
        with pytest.raises(DataGateError, match="CUI/ITAR mark"):
            run()
        assert len(net.sent) == 1

        # The bid's connector changes to another marked one: the approval is stale.
        second = _local(team, "SAMPLE enclave B")
        registry.set_mark_basis(team.admin, second, "SAMPLE: second local server")
        registry.confirm_mark(team.compliance, second)
        stale = _gateway(net, DbGate(frozenset({CUI}), officer, second.pk, first.pk))
        second.refresh_from_db()
        with pytest.raises(DataGateError, match="changed since the data approval"):
            stale.run(CUI_TASK, bid, cui, team.estimator, second.as_connector())
        fresh = _gateway(net, DbGate(frozenset({CUI}), officer, second.pk, second.pk))
        fresh.run(CUI_TASK, bid, cui, team.estimator, second.as_connector())
        assert len(net.sent) == 2

    # Standard profile: the mark does not exist.
    with pytest.raises(registry.RegistryRefused, match="Enclave profile only"):
        registry.set_mark_basis(team.admin, first, "SAMPLE basis")
    with pytest.raises(registry.RegistryRefused, match="Enclave profile only"):
        registry.confirm_mark(team.compliance, first)


def test_at_ai6_default_and_per_bid_connector(team: Team, key_file: None) -> None:
    """AT-AI6: a bid with no connector chosen uses the default; a TKO task refuses a connector
    marked No for image input; every connector change is in the connector change log."""
    bid = _bid(team, "SAMPLE-B65-2")
    plain = AiInput(slots={"scope": "SAMPLE"})
    first = _local(team, "SAMPLE default", image_input=False)
    second = registry.add(
        team.admin, name="SAMPLE Groq", service=Service.GROQ, model="sample-vision-model",
        data_location=DataLocation.CLOUD, key=NEW_KEY, image_input=True,
    )  # fmt: skip
    registry.enable(team.admin, second)
    registry.make_default(team.admin, first)
    net = FakeNet(content=ANSWER)
    gateway = _gateway(net, Gate(frozenset(), str(team.compliance.pk), first.as_connector()))

    # No connector chosen: the default.
    proposal = gateway.run(TASK, bid, plain, team.estimator)
    assert proposal.connector_id == str(first.pk)
    assert net.sent[-1].url == "http://sample-gpu:1234/v1/chat/completions"
    assert AiCallLog.objects.get(pk=proposal.call_log_id).connector_id == first.pk
    # A chosen connector is used instead of the default.
    second.refresh_from_db()
    chosen = gateway.run(TASK, bid, plain, team.estimator, second.as_connector())
    assert chosen.connector_id == str(second.pk)
    assert net.sent[-1].url == "https://api.groq.com/openai/v1/chat/completions"
    assert net.sent[-1].headers == {"Authorization": f"Bearer {NEW_KEY}"}

    # A TKO task sends page images: refused on a connector marked No for image input.
    pages = AiInput(slots={"scope": "SAMPLE"}, images=(PNG,))
    sent = len(net.sent)
    with pytest.raises(DataGateError, match="does not accept image input"):
        gateway.run(TKO_TASK, bid, pages, team.estimator)
    assert len(net.sent) == sent
    gateway.run(TKO_TASK, bid, pages, team.estimator, second.as_connector())
    image = net.sent[-1].body["messages"][1]["content"][1]  # type: ignore[index]
    assert image == {"type": "image_url", "image_url": {"url": PNG_URL}}

    # Every connector change is in the connector change log.
    changes = (
        (lambda: registry.make_default(team.admin, second), "made the default"),
        (lambda: registry.rotate_key(team.admin, second, NEW_KEY + "2", provider_clients(net), 30),
         "key rotated"),
        (lambda: registry.disable(team.admin, first), "disabled"),
        (lambda: registry.remove(team.admin, first), "removed"),
    )  # fmt: skip
    for change, action in changes:
        row = second if "default" in action or "key" in action else first
        before = _logged(row)
        change()
        assert _logged(row) > before, action
        done = AuditEvent.objects.filter(detail__connector=row.pk, detail__action__isnull=False)
        # B142: a new key is saved and logged first, then its test is logged.
        assert done.order_by("-event_id")[0].detail["action"] == action, action
    second.refresh_from_db()
    assert second.is_default and second.last_test_ok is True
    first.refresh_from_db()
    assert first.removed_at is not None and not first.enabled
