"""Takeoff tables (design 8.1 steps 3 and 4; B34).

Sheet is one register row per PDF page of a drawing file. ScaleCheck is one recorded scale
verification of a sheet; a check is never changed (a new check is a new row) and the newest
one counts. Rows are stamped and never deleted (Stamped); changes are change-logged (B12).

TODO(design): 8.1 step 3 names the register facts but no columns; the column choices here
(text fields, scales_found as a JSON list) are build choices.
"""

from typing import Any

from django.db import models
from django.db.models import Q

from app.estimating.models import Bid, Stamped
from app.rules.fields import TrackedDateField, TrackedField
from app.takeoff.contracts import ScaleResult, SheetKind


class ScaleCheckChangeRefused(Exception):
    """A recorded scale check is never changed."""


class Sheet(Stamped):
    """8.1 step 3: one page of a drawing file in the bid's sheet register."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="sheets")
    bid_file = models.ForeignKey("core.BidFile", on_delete=models.PROTECT, related_name="sheets")
    page = models.PositiveIntegerField()
    label = models.TextField()  # file name and page until the sheet number is known
    sheet_number = models.TextField(blank=True, default="")
    title = models.TextField(blank=True, default="")
    discipline = models.TextField(blank=True, default="")
    revision = models.TextField(blank=True, default="")
    sheet_date = TrackedDateField()
    scales_found = models.JSONField(default=list, blank=True)
    kind = models.CharField(max_length=6, choices=[(k.value, k.value) for k in SheetKind])
    not_to_scale = models.BooleanField(default=False)
    not_to_scale_line = models.TextField(blank=True, default="")

    class Meta:
        db_table = "takeoff_sheet"
        constraints = [
            models.UniqueConstraint(fields=["bid_file", "page"], name="takeoff_sheet_page"),
            models.CheckConstraint(
                condition=Q(kind__in=sorted(k.value for k in SheetKind)),
                name="takeoff_sheet_kind",
            ),
            models.CheckConstraint(condition=Q(page__gte=1), name="takeoff_sheet_page_from_1"),
        ]

    def __str__(self) -> str:
        return self.sheet_number or self.label


class ScaleCheck(Stamped):
    """8.1 step 4: the two picked ends (PDF points), the stated scale, the written value,
    the bid's tolerance and the pass or fail result."""

    sheet = models.ForeignKey(Sheet, on_delete=models.PROTECT, related_name="scale_checks")
    first_x = models.DecimalField(max_digits=18, decimal_places=4)
    first_y = models.DecimalField(max_digits=18, decimal_places=4)
    second_x = models.DecimalField(max_digits=18, decimal_places=4)
    second_y = models.DecimalField(max_digits=18, decimal_places=4)
    stated_scale = models.TextField()
    written_text = models.TextField()  # the written value as entered
    metric = models.BooleanField()
    tolerance = TrackedField()
    measured_length = TrackedField()
    written_length = TrackedField()
    difference = TrackedField()
    result = models.CharField(max_length=4, choices=[(r.value, r.value) for r in ScaleResult])

    class Meta:
        db_table = "takeoff_scale_check"
        constraints = [
            models.CheckConstraint(
                condition=Q(result__in=sorted(r.value for r in ScaleResult)),
                name="takeoff_scale_check_result",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.sheet} scale check: {self.result}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if self.pk is not None and ScaleCheck.objects.filter(pk=self.pk).exists():
            raise ScaleCheckChangeRefused("a recorded scale check is never changed")
        super().save(*args, **kwargs)
