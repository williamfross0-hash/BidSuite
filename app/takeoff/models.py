"""Takeoff tables (design 8.1 steps 3, 4 and 6; B34, B35a).

Sheet is one register row per PDF page of a drawing file. ScaleCheck is one recorded scale
verification of a sheet; a check is never changed (a new check is a new row) and the newest
one counts. Measurement (B35a) is one saved Count, Length, Area or Volume with its
geometry. Rows are stamped and never deleted (Stamped); changes are change-logged (B12).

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


class MeasurementChangeRefused(Exception):
    """A saved measurement is never changed (a new measurement is a new row and Item ID)."""


MEASURE_TOOLS = ("Count", "Length", "Area", "Volume")  # 8.1 step 6
MEASURE_UNITS = ("EA", "LF", "SF", "CY", "M", "M2", "M3")  # 7.4b and the 8.2 metric units


class Measurement(Stamped):
    """8.1 step 6: one measurement on a sheet with its geometry in PDF points, so it can be
    highlighted again (8.2). It takes its own Item ID (6.2, B16), which the Takeoff Detail
    line (8.2, B36) carries. geometry: {"marks": [[x, y], ...]} for Count, {"points": ...}
    for Length, {"outline": [[x, y], ...], "deductions": [[[x, y], ...], ...]} for Area and
    Volume (8.3a "stores the gross outline and the openings"). Values are text, so Decimal
    points survive JSON."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="measurements")
    item_id = models.TextField()
    item = models.ForeignObject(
        "core.Item",
        on_delete=models.PROTECT,
        related_name="+",
        from_fields=("bid", "item_id"),
        to_fields=("bid", "item_id"),
    )
    sheet = models.ForeignKey(Sheet, on_delete=models.PROTECT, related_name="measurements")
    scale_check = models.ForeignKey(
        ScaleCheck, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    tool = models.CharField(max_length=6, choices=[(t, t) for t in MEASURE_TOOLS])
    package = models.TextField()
    description = models.TextField()
    tag = models.TextField(blank=True, default="")  # legend tag of a count (8.3a colour)
    geometry = models.JSONField()
    unit = models.CharField(max_length=2, choices=[(u, u) for u in MEASURE_UNITS])
    quantity = TrackedField()
    gross = TrackedField()
    deducted = TrackedField()
    depth = TrackedField()

    class Meta:
        db_table = "takeoff_measurement"
        constraints = [
            models.UniqueConstraint(fields=["bid", "item_id"], name="takeoff_measurement_item"),
            models.CheckConstraint(
                condition=Q(tool__in=sorted(MEASURE_TOOLS)), name="takeoff_measurement_tool"
            ),
            models.CheckConstraint(
                condition=Q(unit__in=sorted(MEASURE_UNITS)), name="takeoff_measurement_unit"
            ),
            models.CheckConstraint(
                condition=~Q(package=""), name="takeoff_measurement_package_chosen"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.item_id} {self.tool} on {self.sheet}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if self.pk is not None and Measurement.objects.filter(pk=self.pk).exists():
            raise MeasurementChangeRefused("a saved measurement is never changed")
        super().save(*args, **kwargs)


# 8.2 / 7.4b T4: Method and Unit lists (Product 3 Lists sheet) plus the 8.2 metric units.
METHODS = ("Counted", "Written Dimension", "Scaled", "Schedule", "Calculated")
UNITS = ("EA", "LF", "SF", "SY", "CY", "LB", "TON", "LS", "HR", "M", "M2", "M3", "KG", "TONNE")
CONFIDENCE = ("High", "Medium", "Low")
TEXT_COLUMNS = (
    "revision", "package", "cost_code", "description", "system", "size", "material_spec",
    "schedule_class", "sheet_ref", "detail", "location", "formula", "purchase_unit",
    "linked_rfi_id", "notes",
)  # fmt: skip


class DetailLine(Stamped):
    """8.2 Takeoff Detail line with the 7.4b T4 columns (A-Y). Quantity with Waste (S) and
    Rounded Purchase Quantity (V) are formulas, worked out in app.takeoff.detail, never
    stored. measurement links a measured line to its geometry (8.2 re-highlight); template
    names the 8.6 assembly that generated a component line (blank otherwise). remeasure is
    the 8.2 re-measure flag (set by the sheet-revision block, 8.3)."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="detail_lines")
    item_id = models.TextField()
    item = models.ForeignObject(
        "core.Item",
        on_delete=models.PROTECT,
        related_name="+",
        from_fields=("bid", "item_id"),
        to_fields=("bid", "item_id"),
    )
    parent_item_id = models.TextField(blank=True, default="")
    revision = models.TextField(blank=True, default="")
    package = models.TextField()
    cost_code = models.TextField(blank=True, default="")
    description = models.TextField()
    system = models.TextField(blank=True, default="")
    size = models.TextField(blank=True, default="")
    material_spec = models.TextField(blank=True, default="")
    schedule_class = models.TextField(blank=True, default="")
    sheet_ref = models.TextField(blank=True, default="")
    detail = models.TextField(blank=True, default="")
    location = models.TextField(blank=True, default="")
    method = models.CharField(max_length=17, choices=[(m, m) for m in METHODS])
    raw_quantity = TrackedField()
    unit = models.CharField(max_length=5, choices=[(u, u) for u in UNITS])
    formula = models.TextField(blank=True, default="")
    waste = TrackedField()
    purchase_unit = models.TextField(blank=True, default="")
    units_per_purchase = TrackedField()
    confidence = models.CharField(max_length=6, choices=[(c, c) for c in CONFIDENCE])
    linked_rfi_id = models.TextField(blank=True, default="")
    notes = models.TextField(blank=True, default="")
    sheet = models.ForeignKey(
        Sheet, on_delete=models.PROTECT, null=True, blank=True, related_name="detail_lines"
    )
    measurement = models.OneToOneField(
        Measurement, on_delete=models.PROTECT, null=True, blank=True, related_name="line"
    )
    template = models.TextField(blank=True, default="")
    remeasure = models.BooleanField(default=False)

    class Meta:
        db_table = "takeoff_detail_line"
        constraints = [
            models.UniqueConstraint(fields=["bid", "item_id"], name="takeoff_detail_line_item"),
            models.CheckConstraint(
                condition=Q(method__in=sorted(METHODS)), name="takeoff_detail_line_method"
            ),
            models.CheckConstraint(
                condition=Q(unit__in=sorted(UNITS)), name="takeoff_detail_line_unit"
            ),
            models.CheckConstraint(
                condition=Q(confidence__in=sorted(CONFIDENCE)),
                name="takeoff_detail_line_confidence",
            ),
            models.CheckConstraint(
                condition=~Q(package=""), name="takeoff_detail_line_package_chosen"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.item_id} {self.description}"


class AssemblyTemplate(Stamped):
    """8.6: an editable assembly template (one measured input expands into component
    lines). performer is the default performer of the generated lines ("Service quote" for
    the pressure-test and cleaning templates, 8.6; blank otherwise)."""

    template_id = models.TextField(unique=True)
    name = models.TextField()
    measured_input = models.TextField()
    performer = models.TextField(blank=True, default="")

    class Meta:
        db_table = "takeoff_assembly_template"

    def __str__(self) -> str:
        return self.name


class AssemblyComponent(Stamped):
    """8.6 "Generated component lines": one line of a template. takes_measured: the line
    copies the measured input's quantity (for example Pipe LF from a pipe run); otherwise
    the quantity starts Unknown, to be counted from the drawing."""

    template = models.ForeignKey(
        AssemblyTemplate, on_delete=models.PROTECT, related_name="components"
    )
    position = models.PositiveIntegerField()
    description = models.TextField()
    unit = models.CharField(max_length=5, choices=[(u, u) for u in UNITS])
    takes_measured = models.BooleanField(default=False)

    class Meta:
        db_table = "takeoff_assembly_component"
        constraints = [
            models.UniqueConstraint(
                fields=["template", "position"], name="takeoff_assembly_component_position"
            ),
            models.CheckConstraint(
                condition=Q(unit__in=sorted(UNITS)), name="takeoff_assembly_component_unit"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.template} {self.position}: {self.description}"
