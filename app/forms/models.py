"""Form library records (design 7.10, 4C; block B31a).

FormRecord: one row of the form library register, seeded once and never changed. A
Downloaded or Original template row points to its Master Library entry (4C) and carries
the register's SHA-256; Link only and Licence required rows have neither.
AmendmentAck: 7.10 "each SF 30 creates an addendum record ... and an acknowledgment row on
the bid form": one row per 7.3 Addendum change event, never edited or deleted.
OfferData (B31b): the bid team's SF 1442 offer entries that no bid field holds (item 17
acceptance period, item 20a signer's title, item 20c offer date); edits are change-logged.
FormFill (B31c): one stored fill (a bid file) with the blank fields the filler listed (7.10
form fill review), never edited or deleted.
BlankNotApplicable (B81b): a blank field of a filled form that the bid team marked Not
applicable with a reason (7.10 form fill review, AT-F3), never edited or deleted.
MappedForm (B32b): a customer's fillable PDF an Administrator uploaded and mapped (4C form
mapper); editable while a draft, never edited or deleted once published.
"""

from typing import Any, NoReturn

from django.db import models
from django.db.models import Q

from app.forms.contracts import EDITION_MARKER, FILE_STATUSES, FormStatus
from app.rules.fields import TrackedDateField, TrackedField

FILE_VALUES = sorted(s.value for s in FILE_STATUSES)


class FormChangeRefused(Exception):
    """Register rows and acknowledgment rows are never edited or deleted."""


class _Kept(models.Model):
    class Meta:
        abstract = True

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise FormChangeRefused(f"{self._meta.db_table} rows are never edited")
        super().save(*args, **kwargs)

    def delete(self, *args: object, **kwargs: object) -> NoReturn:
        raise FormChangeRefused(f"{self._meta.db_table} rows are never deleted")


class FormRecord(_Kept):
    """One register row (7.10). The edition is kept as printed and stays Not verified."""

    form_id = models.CharField(max_length=20, primary_key=True)
    category = models.TextField()
    bid_types = models.TextField(blank=True)
    industry = models.TextField(blank=True)
    jurisdiction = models.TextField(blank=True)
    issuer = models.TextField(blank=True)
    form_no = models.TextField(blank=True)
    title = models.TextField()
    edition = models.TextField(blank=True)
    edition_m = models.CharField(max_length=14, default=EDITION_MARKER.value)
    source_url = models.TextField(blank=True)
    retrieved = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=[(s.value, s.value) for s in FormStatus])
    note = models.TextField(blank=True)
    file = models.TextField(blank=True)
    sha256 = models.CharField(max_length=64, blank=True)
    use = models.TextField(blank=True)
    library_entry = models.OneToOneField(
        "core.LibraryEntry", on_delete=models.PROTECT, null=True, blank=True, related_name="form"
    )

    class Meta:
        db_table = "form_record"
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=sorted(s.value for s in FormStatus)),
                name="form_record_status_valid",
            ),
            models.CheckConstraint(
                condition=Q(edition_m=EDITION_MARKER.value), name="form_record_not_verified"
            ),
            models.CheckConstraint(
                condition=(
                    Q(status__in=FILE_VALUES, library_entry__isnull=False)
                    & ~Q(sha256="")
                    & ~Q(file="")
                )
                | (~Q(status__in=FILE_VALUES) & Q(library_entry__isnull=True, sha256="", file="")),
                name="form_record_file_rows",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.form_id} {self.form_no or self.title}"


