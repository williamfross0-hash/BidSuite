"""10.0 connector registry services (B27b): add, test, enable, disable, default, remove,
Rotate AI key with a test call (10.1), and the CUI/ITAR mark with its written basis and a
Compliance Officer confirmation (Enclave profile only).

Every change runs inside audit_context, so each changed field is a change_log row (the 10.0
connector change log, B12a signals), and writes one audit event naming the action.
A connector is never deleted: ai_call_log rows point to it (remove marks it removed).
"""

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import TYPE_CHECKING

from django.db import transaction
from django.utils import timezone

from app.ai import keys
from app.ai.clients import BaseUrlRefused, check_base_url
from app.ai.contracts import DataLocation, OutputMode, ProviderClient, Service, TaskFailed
from app.ai.models import AiConnector
from app.ai.transport import ProviderError
from app.config.signin import SecurityProfile
from app.core.access import DbRoleTable, is_administrator, person_id
from app.core.audit import audit_context, record_event
from app.core.contracts import Designation, NotPermitted
from app.core.models import AuditKind, Outcome
from app.core.signin import policy

if TYPE_CHECKING:
    from app.core.models import User

# 10.0 Services table, "Structured output (default mode)".
DEFAULT_OUTPUT_MODE: Mapping[Service, OutputMode] = {
    Service.OPENAI: OutputMode.SCHEMA,
    Service.AZURE_OPENAI: OutputMode.SCHEMA,
    Service.ANTHROPIC: OutputMode.SCHEMA,
    Service.GEMINI: OutputMode.JSON,
    Service.GROQ: OutputMode.JSON,
    Service.META: OutputMode.PROMPT,
    Service.HUGGING_FACE: OutputMode.PROMPT,
    Service.LM_STUDIO: OutputMode.SCHEMA,
    Service.OLLAMA: OutputMode.SCHEMA,
    Service.OTHER: OutputMode.PROMPT,
}
# 10.0 "Key ... optional for local servers". TODO(design): "Other OpenAI-compatible" may be
# local or cloud; its key is optional too (B27b plan).
KEY_OPTIONAL = frozenset({Service.LM_STUDIO, Service.OLLAMA, Service.OTHER})

# TODO(design): 10.0 "Test connection" names no request: one fixed SAMPLE chat message.
# Test calls are not ai_call_log rows and count against no budget (B27b Q6).
TEST_SYSTEM = "BidSuite Test connection. SAMPLE request; no company data."
TEST_MESSAGES = [{"role": "user", "content": "Reply with the word OK."}]


class RegistryRefused(Exception):
    """A connector change was refused; the message says why."""


def _admin(by: User) -> str:
    if not is_administrator(by):
        raise NotPermitted("Only an Administrator changes AI connectors (10.0).")
    return person_id(by)


@contextmanager
def _change(person: str, action: str, row: AiConnector, reason: str = "") -> Iterator[None]:
    with transaction.atomic(), audit_context(person=person, reason=reason or action):
        yield
        record_event(
            AuditKind.ADMIN_ACTION,
            f"AI connector {action}: {row.name}",
            person=person,
            detail={"connector": row.pk, "action": action},
        )


def _live(row: AiConnector) -> None:
    if row.removed_at is not None:
        raise RegistryRefused(f"Connector {row.name} was removed.")


def add(
    by: User,
    *,
    name: str,
    service: Service,
    model: str,
    data_location: DataLocation,
    base_url: str = "",
    key: str = "",
    key_header: str = "",
    output_mode: OutputMode | None = None,
    image_input: bool = False,
    data_location_text: str = "",
    monthly_token_budget: int | None = None,
) -> AiConnector:
    """Add a connector, disabled and not the default until an Administrator enables it.
    The model is typed exactly as the provider lists it (Not verified until a test)."""
    person = _admin(by)
    if not name.strip() or not model.strip():
        raise RegistryRefused("A connector needs a name and a model (10.0).")
    if AiConnector.objects.filter(name=name.strip()).exists():  # B145, BS-048
        raise RegistryRefused("That name is already used, also by a removed connector: choose"
                              " another.")  # fmt: skip
    if not key and service not in KEY_OPTIONAL:
        raise RegistryRefused(f"{service.value} needs a key (10.0).")
    try:
        check_base_url(service, base_url.strip())  # B65: localhost refused (10.0, AT-AI4)
    except BaseUrlRefused as refused:
        raise RegistryRefused(str(refused)) from None
    row = AiConnector(
        name=name.strip(),
        service=service.value,
        model=model.strip(),
        base_url=base_url.strip(),
        key_header=key_header.strip(),
        output_mode=(output_mode or DEFAULT_OUTPUT_MODE[service]).value,
        image_input=image_input,
        data_location=data_location.value,
        data_location_text=data_location_text,
        monthly_token_budget=monthly_token_budget,
    )
    with _change(person, "added", row):
        row.save()
        if key:
            keys.store_key(row, key)
    return row


