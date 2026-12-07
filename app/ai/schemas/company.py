"""Response schema of CFG-01 Company setup draft (design 7.2, 4D.7 6, 10.2a "Schemas"; B29c).

Each proposal names the field it would fill (7.2) and carries the value as text: the target
record is the Defaults page's DefaultSetting, whose value is the text Appendix B gives (B15a
plan Q3). A proposal is Not verified until the Administrator accepts it (10.4 4).

TODO(design): 7.2 "proposed company values and template changes": no record or apply rule
is named for a template change, so this schema carries company values only.
"""

from pydantic import BaseModel, Field

from app.ai.schemas import CitationOut, TaskOutput


class SetupRow(BaseModel):
    """One proposed company value: field_key = the Appendix B ID it would fill (Q1..Q55,
    PD-01..PD-17); value = the proposed text; basis = why, in plain words; citations =
    "notes" (the Administrator's notes) or the setting it was read from."""

    field_key: str
    value: str
    basis: str = ""
    citations: list[CitationOut] = Field(default_factory=list)


class SetupOut(TaskOutput):
    """CFG-01: the proposals, plus missing_inputs for every value it could not propose."""

    proposals: list[SetupRow] = Field(default_factory=list)
