"""AI connector and call-log records (design 10.0, 10.1 key storage, 10.5 ai_call_log)."""

from contextvars import ContextVar
from typing import Any

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from app.ai.contracts import (
    BASE_URL_REQUIRED,
    Connector,
    DataLocation,
    OutputMode,
    Service,
)

# B28b (7.8): the AiTaskStart pk the current call runs under; set by tasks.start_task.
CURRENT_START: ContextVar[int | None] = ContextVar("ai_current_start", default=None)


def _choices(enum: type[Service] | type[OutputMode] | type[DataLocation]) -> list[tuple[str, str]]:
    return [(m.value, m.value) for m in enum]


class AiConnector(models.Model):
    """One connector (10.0 field table). key_ciphertext is the 10.1 encrypted key (Fernet,
    app.ai.keys); the clear key is never stored. key_last4 is what Administrators see.

    TODO(design): 10.1 "stored in the settings table": kept on the connector row (B27 Q4).
    """

    name = models.TextField(unique=True)
    service = models.TextField(choices=_choices(Service))
    model = models.TextField()
    base_url = models.TextField(blank=True, default="")
    key_header = models.TextField(blank=True, default="")
    key_ciphertext = models.TextField(blank=True, default="")
    key_last4 = models.CharField(max_length=4, blank=True, default="")
    output_mode = models.TextField(choices=_choices(OutputMode))
    image_input = models.BooleanField()
    data_location = models.TextField(choices=_choices(DataLocation))
    data_location_text = models.TextField(blank=True, default="")
    cui_itar_mark = models.BooleanField(default=False)
    cui_basis = models.TextField(blank=True, default="")
    cui_confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    cui_confirmed_at = models.DateTimeField(null=True, blank=True)
    monthly_token_budget = models.PositiveBigIntegerField(null=True, blank=True)
    enabled = models.BooleanField(default=False)
    is_default = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=timezone.now)
    # B27b registry: Test connection result (10.0 "Not verified ... until a Test connection
    # succeeds") and removal. A removed connector is kept (ai_call_log points to it), never
    # deleted; it is disabled and not the default.
    last_test_at = models.DateTimeField(null=True, blank=True)
    last_test_ok = models.BooleanField(null=True, blank=True)
    test_failure: str = ""  # BS-089: why the last test call failed, for the page; not stored
    removed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "ai_connector"
        constraints = [
            models.CheckConstraint(
                condition=Q(service__in=[s.value for s in Service]), name="ai_connector_service"
            ),
            models.CheckConstraint(
                condition=Q(output_mode__in=[m.value for m in OutputMode]),
                name="ai_connector_output_mode",
            ),
            models.CheckConstraint(
                condition=Q(data_location__in=[d.value for d in DataLocation]),
                name="ai_connector_data_location",
            ),
            models.CheckConstraint(
                condition=~Q(service__in=sorted(s.value for s in BASE_URL_REQUIRED))
                | ~Q(base_url=""),
                name="ai_connector_base_url_required",
            ),
            models.CheckConstraint(
                condition=Q(cui_itar_mark=False)
                | (~Q(cui_basis="") & Q(cui_confirmed_by__isnull=False)),
                name="ai_connector_mark_needs_basis",
            ),
            models.CheckConstraint(
                condition=Q(is_default=False) | Q(enabled=True), name="ai_connector_default_enabled"
            ),
            models.UniqueConstraint(
                fields=["is_default"], condition=Q(is_default=True), name="ai_connector_one_default"
            ),
            models.CheckConstraint(
                condition=Q(removed_at__isnull=True) | Q(enabled=False),
                name="ai_connector_removed_disabled",
            ),
        ]

    def __str__(self) -> str:
        return self.name

    def as_connector(self) -> Connector:
        return Connector(
            connector_id=str(self.pk),
            name=self.name,
            service=Service(self.service),
            model=self.model,
            base_url=self.base_url,
            key_header=self.key_header,
            output_mode=OutputMode(self.output_mode),
            image_input=self.image_input,
            data_location=DataLocation(self.data_location),
            data_location_text=self.data_location_text,
            cui_itar_mark=self.cui_itar_mark,
            monthly_token_budget=self.monthly_token_budget,
            enabled=self.enabled,
            default=self.is_default,
        )


