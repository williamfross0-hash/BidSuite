"""Frozen contracts for app.ai (design Section 10: 10.0, 10.1, 10.2a, 10.3, 10.5).

Written by block B27a, the module's first block. Typed enums, dataclasses, Protocols and
signatures only, no logic. Later blocks import them and never change them (CLAUDE.md 4).

The first part is the 10.1 code as the design shows it. 10.1 says InfoCategory (5.5),
Citation and AiInput (10.3), Connector (10.0), Bid and User "are defined in their own
modules' contracts": InfoCategory is B09's InformationCategory, Bid and User are the
estimating and core models; no module defined Citation, AiInput or Connector, so they are
defined here (B27 plan Q1). The rest are the seams the gateway calls: the 10.2a template
and its shared test harness (B28 implements the harness), the data-gate source, the G-9
redaction lookup, the budget guard (B27b implements it), the key store and the per-task
post-processor (10.4 2-3).
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Generic, Protocol, TypeVar

from pydantic import BaseModel

from app.rules.categories import InformationCategory
from app.rules.contracts import Marker
from app.rules.datagate import BidDataState, DataApprovalRecord, InstallAiPolicy

if TYPE_CHECKING:
    from app.core.models import User
    from app.estimating.models import Bid

T = TypeVar("T", bound=BaseModel)

# 10.1 InfoCategory (5.5) is B09's InformationCategory.
InfoCategory = InformationCategory

# TODO(design): 10.1 "max_category: highest information category": 5.5 lists the
# categories without an order. Read in 5.5's order (B27 plan Q6); None = the task may
# receive no categorised input.
CATEGORY_ORDER: tuple[InformationCategory, ...] = (
    InformationCategory.PROPRIETARY_QUOTES,
    InformationCategory.FCI,
    InformationCategory.CUI,
    InformationCategory.EXPORT_CONTROLLED,
)


# ---- 10.0 connectors ----
class Service(StrEnum):
    """The ten connector types (10.0)."""

    OPENAI = "OpenAI"
    AZURE_OPENAI = "Azure OpenAI"
    ANTHROPIC = "Anthropic Claude"
    GEMINI = "Google Gemini"
    GROQ = "Groq"
    META = "Meta"
    HUGGING_FACE = "Hugging Face"
    LM_STUDIO = "LM Studio"
    OLLAMA = "Ollama"
    OTHER = "Other OpenAI-compatible"


# 10.0 "Base URL ... required for LM Studio, Ollama and Other OpenAI-compatible".
BASE_URL_REQUIRED: frozenset[Service] = frozenset(
    {Service.LM_STUDIO, Service.OLLAMA, Service.OTHER}
)


class OutputMode(StrEnum):
    """10.0 Structured output mode."""

    SCHEMA = "schema"
    JSON = "json"
    PROMPT = "prompt"


class DataLocation(StrEnum):
    """10.0 Where data goes."""

    CLOUD = "Cloud"
    ON_PREMISES = "On premises"


@dataclass(frozen=True)
class Connector:
    """One configured route to one AI service and model (10.0). Carries no key: the key
    is write-only and read through KeyStore by the provider client only. Satisfies
    app.rules.datagate.ConnectorView."""

    connector_id: str
    name: str
    service: Service
    model: str  # typed exactly as the provider lists it; Not verified until Test connection
    base_url: str
    key_header: str  # "" = Authorization: Bearer
    output_mode: OutputMode
    image_input: bool
    data_location: DataLocation
    data_location_text: str
    cui_itar_mark: bool
    monthly_token_budget: int | None
    enabled: bool
    default: bool


# ---- 10.3 inputs ----
@dataclass(frozen=True)
class Citation:
    """Where a value came from: document ID, revision and page (10.2a, 10.3), or a record."""

    document_id: str
    revision: str = ""
    page: int | None = None
    record: str = ""


@dataclass(frozen=True)
class AiInput:
    """What one call carries (10.3). Every value goes into a named template slot (10.2a).

    categories: the 5.5 categories of everything in the slots and images.
    redacted_file_ids: files sent that were redacted (4D.5 G-9).
    supplier / quote_suppliers: the supplier the request is about and the suppliers whose
    quotes it carries (10.3, 5.5).
    """

    slots: Mapping[str, object] = field(default_factory=dict)
    images: tuple[bytes, ...] = ()
    categories: frozenset[InformationCategory] = frozenset()
    file_ids: tuple[str, ...] = ()
    redacted_file_ids: tuple[str, ...] = ()
    supplier: str | None = None
    quote_suppliers: tuple[str, ...] = ()


# ---- 10.1 gateway contract (as the design shows it) ----
@dataclass(frozen=True)
class AiTask:
    task_id: str  # e.g. "EST-05"
    template_id: str  # versioned in-code template (10.2a)
    system_prompt_id: str  # versioned prompt asset (10.2, Appendix C)
    schema: type[BaseModel]  # JSON schema the response must match (10.4)
    allows_web_search: bool
    max_category: InfoCategory | None  # highest information category the task may receive
    needs_bid: bool = True  # False only for CHAT-02, and CHAT-01 when not linked to a bid
    needs_images: bool = False


@dataclass(frozen=True)
class Usage:
    input_tokens: int | None  # None when the service does not report it
    output_tokens: int | None
    estimated: bool = False  # True when counted from the pre-run estimate (10.5)


@dataclass(frozen=True)
class ProviderResult:
    text: str  # JSON text from complete(), plain text from chat()
    usage: Usage
    model: str  # model name the service reports, else the configured one
    response_id: str | None = None  # the service's request or response ID, if any


@dataclass(frozen=True)
class AiProposal(Generic[T]):  # noqa: UP046 (as the 10.1 code shows it)
    payload: T
    citations: list[Citation]
    connector_id: str
    model: str
    template_version: str
    request_hash: str
    usage: Usage
    call_log_id: int
    marker: Marker = Marker.NOT_VERIFIED  # until a person accepts each row
    missing_inputs: list[str] = field(default_factory=list)


class DataGateError(Exception):
    """The data-handling gate (5.5) refused the call; the message names the rule."""


class BudgetExceeded(Exception):
    """A monthly, project or connector budget is used up (10.5)."""


class TaskFailed(Exception):
    """The response failed the task's schema after the one retry (10.4 1); nothing written."""