class AmendmentAck(_Kept):
    """The acknowledgment row of one addendum or SF 30 amendment (SF 1442 item 19).

    sf30_file_id is the BidFile ID of the imported SF 30, "" when acknowledged by hand.
    """

    change = models.OneToOneField(
        "estimating.ChangeEvent", on_delete=models.PROTECT, primary_key=True, related_name="ack"
    )
    bid = models.ForeignKey("estimating.Bid", on_delete=models.PROTECT, related_name="acks")
    amendment_no = models.TextField()
    amendment_date = TrackedDateField()
    sf30_file_id = models.TextField(blank=True, default="")
    created_by = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "amendment_ack"
        constraints = [
            models.CheckConstraint(condition=~Q(amendment_no=""), name="amendment_ack_no_filled"),
            models.UniqueConstraint(fields=["bid", "amendment_no"], name="amendment_ack_unique"),
        ]

    def __str__(self) -> str:
        return f"bid {self.bid_id} amendment {self.amendment_no}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class OfferData(models.Model):
    """The bid's SF 1442 offer entries (7.10 offeror section; B31a TODO(design), B31b plan).

    acceptance_days: item 17, calendar days, a whole number (Unknown until entered).
    offer_date: item 20c (Unknown until entered). signer_title: item 20a with the name of the
    bid's Authorized Official ("" = Unknown).
    """

    bid = models.OneToOneField(
        "estimating.Bid", on_delete=models.PROTECT, primary_key=True, related_name="offer_data"
    )
    acceptance_days = TrackedField()
    offer_date = TrackedDateField()
    signer_title = models.TextField(blank=True, default="")
    updated_by = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="+")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "form_offer_data"
        constraints = [
            models.CheckConstraint(
                condition=Q(acceptance_days_value__isnull=True) | Q(acceptance_days_value__gte=0),
                name="form_offer_days_not_negative",
            ),
        ]

    def __str__(self) -> str:
        return f"offer data of bid {self.bid_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class FormFill(_Kept):
    """One filled form stored as a bid file, with its 7.10 blank-field list.

    blanks: [{"pdf_field", "label", "bid_field", "reason"}, ...] as the filler returned them.
    ack: the acknowledgment whose SF 30 was filled (SF 30 15A only).
    """

    fill_id = models.BigAutoField(primary_key=True)
    bid = models.ForeignKey("estimating.Bid", on_delete=models.PROTECT, related_name="form_fills")
    form_id = models.TextField()
    ack = models.ForeignKey(AmendmentAck, on_delete=models.PROTECT, null=True, related_name="+")
    file = models.ForeignKey("core.BidFile", on_delete=models.PROTECT, related_name="+")
    blanks = models.JSONField(default=list)
    created_by = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "form_fill"

    def __str__(self) -> str:
        return f"{self.form_id} fill {self.fill_id} of bid {self.bid_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class BlankNotApplicable(_Kept):
    """A blank fillable field marked Not applicable with a reason (7.10; block B81b).

    Keyed by the form (and, for SF 30, the amendment) and the PDF field, not by one fill,
    so the marking holds for every later fill of the same form that leaves it blank.
    TODO(design): 7.10 does not say whether a marking carries to a refill or can be taken
    back; it carries, and it is never edited or deleted (CLAUDE.md 5 records).
    """

    mark_id = models.BigAutoField(primary_key=True)
    bid = models.ForeignKey("estimating.Bid", on_delete=models.PROTECT, related_name="+")
    form_id = models.TextField()
    ack = models.ForeignKey(AmendmentAck, on_delete=models.PROTECT, null=True, related_name="+")
    pdf_field = models.TextField()
    reason = models.TextField()
    marked_by = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="+")
    marked_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "form_blank_na"
        constraints = [
            models.UniqueConstraint(
                fields=["bid", "form_id", "pdf_field"],
                condition=Q(ack__isnull=True),
                name="form_blank_na_once",
            ),
            models.UniqueConstraint(
                fields=["bid", "form_id", "ack", "pdf_field"],
                condition=Q(ack__isnull=False),
                name="form_blank_na_once_per_amendment",
            ),
            models.CheckConstraint(condition=~Q(reason=""), name="form_blank_na_has_reason"),
        ]

    def __str__(self) -> str:
        return f"{self.form_id} {self.pdf_field} Not applicable on bid {self.bid_id}"

    @property
    def audit_bid_ref(self) -> str:
        return str(self.bid_id)


class MappedForm(models.Model):
    """A customer's fillable PDF mapped field by field to bid data (4C form mapper; B32b).

    form_id "MF-0001"...; the file is one Master Library version (Form templates) with its
    SHA-256. fields: [{"pdf_field", "label", "kind", "bid_field", "type"}, ...] in field-name
    order (type is the PDF /FT). The edition is kept as typed and stays Not verified (7.10).
    TODO(design): 4C "publish it to the form library": a published mapped form is its own
    row, not a FormRecord register row (the frozen FormStatus has no customer-form status).
    """

    form_id = models.CharField(max_length=20, primary_key=True)
    form_no = models.TextField()
    title = models.TextField()
    edition = models.TextField(blank=True)
    edition_m = models.CharField(max_length=14, default=EDITION_MARKER.value)
    library_version = models.ForeignKey(
        "core.LibraryVersion", on_delete=models.PROTECT, related_name="mapped_forms"
    )
    sha256 = models.CharField(max_length=64)
    fields = models.JSONField(default=list)
    created_by = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    published_by = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    published_at = models.DateTimeField(null=True, blank=True)
    # B154: taken out of use (for example a SAMPLE test form once the real one is mapped).
    # The row and every fill made from it are kept; nothing is deleted.
    removed_by = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    removed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "form_mapped"
        constraints = [
            models.CheckConstraint(
                condition=Q(edition_m=EDITION_MARKER.value), name="form_mapped_not_verified"
            ),
            models.CheckConstraint(
                condition=Q(published_by__isnull=True, published_at__isnull=True)
                | Q(published_by__isnull=False, published_at__isnull=False),
                name="form_mapped_published_pair",
            ),
            models.CheckConstraint(condition=~Q(sha256=""), name="form_mapped_has_hash"),
        ]

    def __str__(self) -> str:
        return f"{self.form_id} {self.form_no}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            stored = MappedForm.objects.filter(pk=self.pk, published_at__isnull=False).first()
            removing = stored is not None and stored.removed_at is None and bool(self.removed_at)
            if removing:  # only the two removal fields may change
                kwargs["update_fields"] = ["removed_by", "removed_at"]
            elif stored is not None:
                raise FormChangeRefused("a published mapped form is never edited")
        super().save(*args, **kwargs)

    def delete(self, *args: object, **kwargs: object) -> NoReturn:
        raise FormChangeRefused("mapped forms are never deleted")
