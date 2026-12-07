"""Form library records (design 7.10, 4C; block B31a).

FormRecord: one row of the form library register, seeded once and never changed. A
Downloaded or Original template row points to its Master Library entry (4C) and carries
the register's SHA-256; Link only and Licence required rows have neither.
AmendmentAck: 7.10 "each SF 30 creates an addendum record ... and an acknowledgment row on
the bid form": one row per 7.3 Addendum change event, never edited or deleted.
"""

from typing import Any, NoReturn

from django.db import models
from django.db.models import Q

from app.forms.contracts import EDITION_MARKER, FILE_STATUSES, FormStatus
from app.rules.fields import TrackedDateField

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
