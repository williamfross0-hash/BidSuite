"""The T12 release checklist grid (block B25a; design 7.4c T12, 11.6 grids).

The Product 3 Word "T12. Release checklist" on the B19a grid engine: its 8 headers word
for word in Word order (Appendix B Q24). The 21 rows are seeded (release.seed); rows are
never added here. A result is saved only through release.record_check(), which sets
Checked By and Date to the person and the day; Check and Reopened By are read-only. The
7.4c extension na_reason is a row-form input, not exported. The grid shows the bid's
latest version only (7.4c version_id: "the release is per bid version").
"""

from typing import Any

from app.core.models import User
from app.estimating import release
from app.estimating.grids import Column, Grid, GridInputError, register
from app.estimating.models import T12_RESULTS, Bid, ReleaseCheck

SET = "Set when the result is recorded (the person and the day)"


def _text(row: ReleaseCheck) -> str:
    return row.check_text


def _by(row: ReleaseCheck) -> str:
    return "" if row.checked_by is None else row.checked_by.username


def _date(row: ReleaseCheck) -> str:
    return "" if row.check_date is None else row.check_date.isoformat()


def _reopened(row: ReleaseCheck) -> str:
    return "" if row.reopened_by_change_id is None else str(row.reopened_by_change_id)


def _scope(bid: Bid) -> dict[str, Any]:
    return {"version": release.latest_version(bid)}


def save(bid: Bid, user: User, check_id: str, values: dict[str, Any], row: Any) -> ReleaseCheck:
    if row is None:
        raise GridInputError({"check_id": "the 21 release checks are seeded; none is added"})
    return release.record_check(
        bid,
        check_id,
        result=values["result"],
        by=user,
        evidence=values["evidence"],
        na_reason=values["na_reason"],
        evidence_required=values["evidence_required"],
    )


def load() -> None:
    """Called by apps.py; the grid is registered when this module is imported."""


GRID = register(
    Grid(
        key="release",
        template="T12",
        title="Release checklist",
        model=ReleaseCheck,
        save=save,
        scope=_scope,
        prefetch=("checked_by", "evidence"),
        columns=(
            Column("check_id", "Check ID", required=True),
            Column("check_text", "Check", "formula", formula="Seeded (7.4c)", read=_text),
            Column("evidence_required", "Evidence Required"),
            Column("result", "Result (Pass/Fail/N/A)", "choice", T12_RESULTS),
            Column("evidence", "Evidence Reference", "file"),
            Column("checked_by", "Checked By", "formula", formula=SET, read=_by),
            Column("check_date", "Date", "formula", formula=SET, read=_date),
            Column(
                "reopened_by_change",
                "Reopened By (Change ID)",
                "formula",
                formula="Set when a change reopens the check (7.3)",
                read=_reopened,
            ),
            Column("na_reason", "N/A reason", listed=False, export=False),
        ),
    )
)