def _test(
    person: str, row: AiConnector, clients: Mapping[Service, ProviderClient], timeout_s: int
) -> bool:
    """One test call, then its result; row.test_failure says why it failed. The call runs
    outside any transaction here: the worker makes it and reads the committed row (B142)."""
    try:
        clients[Service(row.service)].chat(
            row.as_connector(), TEST_SYSTEM, TEST_MESSAGES, timeout_s
        )
        ok, error = True, ""
    except Exception as failure:  # noqa: BLE001 (any failure is a failed test)
        ok, error = False, type(failure).__name__
        # BS-089: these two name no secret (transport.py, relay.py); any other: class only.
        row.test_failure = (
            str(failure) if isinstance(failure, (ProviderError, TaskFailed)) else error
        )
    row.last_test_at, row.last_test_ok = timezone.now(), ok
    with transaction.atomic(), audit_context(person=person, reason="Test connection"):
        row.save(update_fields=["last_test_at", "last_test_ok"])
        record_event(
            AuditKind.ADMIN_ACTION,
            f"AI connector Test connection {'succeeded' if ok else 'failed'}: {row.name}",
            person=person,
            outcome=Outcome.ALLOWED if ok else Outcome.REFUSED,
            detail={"connector": row.pk, "error": error},
        )
    return ok


def test_connection(
    by: User, row: AiConnector, clients: Mapping[Service, ProviderClient], timeout_s: int
) -> bool:
    """Test connection (10.0): one SAMPLE call through the connector's provider client."""
    person = _admin(by)
    _live(row)
    return _test(person, row, clients, timeout_s)


def enable(by: User, row: AiConnector) -> None:
    person = _admin(by)
    _live(row)
    with _change(person, "enabled", row):
        row.enabled = True
        row.save(update_fields=["enabled"])


def disable(by: User, row: AiConnector) -> None:
    """Disabling the default connector leaves the install with no default (10.0)."""
    person = _admin(by)
    with _change(person, "disabled", row):
        row.enabled, row.is_default = False, False
        row.save(update_fields=["enabled", "is_default"])


def make_default(by: User, row: AiConnector) -> None:
    """One enabled connector is the install's default (10.0)."""
    person = _admin(by)
    _live(row)
    if not row.enabled:
        raise RegistryRefused("Only an enabled connector can be the default (10.0).")
    with _change(person, "made the default", row):
        for old in AiConnector.objects.filter(is_default=True).exclude(pk=row.pk):
            old.is_default = False
            old.save(update_fields=["is_default"])
        row.is_default = True
        row.save(update_fields=["is_default"])


def remove(by: User, row: AiConnector) -> None:
    """Remove: disabled, not the default, marked removed; kept for ai_call_log."""
    person = _admin(by)
    _live(row)
    with _change(person, "removed", row):
        row.enabled, row.is_default, row.removed_at = False, False, timezone.now()
        row.save(update_fields=["enabled", "is_default", "removed_at"])


def rotate_key(
    by: User,
    row: AiConnector,
    key: str,
    clients: Mapping[Service, ProviderClient],
    timeout_s: int,
) -> bool:
    """Rotate AI key (10.1): replace the key and run a test call; returns the test result.
    The new key is saved before the test, so it stays when the test fails.
    TODO(design): the host command "bidsuite rotate-ai-key --connector <name>" needs the
    provider clients (B65) and a person for the change log; not built here."""
    person = _admin(by)
    _live(row)
    if not key and Service(row.service) not in KEY_OPTIONAL:
        raise RegistryRefused(f"{row.service} needs a key (10.0).")
    with _change(person, "key rotated", row):
        keys.store_key(row, key)
    return _test(person, row, clients, timeout_s)


def _enclave() -> None:
    if policy().profile is not SecurityProfile.ENCLAVE:
        raise RegistryRefused("The CUI/ITAR mark exists on the Enclave profile only (10.0).")


def set_mark_basis(by: User, row: AiConnector, basis: str) -> None:
    """Enter the written basis for the CUI/ITAR mark (10.0). A new basis needs a new
    Compliance Officer confirmation, so the mark is off until confirm_mark.
    TODO(design): 10.0 does not say who enters the basis: an Administrator (B27b Q7)."""
    person = _admin(by)
    _enclave()
    _live(row)
    if not basis.strip():
        raise RegistryRefused("The CUI/ITAR mark needs a written basis (10.0).")
    with _change(person, "CUI/ITAR basis entered", row):
        row.cui_basis, row.cui_itar_mark = basis.strip(), False
        row.cui_confirmed_by, row.cui_confirmed_at = None, None
        row.save(
            update_fields=["cui_basis", "cui_itar_mark", "cui_confirmed_by", "cui_confirmed_at"]
        )


def confirm_mark(by: User, row: AiConnector) -> None:
    """A person with the Compliance Officer designation confirms the basis; the mark is set.
    The program records the statement; it cannot verify that a service is compliant."""
    _enclave()
    _live(row)
    person = person_id(by)
    if not DbRoleTable().holds(person, Designation.COMPLIANCE_OFFICER.value):
        raise NotPermitted("Only a Compliance Officer confirms the CUI/ITAR mark (10.0).")
    if not row.cui_basis:
        raise RegistryRefused("Enter the written basis before the confirmation (10.0).")
    with _change(person, "CUI/ITAR mark confirmed", row):
        row.cui_itar_mark, row.cui_confirmed_by, row.cui_confirmed_at = True, by, timezone.now()
        row.save(update_fields=["cui_itar_mark", "cui_confirmed_by", "cui_confirmed_at"])


def remove_mark(by: User, row: AiConnector, reason: str = "") -> None:
    """Remove the mark: AI is then blocked on CUI and export-controlled bids that use this
    connector until another marked connector is chosen (10.0; the gateway's B09 check)."""
    person = _admin(by)
    _enclave()
    with _change(person, "CUI/ITAR mark removed", row, reason.strip()):
        row.cui_itar_mark, row.cui_confirmed_by, row.cui_confirmed_at = False, None, None
        row.save(update_fields=["cui_itar_mark", "cui_confirmed_by", "cui_confirmed_at"])