class CallOutcome(models.TextChoices):
    OK = "ok"
    SCHEMA_FAILED = "schema failed"
    PROVIDER_ERROR = "provider error"


class AiCallLogRefused(Exception):
    """ai_call_log rows are never edited or deleted."""


class AiCallLog(models.Model):
    """ai_call_log (10.5, 10.2a Recording): one row per service call, failed ones too.

    Raw documents are not copied in: input_hashes holds a SHA-256 per filled slot.
    TODO(design): outcome is a build addition so failed calls can be listed (10.4 1, 11.6).
    """

    task_id = models.TextField()
    bid = models.ForeignKey(
        "estimating.Bid", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    connector = models.ForeignKey(AiConnector, on_delete=models.PROTECT, related_name="+")
    service = models.TextField()
    model = models.TextField()
    template_id = models.TextField()
    template_version = models.TextField()
    prompt_version = models.TextField()
    input_tokens = models.PositiveBigIntegerField(null=True, blank=True)
    output_tokens = models.PositiveBigIntegerField(null=True, blank=True)
    estimated = models.BooleanField(default=False)
    input_hashes = models.JSONField(default=dict)
    request_hash = models.CharField(max_length=64)
    response_id = models.TextField(blank=True, default="")
    output = models.TextField(blank=True, default="")
    outcome = models.TextField(choices=CallOutcome.choices)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    at = models.DateTimeField(default=timezone.now)
    # B28b (7.8): the recorded user action that started the call.
    start = models.ForeignKey(
        "ai.AiTaskStart", null=True, blank=True, on_delete=models.PROTECT, related_name="calls"
    )

    class Meta:
        db_table = "ai_call_log"
        constraints = [
            models.CheckConstraint(
                condition=Q(outcome__in=CallOutcome.values), name="ai_call_log_outcome"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.task_id} at {self.at:%Y-%m-%d %H:%M}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise AiCallLogRefused("an ai_call_log row is never edited")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise AiCallLogRefused("an ai_call_log row is never deleted")


class BudgetKind(models.TextChoices):
    MONTHLY = "Monthly"  # the install's monthly token budget (4B, 10.5)
    PROJECT = "Project"  # a project's token budget (10.5)


class AiBudget(models.Model):
    """A 10.5 token budget. The per-connector budget is AiConnector.monthly_token_budget.
    Changed only by an Administrator, with a reason (app.ai.budgets.set_budget); every change
    is in change_log with that reason and in the audit log."""

    kind = models.TextField(choices=BudgetKind.choices)
    project_id = models.TextField(blank=True, default="")
    tokens = models.PositiveBigIntegerField()

    class Meta:
        db_table = "ai_budget"
        constraints = [
            models.CheckConstraint(condition=Q(kind__in=BudgetKind.values), name="ai_budget_kind"),
            models.CheckConstraint(
                condition=(Q(kind=BudgetKind.MONTHLY) & Q(project_id=""))
                | (Q(kind=BudgetKind.PROJECT) & ~Q(project_id="")),
                name="ai_budget_project_id",
            ),
            models.UniqueConstraint(fields=["kind", "project_id"], name="ai_budget_one_per_scope"),
        ]

    def __str__(self) -> str:
        return f"{self.kind} {self.project_id}".strip()


class AiBudgetNotice(models.Model):
    """The notice to the Administrators when a budget reaches the PD-16 warning level (10.5):
    one per budget per period. TODO(design): 10.5 "notifies the Administrators": no channel
    is named; the notice is stored and listed, and written to the audit log (B27b Q5)."""

    budget = models.TextField()  # e.g. "Monthly budget", "Project SAMPLE-P budget"
    period_start = models.DateTimeField()
    used = models.PositiveBigIntegerField()
    limit = models.PositiveBigIntegerField()
    percent = models.PositiveSmallIntegerField()
    at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "ai_budget_notice"
        constraints = [
            models.UniqueConstraint(
                fields=["budget", "period_start"], name="ai_budget_notice_once"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.budget} at {self.percent}%"


# ---- B28b: the 7.8 start rule, offers and the 10.4 Review panel ----
class AiOffer(models.Model):
    """ai_offer (7.8 "How AI tasks start"): an event made a task useful, so BidSuite shows an
    offer instead of running it. A person who may work on the step accepts it.

    source names the event (for example "change_event:<uuid>"); one offer per task and source.
    TODO(design): 7.8 gives no way to dismiss an offer: an offer stays until accepted.
    """

    bid = models.ForeignKey("estimating.Bid", on_delete=models.PROTECT, related_name="+")
    task_id = models.TextField()
    reason = models.TextField()
    source = models.TextField()
    offered_at = models.DateTimeField(default=timezone.now)
    accepted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    accepted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "ai_offer"
        constraints = [
            models.UniqueConstraint(fields=["task_id", "source"], name="ai_offer_one_per_source"),
            models.CheckConstraint(
                condition=Q(accepted_by__isnull=True, accepted_at__isnull=True)
                | Q(accepted_by__isnull=False, accepted_at__isnull=False),
                name="ai_offer_accepted_who_and_when",
            ),
        ]

    def __str__(self) -> str:
        return f"offer {self.task_id} ({self.source})"


class StartedBy(models.TextChoices):
    BUTTON = "button", "Pressed the task's button"
    OFFER = "offer", "Accepted an offer"


class AiTaskStart(models.Model):
    """ai_task_start (7.8): the user action that started a task. Every ai_call_log row the
    gateway writes links to one (Gateway(require_start=True)). Never edited or deleted."""

    task_id = models.TextField()
    bid = models.ForeignKey(
        "estimating.Bid", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    how = models.TextField(choices=StartedBy.choices)
    offer = models.ForeignKey(
        AiOffer, null=True, blank=True, on_delete=models.PROTECT, related_name="starts"
    )
    at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "ai_task_start"
        constraints = [
            models.CheckConstraint(condition=Q(how__in=StartedBy.values), name="ai_task_start_how"),
            models.CheckConstraint(
                condition=Q(how=StartedBy.BUTTON, offer__isnull=True)
                | Q(how=StartedBy.OFFER, offer__isnull=False),
                name="ai_task_start_offer_iff_offer",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.task_id} started {self.how}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise AiCallLogRefused("an ai_task_start row is never edited")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise AiCallLogRefused("an ai_task_start row is never deleted")


class Decision(models.TextChoices):
    PENDING = "Pending", "Waiting for review"
    ACCEPTED = "Accepted", "Accepted"
    EDITED = "Edited", "Accepted with edits"
    REJECTED = "Rejected", "Rejected"


class AiReviewRow(models.Model):
    """ai_review_row (10.4 4): one proposed row; the person accepts, edits or rejects it, and
    the decision records who and when. proposed is the row as the AI returned it (Not
    verified); edited holds the person's values. Never deleted.
    TODO(design): 10.4 does not say whether a decision can be changed: a row is decided once.
    """

    call_log = models.ForeignKey(AiCallLog, on_delete=models.PROTECT, related_name="+")
    start = models.ForeignKey(AiTaskStart, on_delete=models.PROTECT, related_name="rows")
    bid = models.ForeignKey(
        "estimating.Bid", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    task_id = models.TextField()
    row_no = models.PositiveIntegerField()
    proposed = models.JSONField()
    edited = models.JSONField(null=True, blank=True)
    decision = models.TextField(choices=Decision.choices, default=Decision.PENDING)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "ai_review_row"
        constraints = [
            models.UniqueConstraint(fields=["call_log", "row_no"], name="ai_review_row_unique"),
            models.CheckConstraint(
                condition=Q(decision__in=Decision.values), name="ai_review_row_decision"
            ),
            models.CheckConstraint(
                condition=Q(
                    decision=Decision.PENDING, decided_by__isnull=True, decided_at__isnull=True
                )
                | (
                    ~Q(decision=Decision.PENDING)
                    & Q(decided_by__isnull=False, decided_at__isnull=False)
                ),
                name="ai_review_row_decided_who_and_when",
            ),
            models.CheckConstraint(
                condition=Q(edited__isnull=True) | Q(decision=Decision.EDITED),
                name="ai_review_row_edited_values",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.task_id} row {self.row_no}: {self.decision}"

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise AiCallLogRefused("an ai_review_row is never deleted")


class AiConversation(models.Model):
    """ai_conversation (10.6 Ask AI): belongs to the user who started it; only that user
    sees or deletes it (Administrators included, 10.6 1). connector: picked at the start,
    else the linked bid's connector, else the default (10.6 2). bid: an optional link to a
    bid the user can open (10.6 4)."""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    bid = models.ForeignKey(
        "estimating.Bid", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    connector = models.ForeignKey(AiConnector, on_delete=models.PROTECT, related_name="+")
    started_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "ai_conversation"

    def __str__(self) -> str:
        return f"Ask AI conversation {self.pk}"


class ChatRole(models.TextChoices):
    QUESTION = "question", "You"
    ANSWER = "answer", "AI answer (Not verified)"


class AiMessage(models.Model):
    """ai_message (10.6): one question or answer. Deleted with its conversation; the call log
    keeps only hashes (10.6 1, 6). The change log keeps no text (apps.py)."""

    conversation = models.ForeignKey(
        AiConversation, on_delete=models.CASCADE, related_name="messages"
    )
    role = models.TextField(choices=ChatRole.choices)
    text = models.TextField()
    sent_summary = models.BooleanField(default=False)
    call_log = models.ForeignKey(
        AiCallLog, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "ai_message"
        constraints = [
            models.CheckConstraint(condition=Q(role__in=ChatRole.values), name="ai_message_role"),
        ]

    def __str__(self) -> str:
        return f"{self.role} in conversation {self.conversation_id}"


class EvaluationBid(models.Model):
    """ai_eval_bid (10.7; B69b2): the SAMPLE evaluation bid the AI evaluation kit created
    itself. The kit opens only the bid recorded here and never another one.
    B82b1: the bid itself is a practice bid (bid.is_practice); this table still records which
    bid the kit created. Never edited or deleted."""

    bid = models.OneToOneField("estimating.Bid", on_delete=models.PROTECT, related_name="+")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "ai_eval_bid"

    def __str__(self) -> str:
        return f"AI evaluation bid {self.bid_id}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise AiCallLogRefused("the evaluation bid record is never changed")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise AiCallLogRefused("the evaluation bid record is never deleted")


class BidAiChoice(models.Model):
    """10.0 "the choice is recorded on the bid": the AI connector chosen for a bid (block
    B86). Never deleted; the newest row is the choice. connector None = the install's
    default connector.

    TODO(design): 10.0 records the choice "on the bid version"; kept per bid (the data
    approval, 5.5, is per bid too), so a new version keeps the choice.
    """

    choice_id = models.BigAutoField(primary_key=True)
    bid = models.ForeignKey("estimating.Bid", on_delete=models.PROTECT, related_name="+")
    connector = models.ForeignKey(
        AiConnector, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    chosen_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "bid_ai_connector"
        ordering = ["-at", "-choice_id"]

    def __str__(self) -> str:
        return f"bid {self.bid_id} connector {self.connector_id or 'default'}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class BidDataTicks(models.Model):
    """5.5: the compliance statements C1 to C7 a bid-team member ticked (block B86). Never
    deleted; the newest row holds the bid's current ticks."""

    ticks_id = models.BigAutoField(primary_key=True)
    bid = models.ForeignKey("estimating.Bid", on_delete=models.PROTECT, related_name="+")
    ticks = models.JSONField(default=list)
    ticked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "bid_data_ticks"
        ordering = ["-at", "-ticks_id"]

    def __str__(self) -> str:
        return f"bid {self.bid_id} ticks {','.join(self.ticks)}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class BidDataApproval(models.Model):
    """5.5 data-approval record (block B86; B27a Q3 "where the record is stored"): what the
    Compliance Officer approved, with the fingerprint of categories, connector and ticks.
    Never deleted; the newest row is the bid's record. A later change to the categories,
    the connector or the ticks makes it stale (app.rules.datagate)."""

    approval_id = models.BigAutoField(primary_key=True)
    bid = models.ForeignKey("estimating.Bid", on_delete=models.PROTECT, related_name="+")
    categories = models.JSONField(default=list)
    connector_id = models.TextField(blank=True, default="")  # "" = no connector
    ticks = models.JSONField(default=list)
    ticked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    approver = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    designation = models.TextField()
    on = models.DateField()
    fingerprint = models.CharField(max_length=64)
    at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "bid_data_approval"
        ordering = ["-at", "-approval_id"]

    def __str__(self) -> str:
        return f"bid {self.bid_id} data approval {self.on}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)