class MissingGateInputs(Exception):
    """A template slot that is a gate input is Unknown (10.2a): the call stops and the
    Missing Inputs entry is raised for each name in .slots."""

    def __init__(self, slots: tuple[str, ...]) -> None:
        self.slots = slots
        super().__init__("Unknown gate input: " + ", ".join(slots))


class ProviderClient(Protocol):
    def complete(
        self,
        connector: Connector,
        system: str,
        user_text: str,
        images: list[bytes],
        schema_name: str,
        schema: dict[str, object],
        timeout_s: int,
    ) -> ProviderResult: ...

    def chat(
        self, connector: Connector, system: str, messages: list[dict[str, str]], timeout_s: int
    ) -> ProviderResult: ...


class AiGateway(Protocol):
    def run(
        self,
        task: AiTask,
        bid: Bid | None,
        ai_input: AiInput,
        user: User,
        connector: Connector | None = None,
    ) -> AiProposal[BaseModel]:
        """Runs in the background worker.

        bid may be None only when task.needs_bid is False; otherwise DataGateError.
        Raises DataGateError (most restrictive of install policy, bid record and AI connector
        wins; 5.5) when the bid has no data-approval record, an input exceeds
        task.max_category, the install-time policy forbids it, or the connector lacks the
        CUI/ITAR mark the bid's category needs.
        Raises BudgetExceeded before the call when a budget is used up.
        Logs the call (ai_call_log, bid nullable), validates the response against
        task.schema, recomputes all arithmetic and counts usage against the budgets."""
        ...


# ---- 10.2a dynamic prompt templates and the shared template test harness ----
# A slot with no value is filled with this (10.2a, 4D.7); never dropped, guessed or 0.
UNKNOWN_SLOT: Mapping[str, object] = {"value": None, "marker": "Unknown"}


@dataclass(frozen=True)
class SlotSpec:
    """One named slot: what it is and where it came from (10.2a "Labelled context")."""

    name: str
    label: str
    source: str


@dataclass(frozen=True)
class RenderedPrompt:
    system: str
    user_text: str


class PromptTemplate(Protocol):
    """One in-code template per task ID, versioned and reviewed like code (10.2a)."""

    @property
    def template_id(self) -> str: ...
    @property
    def version(self) -> str: ...
    @property
    def slots(self) -> tuple[SlotSpec, ...]: ...
    @property
    def gate_slots(self) -> frozenset[str]: ...
    @property
    def rules(self) -> tuple[str, ...]: ...

    def render(self, filled: Mapping[str, str]) -> RenderedPrompt:
        """filled: every slot name to its JSON text (UNKNOWN_SLOT when it had no value)."""
        ...


class TemplateHarness(Protocol):
    """The shared template test harness (10.2a "Testing"; implemented by B28): fills the
    template from synthetic fixtures and returns every problem (a slot left unfilled, a
    required rule missing); an empty list passes."""

    def check(
        self,
        template: PromptTemplate,
        fixtures: Mapping[str, object],
        required_rules: tuple[str, ...],
    ) -> list[str]: ...


# ---- seams the gateway calls ----
class DataGateSource(Protocol):
    """Where the gateway reads the 5.5 inputs for a bid (B09 types)."""

    def policy(self) -> InstallAiPolicy: ...
    def state(self, bid: Bid) -> BidDataState | None: ...
    def record(self, bid: Bid) -> DataApprovalRecord | None: ...


@dataclass(frozen=True)
class RedactionAuthorization:
    """4D.4 G redaction_authorized, authorizer, scope (Step 0 gate, 4D.5 G-9)."""

    authorized: bool
    authorizer: str  # person ID
    scope: str


class RedactionLookup(Protocol):
    def authorization(self, bid: Bid) -> RedactionAuthorization | None: ...


class BudgetGuard(Protocol):
    """10.5 budgets (implemented by B27b). check() raises BudgetExceeded when a budget the
    call counts against is used up; warnings() lists the budgets at or above the warning
    level (PD-16) for the person who starts a task."""

    def check(self, bid: Bid | None, connector: Connector, estimate_tokens: int) -> None: ...
    def warnings(self, bid: Bid | None, connector: Connector) -> list[str]: ...


class KeyStore(Protocol):
    """10.1 key storage: the clear key, for the provider client inside the worker only."""

    def reveal(self, connector_id: str) -> str | None: ...


class PostProcessor(Protocol):
    """Per task (10.4 2-3): recomputes extensions and totals and marks uncited numbers Not
    verified on a validated payload."""

    def __call__(self, payload: BaseModel, /) -> BaseModel: ...
