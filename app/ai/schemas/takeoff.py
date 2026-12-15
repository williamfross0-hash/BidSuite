"""Response schemas of the takeoff AI tasks TKO-01 to TKO-06 (design 8.1 steps 3, 5 and 6,
8.4a.3 rule 5, 8.3c, 10.2a "Schemas"; blocks B41a, B41b, B64b, B80a and B80b).

TKO-01 rows carry the sheet register columns TKO-01 reads from a title block (8.1 step 3:
sheet number, title, discipline, revision, date); TKO-02 rows carry the legends table
columns (8.1 step 5: legends, symbol keys, schedules and keynotes), and a scope-changing
note comes back as a proposed takeoff assumption or T8 RFI.

TODO(design): 8.1 names the TKO-01 / TKO-02 outputs but no row fields; the fields here are
the columns of the records they fill (app.takeoff Sheet, LegendRow, ScheduleRow).
"""

from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.ai.schemas import CitationOut, TaskOutput, TrackedOut
from app.ai.schemas.estimating import ConflictRfi


class SheetReadRow(BaseModel):
    """One sheet's title block as TKO-01 read it. sheet_id is the register row it reads;
    sheet_date is an ISO date, or null when the title block gives none (Unknown)."""

    sheet_id: int
    sheet_number: str = ""
    title: str = ""
    discipline: str = ""
    revision: str = ""
    sheet_date: str | None = None
    citations: list[CitationOut] = Field(default_factory=list)


class SheetReadOut(TaskOutput):
    sheets: list[SheetReadRow] = Field(default_factory=list)


LEGEND_KINDS = ("Legend", "Symbol key", "Keynote")
SCHEDULE = "Schedule"
SCOPE_NOTE = "Scope note"


class LegendItem(BaseModel):
    """One item TKO-02 read from the sheet. A Legend, Symbol key or Keynote row goes to the
    legends table; a Schedule row (schedule_title, tag, quantity) to the schedule rows; a
    Scope note proposes an assumption (assumption text) or an RFI (rfi), not both."""

    kind: Literal["Legend", "Symbol key", "Keynote", "Schedule", "Scope note"]
    tag: str = ""
    description: str
    schedule_title: str = ""
    quantity: TrackedOut = Field(default_factory=TrackedOut)
    assumption: str = ""
    rfi: ConflictRfi | None = None
    citations: list[CitationOut] = Field(default_factory=list)


class LegendOut(TaskOutput):
    items: list[LegendItem] = Field(default_factory=list)


class CountBox(BaseModel):
    """One counted item's bounding box on the supplied page image, in image pixels from the
    image's top-left corner (B41b; 10.2a "bounding boxes")."""

    x0: int
    y0: int
    x1: int
    y1: int


class SymbolCount(BaseModel):
    """TKO-03 (template 1.1): the proposed count of one legend symbol on the sheet, one box
    per item (8.1 step 6). count is recomputed by the program as the number of boxes
    (tkocount.recount). notes: how many items were left out as existing, (E) or to be
    demolished, and why (8.4b "New work only").

    TODO(design): 10.2a names the TKO-03 schema's parts (counts per legend entry, boxes,
    citations, missing_inputs) but no field names: tag and description are the Count
    measurement's columns; count, boxes and notes are as named here."""

    tag: str
    description: str = ""
    count: int = 0
    boxes: list[CountBox] = Field(default_factory=list)
    notes: str = ""
    citations: list[CitationOut] = Field(default_factory=list)


class CountOut(TaskOutput):
    counts: list[SymbolCount] = Field(default_factory=list)


class EasyCandidate(BaseModel):
    """TKO-04 (B64b): one easy-to-miss candidate for one package and category (8.4a.3 rule
    5). The person accepts it as a new takeoff line (description, method, unit, quantity:
    the Takeoff Detail columns), as a T8 RFI (rfi), or dismisses it with a reason.

    TODO(design): 8.4a.3 rule 5 names the TKO-04 output ("candidates per category, with page
    citations") but no fields: package and code are the easy_to_miss_answer keys; the rest
    are the takeoff line's and the RFI's columns."""

    package: str
    code: str
    description: str
    method: str = ""
    unit: str = ""
    quantity: TrackedOut = Field(default_factory=TrackedOut)
    rfi: ConflictRfi | None = None
    citations: list[CitationOut] = Field(default_factory=list)


class EasyScanOut(TaskOutput):
    candidates: list[EasyCandidate] = Field(default_factory=list)


class SpecPageText(BaseModel):
    """A product or material a section names, or (with kind) a testing, inspection or
    submittal requirement, with the page it is on (8.3c "each with its page")."""

    text: str
    page: int


class SpecRequirement(SpecPageText):
    kind: Literal["Testing", "Inspection", "Submittal"]


class SpecSectionRow(BaseModel):
    """TKO-05 (B80a, 8.3c). kind Section: one specification section for the register
    (spec_section columns: section number, title, products, requirements; its pages are the
    page citations). kind Line: the section for a takeoff line whose Material/Spec Ref is
    blank (item_id), citing the section text.

    TODO(design): 8.3c names the spec_section columns, not the TKO-05 field names; kind tells
    the two proposals apart (one schema per task, 10.2a)."""

    kind: Literal["Section", "Line"] = "Section"
    section_number: str
    title: str = ""
    products: list[SpecPageText] = Field(default_factory=list)
    requirements: list[SpecRequirement] = Field(default_factory=list)
    item_id: str = ""
    citations: list[CitationOut] = Field(default_factory=list)


class SpecOut(TaskOutput):
    sections: list[SpecSectionRow] = Field(default_factory=list)


class SheetChangeRow(BaseModel):
    """TKO-06 (B80b, 8.3c): one clouded or redrawn change between the old and the new page
    image. kind Added, Removed or Changed; text_before and text_after describe the drawing
    before and after (Removed needs before, Added needs after, Changed both); location is
    where it is on the new sheet in words; box is its place on the new sheet's image (pixels
    from the top-left); item_ids are the Item IDs it may affect.

    TODO(design): 8.3c names the sheet_change columns, not the TKO-06 field names."""

    kind: Literal["Added", "Removed", "Changed"]
    text_before: str = ""
    text_after: str = ""
    location: str
    box: CountBox
    item_ids: list[str] = Field(default_factory=list)
    citations: list[CitationOut] = Field(default_factory=list)

    @model_validator(mode="after")
    def _texts(self) -> SheetChangeRow:
        if self.kind != "Added" and not self.text_before.strip():
            raise ValueError("text_before is needed for a removed or changed item")
        if self.kind != "Removed" and not self.text_after.strip():
            raise ValueError("text_after is needed for an added or changed item")
        if not self.location.strip():
            raise ValueError("location on the new sheet is needed")
        return self


class SheetChangeOut(TaskOutput):
    changes: list[SheetChangeRow] = Field(default_factory=list)
