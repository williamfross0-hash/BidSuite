"""Response schemas of the takeoff AI tasks TKO-01 and TKO-02 (design 8.1 steps 3 and 5,
10.2a "Schemas"; block B41a).

TKO-01 rows carry the sheet register columns TKO-01 reads from a title block (8.1 step 3:
sheet number, title, discipline, revision, date); TKO-02 rows carry the legends table
columns (8.1 step 5: legends, symbol keys, schedules and keynotes), and a scope-changing
note comes back as a proposed takeoff assumption or T8 RFI.

TODO(design): 8.1 names the TKO-01 / TKO-02 outputs but no row fields; the fields here are
the columns of the records they fill (app.takeoff Sheet, LegendRow, ScheduleRow).
"""

from typing import Literal

from pydantic import BaseModel, Field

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
