"""Takeoff tables (design 8.1 steps 3, 4 and 6; B34, B35a).

Sheet is one register row per PDF page of a drawing file. ScaleCheck is one recorded scale
verification of a sheet; a check is never changed (a new check is a new row) and the newest
one counts. Measurement (B35a) is one saved Count, Length, Area or Volume with its
geometry. Rows are stamped and never deleted (Stamped); changes are change-logged (B12).

TODO(design): 8.1 step 3 names the register facts but no columns; the column choices here
(text fields, scales_found as a JSON list) are build choices.
"""

from decimal import Decimal
from typing import Any, NoReturn

from django.db import models
from django.db.models import Q

from app.estimating.models import Bid, Stamped
from app.rules.fields import TrackedDateField, TrackedField
from app.rules.status import TakeoffStatus
from app.takeoff.contracts import ScaleResult, SheetKind


class ScaleCheckChangeRefused(Exception):
    """A recorded scale check is never changed."""


SHEET_PROGRESS = ("Not started", "In progress", "Complete", "Not used")
NOT_USED = "Not used"


class Sheet(Stamped):
    """8.1 step 3: one page of a drawing file in the bid's sheet register.

    progress and not_used_reason are the 8.3a sheet progress (B68a); Not used needs a reason.
    replaced_by is the newer revision of this sheet (8.3 Revisions, B68a): a replaced sheet
    leaves the register but is kept, never deleted.
    """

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
    progress = models.CharField(
        max_length=11, choices=[(p, p) for p in SHEET_PROGRESS], default="Not started"
    )
    not_used_reason = models.TextField(blank=True, default="")
    replaced_by = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="replaces"
    )
    # 8.9.5 (T16f): who takes this sheet off. It locks nobody out.
    assigned_to = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        db_table = "takeoff_sheet"
        constraints = [
            models.UniqueConstraint(fields=["bid_file", "page"], name="takeoff_sheet_page"),
            models.CheckConstraint(
                condition=Q(progress__in=sorted(SHEET_PROGRESS)), name="takeoff_sheet_progress"
            ),
            models.CheckConstraint(
                condition=~Q(progress=NOT_USED) | ~Q(not_used_reason=""),
                name="takeoff_sheet_not_used_reason",
            ),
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
    # B167: "" = the whole sheet (decides the 8.1 step 4 lock); a name = one detail view drawn
    # at its own scale on the sheet. TODO(design): 8.1 step 4 names one scale a sheet.
    view = models.TextField(blank=True, default="")
    # 8.9.1: this row was applied from a passing check made on another sheet of the bid; it
    # was not checked on this sheet, so its measurements are capped at Medium confidence.
    applied_from = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="applied_to"
    )
    # 8.9.1 Scale regions: a detail's rectangle on the sheet, in PDF points; all four or none.
    region_x0 = models.DecimalField(max_digits=18, decimal_places=4, null=True, blank=True)
    region_y0 = models.DecimalField(max_digits=18, decimal_places=4, null=True, blank=True)
    region_x1 = models.DecimalField(max_digits=18, decimal_places=4, null=True, blank=True)
    region_y1 = models.DecimalField(max_digits=18, decimal_places=4, null=True, blank=True)

    class Meta:
        db_table = "takeoff_scale_check"
        constraints = [
            models.CheckConstraint(
                condition=Q(result__in=sorted(r.value for r in ScaleResult)),
                name="takeoff_scale_check_result",
            ),
            models.CheckConstraint(
                condition=Q(
                    region_x0__isnull=True,
                    region_y0__isnull=True,
                    region_x1__isnull=True,
                    region_y1__isnull=True,
                )
                | Q(
                    region_x0__isnull=False,
                    region_y0__isnull=False,
                    region_x1__isnull=False,
                    region_y1__isnull=False,
                    region_x1__gt=models.F("region_x0"),
                    region_y1__gt=models.F("region_y0"),
                )
                & ~Q(view=""),
                name="takeoff_scale_check_region",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.sheet} scale check: {self.result}"

    @property
    def region(self) -> tuple[Decimal, Decimal, Decimal, Decimal] | None:
        """8.9.1: left, bottom, right, top of the detail's rectangle; None without one."""
        x0, y0, x1, y1 = self.region_x0, self.region_y0, self.region_x1, self.region_y1
        if x0 is None or y0 is None or x1 is None or y1 is None:
            return None
        return x0, y0, x1, y1

    def save(self, *args: Any, **kwargs: Any) -> None:
        if self.pk is not None and ScaleCheck.objects.filter(pk=self.pk).exists():
            raise ScaleCheckChangeRefused("a recorded scale check is never changed")
        super().save(*args, **kwargs)


class ScalePreset(models.Model):
    """8.9.1: one of the company's scale presets, offered in the Stated scale list in this
    order. A preset is never deleted: one no longer wanted is made inactive."""

    text = models.TextField(unique=True)
    position = models.PositiveIntegerField()
    active = models.BooleanField(default=True)

    class Meta:
        db_table = "takeoff_scale_preset"
        ordering = ("position", "pk")

    def __str__(self) -> str:
        return self.text

    def delete(self, *args: object, **kwargs: object) -> NoReturn:
        raise ScaleCheckChangeRefused("a scale preset is never deleted: make it inactive")


class MeasurementChangeRefused(Exception):
    """A saved measurement is never changed (a new measurement is a new row and Item ID)."""


class Space(Stamped):
    """8.9.3: a named outline on a sheet (a room, floor or zone), in PDF points like a
    measurement. parent is the space it is part of. It is never deleted: it is retired."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="spaces")
    sheet = models.ForeignKey(Sheet, on_delete=models.PROTECT, related_name="spaces")
    name = models.TextField()
    parent = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="parts"
    )
    outline = models.JSONField()  # [[x, y], ...] as text, 3 or more corners
    retired_by = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    retired_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "takeoff_space"
        ordering = ("pk",)
        constraints = [
            models.UniqueConstraint(
                fields=["sheet", "parent", "name"], name="takeoff_space_name",
                condition=Q(retired_at__isnull=True, parent__isnull=False),
            ),
            models.UniqueConstraint(
                fields=["sheet", "name"], name="takeoff_space_top_name",
                condition=Q(retired_at__isnull=True, parent__isnull=True),
            ),
            models.CheckConstraint(condition=~Q(name=""), name="takeoff_space_named"),
            models.CheckConstraint(
                condition=Q(retired_at__isnull=True, retired_by__isnull=True)
                | Q(retired_at__isnull=False, retired_by__isnull=False),
                name="takeoff_space_retired_pair",
            ),
        ]  # fmt: skip

    def __str__(self) -> str:
        return self.full_name

    @property
    def full_name(self) -> str:
        """Parents first, joined by " > " (8.9.3). A parent is chosen when a space is made and
        never changed, so the parents cannot go round in a circle."""
        names, at = [self.name], self.parent
        while at is not None:
            names.append(at.name)
            at = at.parent
        return " > ".join(reversed(names))


MEASURE_TOOLS = ("Count", "Length", "Area", "Volume")  # 8.1 step 6
MEASURE_UNITS = ("EA", "LF", "SF", "CY", "M", "M2", "M3")  # 7.4b and the 8.2 metric units


class Measurement(Stamped):
    """8.1 step 6: one measurement on a sheet with its geometry in PDF points, so it can be
    highlighted again (8.2). It takes its own Item ID (6.2, B16), which the Takeoff Detail
    line (8.2, B36) carries. geometry: {"marks": [[x, y], ...]} for Count, {"points": ...}
    for Length, {"outline": [[x, y], ...], "deductions": [[[x, y], ...], ...]} for Area and
    Volume (8.3a "stores the gross outline and the openings"); a deduction may also be
    {"ellipse": [corner, corner]} or {"circle": [centre, edge]} (8.9.2), and a Count may keep
    {"mark": {"shape", "colour"}}. Values are text, so Decimal points survive JSON."""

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
    layer = models.TextField(blank=True, default="")  # 8.9.3; "" = the package's own layer
    # 8.9.3: the saved tool it was measured with, and that tool's set; "" = none
    tool_set = models.TextField(blank=True, default="")
    saved_tool = models.TextField(blank=True, default="")
    space = models.ForeignKey(  # 8.9.3: the space it lay in when it was saved
        Space, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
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


class ToolSetChangeRefused(Exception):
    """A saved version of a company tool set, or of the takeoff columns, is never changed."""


class ToolSet(Stamped):
    """8.9.3: a company tool set, a named list of saved tools. Its tools are in its versions."""

    name = models.TextField(unique=True)

    class Meta:
        db_table = "takeoff_tool_set"
        ordering = ("name",)
        constraints = [
            models.CheckConstraint(condition=~Q(name=""), name="takeoff_tool_set_named"),
        ]

    def __str__(self) -> str:
        return self.name


class ToolSetVersion(Stamped):
    """8.9.3 "every save is a new version": the whole ordered list of saved tools, each as
    app.takeoff.toolsets.clean_tool writes it. active False = no longer given to new bids."""

    tool_set = models.ForeignKey(ToolSet, on_delete=models.PROTECT, related_name="versions")
    version = models.PositiveIntegerField()
    tools = models.JSONField(default=list)
    active = models.BooleanField(default=True)
    reason = models.TextField()

    class Meta:
        db_table = "takeoff_tool_set_version"
        constraints = [
            models.UniqueConstraint(
                fields=["tool_set", "version"], name="takeoff_tool_set_version_no"
            ),
            models.CheckConstraint(condition=~Q(reason=""), name="takeoff_tool_set_version_why"),
        ]

    def __str__(self) -> str:
        return f"{self.tool_set} v{self.version}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if self.pk is not None and ToolSetVersion.objects.filter(pk=self.pk).exists():
            raise ToolSetChangeRefused("a saved version of a tool set is never changed")
        super().save(*args, **kwargs)


class BidToolSet(Stamped):
    """8.9.3: the bid's own copy of a tool set, taken when its intake is completed.
    company_version is the version copied; blank for a set made on the bid."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="tool_sets")
    name = models.TextField()
    tools = models.JSONField(default=list)
    company_version = models.ForeignKey(
        ToolSetVersion, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        db_table = "takeoff_bid_tool_set"
        ordering = ("name",)
        constraints = [
            models.UniqueConstraint(fields=["bid", "name"], name="takeoff_bid_tool_set_name"),
            models.CheckConstraint(condition=~Q(name=""), name="takeoff_bid_tool_set_named"),
        ]

    def __str__(self) -> str:
        return f"{self.name} on {self.bid}"


COLUMN_KINDS = ("Checkmark", "Choice", "Date", "Number", "Text", "Formula")


class TakeoffColumnsVersion(Stamped):
    """8.9.4 Custom takeoff columns: the company's ordered list, each as
    app.takeoff.customcolumns.clean_column writes it. Every save is a new version."""

    version = models.PositiveIntegerField(unique=True)
    columns = models.JSONField(default=list)
    reason = models.TextField()

    class Meta:
        db_table = "takeoff_column"
        constraints = [
            models.CheckConstraint(condition=~Q(reason=""), name="takeoff_column_why"),
        ]

    def __str__(self) -> str:
        return f"Takeoff columns v{self.version}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if self.pk is not None and TakeoffColumnsVersion.objects.filter(pk=self.pk).exists():
            raise ToolSetChangeRefused("a saved version of the takeoff columns is never changed")
        super().save(*args, **kwargs)


class BidTakeoffColumns(Stamped):
    """8.9.4: the bid's own copy of the columns, taken when its intake is completed."""

    bid = models.OneToOneField(Bid, on_delete=models.PROTECT, related_name="takeoff_columns")
    columns = models.JSONField(default=list)
    company_version = models.ForeignKey(
        TakeoffColumnsVersion, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        db_table = "takeoff_bid_column"

    def __str__(self) -> str:
        return f"Takeoff columns of {self.bid}"


class ViewerChoice(models.Model):
    """8.9.3: one person's choices in the takeoff viewer (app.takeoff.viewerchoices)."""

    user = models.OneToOneField("core.User", on_delete=models.CASCADE, related_name="+")
    choices = models.JSONField(default=dict)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "takeoff_viewer_choice"

    def __str__(self) -> str:
        return f"viewer choices of {self.user}"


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
    the 8.2 re-measure flag (set by the sheet-revision block, 8.3). typical_of is the Item
    ID of the line this one is a typical copy of (8.3a typical copies, B68a; blank otherwise)."""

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
    typical_of = models.TextField(blank=True, default="")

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


class TakeoffValue(Stamped):
    """8.9.4: what a person entered for one line in one custom column. A Number is in number, a
    Date in day, any other kind in text; a Formula is never stored."""

    line = models.ForeignKey(DetailLine, on_delete=models.PROTECT, related_name="custom_values")
    column = models.TextField()  # the column's name in the bid's copy
    text = models.TextField(blank=True, default="")
    number = TrackedField()
    day = TrackedDateField()

    class Meta:
        db_table = "takeoff_value"
        constraints = [
            models.UniqueConstraint(fields=["line", "column"], name="takeoff_value_one"),
        ]

    def __str__(self) -> str:
        return f"{self.column} of line {self.line_id}"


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


# --- B67a: takeoff intake (8.1 step 1), Assumptions, quote packages, waste factors (8.3b) ---

UNIT_SYSTEMS = ("Imperial", "Metric")  # 8.1 step 1 "the units (Imperial or Metric)"
ANSWER_SOURCES = ("Bid", "company default")  # 8.3b "source 'company default'"


FEET_INCHES = "Feet and inches"
LENGTH_DISPLAYS = ("Decimals", FEET_INCHES)  # 8.9.1 Display precision


class TakeoffIntake(Stamped):
    """8.1 step 1: the bid's intake page fields other than the nine questions. tolerance is
    the bid's scale-check tolerance as a fraction of the written value (B34). cost_code_version
    is the company cost-code system in effect when intake was completed (4D.3, 6.2)."""

    bid = models.OneToOneField(Bid, on_delete=models.PROTECT, related_name="takeoff_intake")
    units = models.CharField(max_length=8, choices=[(u, u) for u in UNIT_SYSTEMS])
    # 8.9.1: how lengths on Imperial sheets are shown on the drawing; never what is stored
    length_display = models.CharField(
        max_length=15, choices=[(d, d) for d in LENGTH_DISPLAYS], default="Decimals"
    )
    scope_included = models.TextField(blank=True, default="")
    scope_excluded = models.TextField(blank=True, default="")
    tolerance = TrackedField()
    cost_code_version = models.ForeignKey(
        "core.CostCodeSystemVersion", on_delete=models.PROTECT, null=True, blank=True
    )
    completed_at = models.DateTimeField(null=True, blank=True)
    completed_by = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        db_table = "takeoff_intake"
        constraints = [
            models.CheckConstraint(
                condition=Q(units__in=sorted(UNIT_SYSTEMS)), name="takeoff_intake_units"
            ),
            models.CheckConstraint(
                condition=Q(length_display__in=sorted(LENGTH_DISPLAYS)),
                name="takeoff_intake_length_display",
            ),
            models.CheckConstraint(
                condition=Q(tolerance_value__isnull=True)
                | Q(tolerance_value__gt=0) & Q(tolerance_value__lt=1),
                name="takeoff_intake_tolerance",
            ),
        ]

    def __str__(self) -> str:
        return f"takeoff intake of {self.bid}"


class IntakeAnswer(Stamped):
    """One answer to an 8.1 step 1 intake question (key from app.takeoff.intake.QUESTIONS)."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="intake_answers")
    question = models.TextField()
    answer = models.TextField()
    source = models.CharField(max_length=16, choices=[(s, s) for s in ANSWER_SOURCES])

    class Meta:
        db_table = "takeoff_intake_answer"
        constraints = [
            models.UniqueConstraint(fields=["bid", "question"], name="takeoff_intake_answer_q"),
            models.CheckConstraint(condition=~Q(answer=""), name="takeoff_intake_answer_text"),
            models.CheckConstraint(
                condition=Q(source__in=sorted(ANSWER_SOURCES)), name="takeoff_intake_answer_src"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.question}: {self.answer}"


class AssumptionChangeRefused(Exception):
    """A takeoff Assumptions row is never changed."""


class TakeoffAssumption(Stamped):
    """A row of the takeoff Assumptions sheet (8.3b, 8.5). number counts from 1 per bid."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="takeoff_assumptions")
    number = models.PositiveIntegerField()
    topic = models.TextField()
    text = models.TextField()
    source = models.TextField()

    class Meta:
        db_table = "takeoff_assumption"
        constraints = [
            models.UniqueConstraint(fields=["bid", "number"], name="takeoff_assumption_no"),
            models.CheckConstraint(
                condition=~Q(text="") & ~Q(source=""), name="takeoff_assumption_filled"
            ),
        ]

    def __str__(self) -> str:
        return f"A-{self.number:03d} {self.topic}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if self.pk is not None and TakeoffAssumption.objects.filter(pk=self.pk).exists():
            raise AssumptionChangeRefused("an Assumptions row is never changed")
        super().save(*args, **kwargs)


class QuotePackage(Stamped):
    """8.1 step 1: a quote package with its Item ID prefix (6.2; B15b rule 1-8 of A-Z 0-9),
    cost code, scope description, inclusions and exclusions."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="quote_packages")
    prefix = models.CharField(max_length=8)
    cost_code = models.TextField(blank=True, default="")
    scope_description = models.TextField()
    inclusions = models.TextField(blank=True, default="")
    exclusions = models.TextField(blank=True, default="")

    class Meta:
        db_table = "takeoff_quote_package"
        constraints = [
            models.UniqueConstraint(fields=["bid", "prefix"], name="takeoff_quote_package_prefix"),
            models.CheckConstraint(
                condition=Q(prefix__regex=r"^[A-Z0-9]{1,8}$"), name="takeoff_quote_package_rule"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.prefix}- {self.scope_description}"


class WasteFactor(Stamped):
    """8.3b: one waste-factor row: package prefix ("" = all), unit ("" = all) and waste (a
    fraction, as the T4 Waste % column, B36). Each row is an Assumptions-sheet waste factor."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="waste_factors")
    package = models.CharField(max_length=8, blank=True, default="")
    unit = models.CharField(max_length=5, blank=True, default="")
    waste = TrackedField()

    class Meta:
        db_table = "takeoff_waste_factor"
        constraints = [
            models.UniqueConstraint(
                fields=["bid", "package", "unit"], name="takeoff_waste_factor_row"
            ),
            models.CheckConstraint(
                condition=Q(unit__in=["", *sorted(UNITS)]), name="takeoff_waste_factor_unit"
            ),
            models.CheckConstraint(
                condition=Q(waste_value__isnull=False, waste_value__gte=0),
                name="takeoff_waste_factor_value",
            ),
        ]

    def __str__(self) -> str:
        return f"waste {self.package or 'all'}/{self.unit or 'all'}"


SCHEDULE_DISPOSITIONS = ("In scope", "Out of scope", "No quantity")  # 8.3 (Legends page)
IN_SCOPE = "In scope"


class ScheduleRow(Stamped):
    """8.3 schedule vs plan count cross-check: one schedule row read from a sheet (title, tag,
    schedule quantity). Out of scope or No quantity needs a reason; such a row is left out
    of the cross-check and listed as "not counted" (B68b)."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="schedule_rows")
    sheet = models.ForeignKey(Sheet, on_delete=models.PROTECT, related_name="schedule_rows")
    title = models.TextField()
    tag = models.TextField()
    quantity = TrackedField()
    disposition = models.CharField(max_length=12, default=IN_SCOPE)
    reason = models.TextField(blank=True, default="")

    class Meta:
        db_table = "takeoff_schedule_row"
        constraints = [
            models.CheckConstraint(
                condition=Q(disposition__in=sorted(SCHEDULE_DISPOSITIONS)),
                name="takeoff_schedule_row_disposition",
            ),
            models.CheckConstraint(
                condition=Q(disposition=IN_SCOPE) | ~Q(reason=""),
                name="takeoff_schedule_row_reason",
            ),
            models.CheckConstraint(condition=~Q(tag=""), name="takeoff_schedule_row_tag"),
        ]

    def __str__(self) -> str:
        return f"{self.title} {self.tag}"


TAG_DECISIONS = ("Pending", "Accepted", "Rejected")


class TagSearch(Stamped):
    """8.3a text-layer tag count: one search of a vector sheet's text for a tag. Its matches
    are reviewed like an AI proposal; measurement is the Count saved from the accepted
    matches (null until then). Never changed once applied (B68b)."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="tag_searches")
    sheet = models.ForeignKey(Sheet, on_delete=models.PROTECT, related_name="tag_searches")
    tag = models.TextField()
    measurement = models.OneToOneField(
        Measurement, on_delete=models.PROTECT, null=True, blank=True, related_name="tag_search"
    )

    class Meta:
        db_table = "takeoff_tag_search"

    def __str__(self) -> str:
        return f"search {self.tag} on {self.sheet}"


class TagMatch(Stamped):
    """One whole-word match of a TagSearch: the centre of the text in PDF points (text, as
    Measurement.geometry), the text around it, and the person's decision."""

    search = models.ForeignKey(TagSearch, on_delete=models.PROTECT, related_name="matches")
    row_no = models.PositiveIntegerField()
    x = models.TextField()
    y = models.TextField()
    context = models.TextField()
    decision = models.CharField(max_length=8, default="Pending")
    decided_by = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "takeoff_tag_match"
        constraints = [
            models.UniqueConstraint(fields=["search", "row_no"], name="takeoff_tag_match_row"),
            models.CheckConstraint(
                condition=Q(decision__in=sorted(TAG_DECISIONS)), name="takeoff_tag_match_decision"
            ),
            models.CheckConstraint(
                condition=Q(decision="Pending", decided_by__isnull=True, decided_at__isnull=True)
                | (~Q(decision="Pending") & Q(decided_by__isnull=False, decided_at__isnull=False)),
                name="takeoff_tag_match_decided_who_and_when",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.search} row {self.row_no}: {self.decision}"


SYMBOL_STATUSES = ("Waiting", "Done", "Failed")
SYMBOL_DECISIONS = ("Pending", "Accepted", "Left out")


class SymbolSearch(Stamped):
    """8.9.5 Symbol search (T16c): one boxed symbol of source looked for on one sheet. box is
    [x0, y0, x1, y1] in PDF points, as text. The worker fills it; measurement is the Count
    saved from it (null until then)."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="symbol_searches")
    sheet = models.ForeignKey(Sheet, on_delete=models.PROTECT, related_name="symbol_searches")
    source = models.ForeignKey(Sheet, on_delete=models.PROTECT, related_name="+")
    box = models.JSONField()
    turned = models.BooleanField(default=True)
    tag = models.TextField(blank=True, default="")  # printed beside the boxed symbol (T16g)
    status = models.CharField(max_length=7, default="Waiting")
    note = models.TextField(blank=True, default="")
    measurement = models.OneToOneField(
        Measurement, on_delete=models.PROTECT, null=True, blank=True, related_name="symbol_search"
    )

    class Meta:
        db_table = "takeoff_symbol_search"
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=sorted(SYMBOL_STATUSES)), name="takeoff_symbol_status"
            ),
        ]

    def __str__(self) -> str:
        return f"symbol search {self.pk} on {self.sheet}"


class SymbolMatch(Stamped):
    """One place a SymbolSearch found: its centre and size in PDF points (text), how it is
    turned, how alike it is (0 to 1), and the person's answer."""

    search = models.ForeignKey(SymbolSearch, on_delete=models.PROTECT, related_name="matches")
    row_no = models.PositiveIntegerField()
    x = models.TextField()
    y = models.TextField()
    width = models.TextField()
    height = models.TextField()
    turn = models.PositiveSmallIntegerField(default=0)
    alike = models.DecimalField(max_digits=4, decimal_places=3)
    tag = models.TextField(blank=True, default="")  # printed beside this place, or blank
    in_legend = models.BooleanField(default=False)
    decision = models.CharField(max_length=8, default="Pending")
    decided_by = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "takeoff_symbol_match"
        constraints = [
            models.UniqueConstraint(fields=["search", "row_no"], name="takeoff_symbol_match_row"),
            models.CheckConstraint(
                condition=Q(decision__in=sorted(SYMBOL_DECISIONS)),
                name="takeoff_symbol_match_decision",
            ),
            models.CheckConstraint(
                condition=Q(decision="Pending", decided_by__isnull=True, decided_at__isnull=True)
                | (~Q(decision="Pending") & Q(decided_by__isnull=False, decided_at__isnull=False)),
                name="takeoff_symbol_match_who_and_when",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.search} row {self.row_no}: {self.decision}"


TAKEOFF_STATUSES = frozenset(s.value for s in TakeoffStatus)


class TakeoffWorkbookStatus(Stamped):
    """5.3 Takeoff workbook status, stored (B38b; B37 follow-up). One row per bid, written
    when a download first exports a READY FOR QUOTING workbook; no row = DRAFT. 5.3 allows
    only DRAFT → READY, so the row is never changed back. ready_sha256 is the SHA-256 of the
    exported file that moved it (the same hash as its download-log row, 6.1)."""

    bid = models.OneToOneField(Bid, on_delete=models.PROTECT, related_name="takeoff_status")
    status = models.TextField()
    ready_at = models.DateTimeField(null=True, blank=True)
    ready_sha256 = models.CharField(max_length=64, blank=True, default="")

    class Meta:
        db_table = "takeoff_workbook_status"
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=sorted(TAKEOFF_STATUSES)), name="takeoff_status_valid"
            ),
            models.CheckConstraint(
                condition=~Q(status=TakeoffStatus.READY.value)
                | (Q(ready_at__isnull=False) & Q(ready_sha256__regex=r"^[0-9a-f]{64}$")),
                name="takeoff_status_ready_evidence",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.bid_id}: {self.status}"


ENTRY_WAYS = ("Measured on screen", "Manual entry", "Workbook upload", "Accepted AI proposal")


class LineEntry(Stamped):
    """8.7a "Each Takeoff Detail line records how it was entered" (B39b). A side table, so
    takeoff_detail_line is not rebuilt on SQLite (its item-reference triggers). A manual line
    that cites no drawing sheet keeps its other bid document and short reason here (8.7a
    Source). Lines saved before B39b have no row (how they were entered is not recorded)."""

    line = models.OneToOneField(
        DetailLine, on_delete=models.PROTECT, primary_key=True, related_name="entry"
    )
    way = models.TextField()
    source_document = models.TextField(blank=True, default="")
    source_reason = models.TextField(blank=True, default="")

    class Meta:
        db_table = "takeoff_line_entry"
        constraints = [
            models.CheckConstraint(
                condition=Q(way__in=sorted(ENTRY_WAYS)), name="takeoff_line_entry_way"
            ),
            models.CheckConstraint(
                condition=Q(source_document="") | ~Q(source_reason=""),
                name="takeoff_line_entry_document_reason",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.line_id}: {self.way}"


class WorkbookImport(Stamped):
    """One accepted takeoff workbook upload (8.7 "Review before anything changes"; B40).
    The uploaded file stays on the Documents page as evidence (file_id, sha256); decisions
    keeps the user's choice for each missing row (Keep | Mark superseded) and each edit
    conflict (Keep program | Use upload). A file is accepted into a bid once."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="workbook_imports")
    file_id = models.BigIntegerField()
    sha256 = models.TextField()
    cross_bid = models.BooleanField(default=False)
    decisions = models.JSONField(default=dict)
    new_item_ids = models.JSONField(default=list)

    class Meta:
        db_table = "takeoff_workbook_import"
        constraints = [
            models.UniqueConstraint(fields=["bid", "file_id"], name="takeoff_import_once"),
        ]

    def __str__(self) -> str:
        return f"{self.bid_id}: file {self.file_id}"


MARKUP_KINDS = ("Note", "Arrow", "Cloud", "Highlight", "Dimension")
CHECK_KIND = "Check"  # 8.9.2: a kept Angle, Diameter, Radius or 3-point radius
TABLE_KIND = "Table"  # 8.9.3: a frozen copy of a quantity table
ALL_MARKUP_KINDS = (*MARKUP_KINDS, CHECK_KIND, TABLE_KIND)


class SheetMarkup(Stamped):
    """B166: a markup drawn on a sheet (a note, an arrow, a cloud, a highlighted box or a
    dimension), in PDF points like a measurement. A markup is never a quantity and makes no
    takeoff line. It is never deleted: Remove marks it removed.
    TODO(design): Section 8 names no markups; added at the owner's direction (2026-12-28)."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="sheet_markups")
    sheet = models.ForeignKey(Sheet, on_delete=models.PROTECT, related_name="markups")
    kind = models.CharField(max_length=9, choices=[(k, k) for k in ALL_MARKUP_KINDS])
    # {"points": [[x, y], ...]}: 1 for a Note, 2 for the others; a Check also keeps
    # (a Table keeps its corner and {"table": what it showed})
    # {"check": "Angle" | "Diameter" | "Radius" | "3-point radius"} with 2 or 3 points
    geometry = models.JSONField()
    text = models.TextField(blank=True, default="")
    removed_by = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    removed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "takeoff_sheet_markup"
        constraints = [
            models.CheckConstraint(
                condition=Q(kind__in=sorted(ALL_MARKUP_KINDS)), name="takeoff_sheet_markup_kind"
            ),
            models.CheckConstraint(
                condition=Q(removed_at__isnull=True, removed_by__isnull=True)
                | Q(removed_at__isnull=False, removed_by__isnull=False),
                name="takeoff_sheet_markup_removed_pair",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind} on sheet {self.sheet_id}"


TABLE_COLUMNS = ("Tag", "Package", "Size", "Location")
TABLE_SCOPES = ("This sheet", "Chosen sheets", "Whole bid")


class QuantityTable(Stamped):
    """8.9.3: a quantity table placed on a sheet. Only what it covers is stored; its rows are
    worked out when it is shown (app.takeoff.quantitytables). Remove marks it removed."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="quantity_tables")
    sheet = models.ForeignKey(Sheet, on_delete=models.PROTECT, related_name="quantity_tables")
    place = models.JSONField()  # [x, y] of its top left corner as viewed, in PDF points
    columns = models.JSONField(default=list)  # of TABLE_COLUMNS
    scope = models.CharField(max_length=13, choices=[(s, s) for s in TABLE_SCOPES])
    sheets = models.JSONField(default=list)  # sheet ids, for "Chosen sheets"
    layers = models.JSONField(default=list)  # [] = every layer
    packages = models.JSONField(default=list)  # [] = every package
    tool_set = models.TextField(blank=True, default="")  # "" = any or none
    removed_by = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    removed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "takeoff_quantity_table"
        constraints = [
            models.CheckConstraint(
                condition=Q(scope__in=sorted(TABLE_SCOPES)), name="takeoff_quantity_table_scope"
            ),
            models.CheckConstraint(
                condition=Q(removed_at__isnull=True, removed_by__isnull=True)
                | Q(removed_at__isnull=False, removed_by__isnull=False),
                name="takeoff_quantity_table_removed",
            ),
        ]

    def __str__(self) -> str:
        return f"Quantity table on sheet {self.sheet_id}"


class SupersededLine(Stamped):
    """8.7 "Missing rows are never deleted; the user chooses Keep or Mark superseded" (B40).
    A side table (like LineEntry) so takeoff_detail_line is not rebuilt on SQLite. B109b:
    a line marked superseded on the line page has no import and carries the reason."""

    line = models.OneToOneField(
        DetailLine, on_delete=models.PROTECT, primary_key=True, related_name="superseded"
    )
    by_import = models.ForeignKey(
        WorkbookImport,
        on_delete=models.PROTECT,
        related_name="superseded_lines",
        null=True,
        blank=True,
    )
    reason = models.TextField(blank=True, default="")

    class Meta:
        db_table = "takeoff_superseded_line"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(by_import__isnull=False) | ~models.Q(reason=""),
                name="takeoff_superseded_has_import_or_reason",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.line_id}: superseded"


class ComponentFactor(Stamped):
    """8.3a Assemblies: "quantity = parent x factor" for one template component (B109d). A
    side table so takeoff_assembly_component keeps its columns; no row means no factor yet,
    and such a component is counted from the drawing (a reminder on the parent)."""

    component = models.OneToOneField(
        AssemblyComponent, on_delete=models.PROTECT, primary_key=True, related_name="factor"
    )
    factor = TrackedField()
    basis = models.TextField(blank=True, default="")

    class Meta:
        db_table = "takeoff_component_factor"

    def __str__(self) -> str:
        return f"{self.component_id}: factor"


class ComponentLink(Stamped):
    """8.3a "Components follow the parent": the factor a component line was made with, so
    its quantity is worked out again when the parent's raw quantity changes (B109d)."""

    line = models.OneToOneField(
        DetailLine, on_delete=models.PROTECT, primary_key=True, related_name="component_link"
    )
    factor = TrackedField()

    class Meta:
        db_table = "takeoff_component_link"

    def __str__(self) -> str:
        return f"{self.line_id}: x factor"


LEGEND_KINDS = ("Legend", "Symbol key", "Keynote")  # 8.1 step 5 (schedules: ScheduleRow)


class LegendRow(Stamped):
    """8.1 step 5 legends table: one legend, symbol-key or keynote row read from a sheet
    (by TKO-02, accepted by a person; B41a). source says where it came from. Schedule rows
    are ScheduleRow (B68b). Rows are never changed or deleted."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="legend_rows")
    sheet = models.ForeignKey(Sheet, on_delete=models.PROTECT, related_name="legend_rows")
    kind = models.CharField(max_length=10)
    tag = models.TextField()
    description = models.TextField()
    source = models.TextField()

    class Meta:
        db_table = "takeoff_legend_row"
        constraints = [
            models.CheckConstraint(
                condition=Q(kind__in=sorted(LEGEND_KINDS)), name="takeoff_legend_row_kind"
            ),
            models.CheckConstraint(
                condition=~Q(tag="") & ~Q(description="") & ~Q(source=""),
                name="takeoff_legend_row_filled",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind} {self.tag} on {self.sheet}"


# 8.4a.4 easy-to-miss checklist (B64a). Answer and disposition values as the design spells them.
EASY_APPLIES_AT = ("TakeoffPackage", "ScopeMap")
EASY_ANSWERS = ("TakenOff", "NotShown", "OutOfScope", "RFIRaised", "NotApplicable", "ReReview")
LEGEND_DISPOSITIONS = ("TakenOff", "ScopeChange", "NoQuantity", "OutOfScope")


class EasyCategoryDeleteRefused(Exception):
    """8.4a.2: Administrators may add checklist items but not remove the core ones."""


class EasyCategory(models.Model):
    """8.4a.4 easy_to_miss_category: one checklist category (EM-01 to EM-15 seeded by
    migration takeoff 0011). Company configuration, not bid data, so it is not Stamped."""

    code = models.CharField(max_length=10, primary_key=True)
    label = models.TextField()
    applies_at = models.CharField(max_length=14)
    source_cite = models.TextField()
    hint = models.TextField(blank=True, default="")
    is_core = models.BooleanField(default=True)

    class Meta:
        db_table = "easy_to_miss_category"
        constraints = [
            models.CheckConstraint(
                condition=Q(applies_at__in=sorted(EASY_APPLIES_AT)), name="easy_category_applies"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.code} {self.label}"

    def delete(self, *args: object, **kwargs: object) -> NoReturn:
        """Core rows cannot be deleted (8.4a.2); added rows are kept too, since records are
        never deleted (BidSuite rule; TODO(design): removing an added category)."""
        raise EasyCategoryDeleteRefused(f"{self.code}: checklist categories are never deleted")


class EasyAnswer(Stamped):
    """8.4a.4 easy_to_miss_answer: the answer for one package (Item ID prefix) and category.
    No row = a blank answer = Unknown (8.4a.3 rule 3). rfi_id is a T8 RFI of the same bid
    (checked in app.takeoff.checklist; composite FOREIGN KEY on PostgreSQL, migration 0011).
    ai_proposal_id names the TKO-04 review row an answer was accepted from (B64b)."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="easy_answers")
    package = models.CharField(max_length=8)
    category = models.ForeignKey(
        EasyCategory, on_delete=models.PROTECT, related_name="answers", db_column="code"
    )
    answer = models.CharField(max_length=13)
    reason = models.TextField(blank=True, default="")
    sheets_reviewed = models.TextField(blank=True, default="")
    rfi_id = models.TextField(null=True, blank=True)  # noqa: DJ001 (8.4a.4 FK to rfi)
    checked_by = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    checked_at = models.DateTimeField(null=True, blank=True)
    ai_proposal_id = models.TextField(blank=True, default="")

    class Meta:
        db_table = "easy_to_miss_answer"
        constraints = [
            models.UniqueConstraint(
                fields=["bid", "package", "category"], name="easy_answer_one_per_category"
            ),
            models.CheckConstraint(
                condition=Q(answer__in=sorted(EASY_ANSWERS)), name="easy_answer_value"
            ),
            models.CheckConstraint(
                condition=~Q(answer__in=["NotApplicable", "OutOfScope"]) | ~Q(reason=""),
                name="easy_answer_reason",
            ),
            models.CheckConstraint(
                condition=~Q(answer="NotShown") | ~Q(sheets_reviewed=""),
                name="easy_answer_sheets",
            ),
            models.CheckConstraint(
                condition=~Q(answer="RFIRaised") | Q(rfi_id__isnull=False), name="easy_answer_rfi"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.package} {self.category_id}: {self.answer}"


class EasyDismissal(Stamped):
    """A TKO-04 candidate the estimator dismissed, with the reason (8.4a.3 rule 5; B64b).
    It changes no answer. TODO(design): 8.4a.4 has no table for a dismissal's reason; this
    side table keeps it with the review row it came from (ai_proposal_id)."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    package = models.CharField(max_length=8)
    category = models.ForeignKey(
        EasyCategory, on_delete=models.PROTECT, related_name="+", db_column="code"
    )
    description = models.TextField()
    reason = models.TextField()
    ai_proposal_id = models.TextField()

    class Meta:
        db_table = "easy_to_miss_dismissal"
        constraints = [
            models.CheckConstraint(condition=~Q(reason=""), name="easy_dismissal_reason"),
            models.UniqueConstraint(fields=["ai_proposal_id"], name="easy_dismissal_once"),
        ]

    def __str__(self) -> str:
        return f"{self.package} {self.category_id}: dismissed"


class EasyItem(Stamped):
    """8.4a.4 easy_to_miss_item: an Item ID linked to a TakenOff answer (6.2 composite FK)."""

    answer = models.ForeignKey(EasyAnswer, on_delete=models.PROTECT, related_name="items")
    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="+")
    item_id = models.TextField()
    item = models.ForeignObject(
        "core.Item",
        on_delete=models.PROTECT,
        related_name="+",
        from_fields=("bid", "item_id"),
        to_fields=("bid", "item_id"),
    )

    class Meta:
        db_table = "easy_to_miss_item"
        constraints = [
            models.UniqueConstraint(fields=["answer", "item_id"], name="easy_item_once"),
        ]

    def __str__(self) -> str:
        return f"{self.answer_id}: {self.item_id}"


class LegendDisposition(Stamped):
    """8.4a.4 disposition of a legends-table row (8.4a.3 rule 4). A side table, not columns on
    takeoff_legend_row: legend rows are never changed and a new column would rebuild the
    table on SQLite. TakenOff lists Item IDs; ScopeChange links an Assumptions row or a T8
    RFI; NoQuantity and OutOfScope need a reason."""

    row = models.OneToOneField(
        LegendRow, on_delete=models.PROTECT, primary_key=True, related_name="disposition"
    )
    disposition = models.CharField(max_length=11)
    reason = models.TextField(blank=True, default="")
    item_ids = models.JSONField(default=list)
    assumption = models.ForeignKey(
        TakeoffAssumption, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    rfi_id = models.TextField(blank=True, default="")

    class Meta:
        db_table = "takeoff_legend_disposition"
        constraints = [
            models.CheckConstraint(
                condition=Q(disposition__in=sorted(LEGEND_DISPOSITIONS)),
                name="legend_disposition_value",
            ),
            models.CheckConstraint(
                condition=~Q(disposition__in=["NoQuantity", "OutOfScope"]) | ~Q(reason=""),
                name="legend_disposition_reason",
            ),
            models.CheckConstraint(
                condition=~Q(disposition="ScopeChange")
                | Q(assumption__isnull=False)
                | ~Q(rfi_id=""),
                name="legend_disposition_scope_link",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.row_id}: {self.disposition}"


class SpecSection(Stamped):
    """8.3c specification register: one accepted TKO-05 section row (B80a). doc_id is the T2
    Document ID of the specification file (FOREIGN KEY (bid_id, doc_id) REFERENCES document
    on PostgreSQL, migration 0013). pages: the cited page numbers; products: [{text, page}];
    requirements: [{kind Testing / Inspection / Submittal, text, page}]. source names the
    accepted review row's citations. Rows are never changed or deleted."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="spec_sections")
    section_number = models.TextField()
    title = models.TextField()
    doc_id = models.TextField()
    pages = models.JSONField(default=list)
    products = models.JSONField(default=list)
    requirements = models.JSONField(default=list)
    accepted_by = models.ForeignKey("core.User", on_delete=models.PROTECT, related_name="+")
    source = models.TextField()

    class Meta:
        db_table = "spec_section"
        constraints = [
            models.CheckConstraint(
                condition=~Q(section_number="") & ~Q(title="") & ~Q(doc_id="") & ~Q(source=""),
                name="spec_section_filled",
            ),
            models.UniqueConstraint(
                fields=["bid", "doc_id", "section_number"], name="spec_section_once"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.section_number} {self.title}"


COMPARISON_STATUSES = ("Waiting", "Done", "Failed")


class SheetComparison(Stamped):
    """8.9.5 (T16d): one comparison of what is drawn on a sheet and on the one it replaced. The
    worker fills it. matrix is [a, b, c, d, e, f] as text: it takes the old sheet's PDF points
    to the new sheet's. pairs holds the two places a person gave to line them up, or null. The
    newest Done row is the one in use."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="sheet_comparisons")
    old_sheet = models.ForeignKey(Sheet, on_delete=models.PROTECT, related_name="+")
    new_sheet = models.ForeignKey(Sheet, on_delete=models.PROTECT, related_name="comparisons")
    pairs = models.JSONField(null=True, blank=True)
    status = models.CharField(max_length=7, default="Waiting")
    note = models.TextField(blank=True, default="")
    matrix = models.JSONField(null=True, blank=True)
    how = models.TextField(blank=True, default="")

    class Meta:
        db_table = "takeoff_sheet_comparison"
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=sorted(COMPARISON_STATUSES)), name="takeoff_compare_status"
            ),
            models.CheckConstraint(
                condition=~Q(status="Done") | Q(matrix__isnull=False), name="takeoff_compare_done"
            ),
        ]

    def __str__(self) -> str:
        return f"comparison {self.pk} of {self.new_sheet}"


CHANGE_SOURCES = ("Text", "Image", "Lines")
CHANGE_KINDS = ("Added", "Removed", "Changed")
CHANGE_STATUSES = ("Proposed", "Accepted", "Edited", "Dismissed")


class SheetChange(Stamped):
    """8.3c sheet change list (B80b): one row of a revised sheet's change list, kept with the
    revision record (old_sheet replaced by new_sheet with the revision tag). source Text rows
    come from the word-by-word text-layer comparison (no AI); source Lines rows from the
    comparison of what is drawn (no AI; T16d, SheetComparison); source Image rows from TKO-06,
    with the ai_call_log ID and the review row (ai_proposal_id "ai_review_row:<pk>"). x0, y0,
    x1, y1 are the change's box in PDF points (text, as Measurement.geometry): on the new
    sheet, or on the old sheet for removed text (a Lines row is always on the new sheet).
    item_ids are the affected Item IDs. edited
    holds the Estimator's edit (kind, text_before, text_after, location, item_ids); the
    proposal itself is never changed. Rows are never deleted."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="sheet_changes")
    old_sheet = models.ForeignKey(Sheet, on_delete=models.PROTECT, related_name="+")
    new_sheet = models.ForeignKey(Sheet, on_delete=models.PROTECT, related_name="changes")
    revision = models.TextField()
    row_no = models.PositiveIntegerField()
    source = models.CharField(max_length=5, choices=[(s, s) for s in CHANGE_SOURCES])
    kind = models.CharField(max_length=7, choices=[(k, k) for k in CHANGE_KINDS])
    text_before = models.TextField(blank=True, default="")
    text_after = models.TextField(blank=True, default="")
    location = models.TextField(blank=True, default="")
    x0 = models.TextField()
    y0 = models.TextField()
    x1 = models.TextField()
    y1 = models.TextField()
    item_ids = models.JSONField(default=list, blank=True)
    ai_call_log_id = models.PositiveBigIntegerField(null=True, blank=True)
    ai_proposal_id = models.TextField(blank=True, default="")
    status = models.CharField(
        max_length=9, choices=[(s, s) for s in CHANGE_STATUSES], default="Proposed"
    )
    edited = models.JSONField(null=True, blank=True)
    decided_by = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "sheet_change"
        constraints = [
            models.UniqueConstraint(fields=["new_sheet", "row_no"], name="sheet_change_row"),
            models.CheckConstraint(
                condition=Q(source__in=sorted(CHANGE_SOURCES)), name="sheet_change_source"
            ),
            models.CheckConstraint(
                condition=Q(kind__in=sorted(CHANGE_KINDS)), name="sheet_change_kind"
            ),
            models.CheckConstraint(
                condition=Q(status__in=sorted(CHANGE_STATUSES)), name="sheet_change_status"
            ),
            models.CheckConstraint(
                condition=Q(
                    source__in=("Lines", "Text"), ai_call_log_id__isnull=True, ai_proposal_id=""
                )
                | Q(source="Image", ai_call_log_id__isnull=False) & ~Q(ai_proposal_id=""),
                name="sheet_change_image_from_tko06",
            ),
            models.CheckConstraint(
                condition=Q(kind="Added") | ~Q(text_before=""), name="sheet_change_old_text"
            ),
            models.CheckConstraint(
                condition=Q(kind="Removed") | ~Q(text_after=""), name="sheet_change_new_text"
            ),
            models.CheckConstraint(
                condition=Q(status="Proposed", decided_by__isnull=True, decided_at__isnull=True)
                | (~Q(status="Proposed") & Q(decided_by__isnull=False, decided_at__isnull=False)),
                name="sheet_change_decided_who_and_when",
            ),
            models.CheckConstraint(
                condition=Q(status="Edited", edited__isnull=False)
                | (~Q(status="Edited") & Q(edited__isnull=True)),
                name="sheet_change_edited",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.new_sheet} change {self.row_no}: {self.kind} ({self.status})"


REASONABLENESS_KINDS = ("Floor finish area", "Wall area", "Concrete volume")


class ReasonablenessCheck(Stamped):
    """8.4 Reasonableness (B109e): the listed lines' quantity compared with a reference the
    estimator works out from the drawings (floor plan area, wall length x height, footprint
    x thickness). Never deleted; a variance over 5% needs an explanation."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="reasonableness_checks")
    kind = models.CharField(max_length=20)
    item_ids = models.JSONField(default=list)
    reference = TrackedField()
    reference_basis = models.TextField()
    explanation = models.TextField(blank=True, default="")

    class Meta:
        db_table = "takeoff_reasonableness_check"
        constraints = [
            models.CheckConstraint(
                condition=Q(kind__in=REASONABLENESS_KINDS), name="reasonableness_kind"
            ),
            models.CheckConstraint(
                condition=~Q(reference_basis=""), name="reasonableness_has_basis"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.bid_id}: {self.kind} check {self.pk}"


class FeedSetting(Stamped):
    """8.9.4 Takeoff data feed: the company setting, on or off. Every save is a new version;
    with none saved the security profile decides (app.takeoff.feed.is_on)."""

    version = models.PositiveIntegerField(unique=True)
    on = models.BooleanField()
    reason = models.TextField()

    class Meta:
        db_table = "takeoff_feed_setting"
        constraints = [
            models.CheckConstraint(condition=~Q(reason=""), name="takeoff_feed_setting_why"),
        ]

    def __str__(self) -> str:
        return f"Takeoff data feed {'on' if self.on else 'off'} (v{self.version})"


class FeedToken(Stamped):
    """8.9.4: one person's private address of one bid's takeoff lines. Only the token's SHA-256
    is stored; it is revoked, never deleted."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="feed_tokens")
    label = models.TextField()  # what it is for, in the person's words
    token_hash = models.CharField(max_length=64, unique=True)
    revoked_by = models.ForeignKey(
        "core.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "takeoff_feed_token"
        constraints = [
            models.CheckConstraint(condition=~Q(label=""), name="takeoff_feed_token_label"),
            models.CheckConstraint(
                condition=Q(revoked_at__isnull=True, revoked_by__isnull=True)
                | Q(revoked_at__isnull=False, revoked_by__isnull=False),
                name="takeoff_feed_token_revoked",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.label} (feed address {self.pk})"


class LinkedTotal(Stamped):
    """8.9.4 Linked total: the Estimate line (T5) of item_id takes the sum of the takeoff lines
    that meet this filter, in place of one Item ID's quantity. "" in a part of the filter means
    any; at least one part besides the unit is set (description and unit: owner, 2026-12-30).
    Turned off, never deleted; every change is change-logged."""

    bid = models.ForeignKey(Bid, on_delete=models.PROTECT, related_name="linked_totals")
    item_id = models.TextField()
    item = models.ForeignObject(
        "core.Item",
        on_delete=models.PROTECT,
        related_name="+",
        from_fields=("bid", "item_id"),
        to_fields=("bid", "item_id"),
    )
    description = models.TextField(blank=True, default="")
    package = models.TextField(blank=True, default="")
    tag = models.TextField(blank=True, default="")
    location = models.TextField(blank=True, default="")
    layer = models.TextField(blank=True, default="")
    unit = models.TextField(blank=True, default="")
    priced_per = models.TextField(blank=True, default="")  # the Estimate line's own unit
    on = models.BooleanField(default=True)

    class Meta:
        db_table = "takeoff_linked_total"
        constraints = [
            models.UniqueConstraint(fields=["bid", "item_id"], name="takeoff_linked_total_one"),
            models.CheckConstraint(
                condition=~Q(description="", package="", tag="", location="", layer=""),
                name="takeoff_linked_total_filter",
            ),
        ]

    def __str__(self) -> str:
        return f"Linked total of {self.item_id}"
