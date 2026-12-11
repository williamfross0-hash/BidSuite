"""The graded report of the AI evaluation kit, as Markdown and JSON (design 10.7; B69b1).

markdown(report) and as_json(report) write the same content: the connector graded, the
summary per group (the 10.7 evidence list: title-block fields, legend tags, notes and
keynotes, schedules, counts, marks within 1/2 inch, planted easy-to-miss items, Ask AI
answers), the failed calls, and every graded item with what was expected and what came back.

Marking (CUI marking guide, handoff standing rules): a non-empty report.banner (the bid's
marking, 4C; rawdata.banner) is printed in bold capitals at the top and the bottom of the
Markdown and stored in the JSON. The evaluation bid holds SAMPLE data only, so its banner is
normally empty.
TODO(design): the guide's designation block and ITAR/EAR notice need fields BidSuite does not
hold (category codes, dissemination, POC, export flag); recommended: a contract block that
adds them and a shared marking builder for every export.
TODO(design): 10.7 names the report's formats and place but not its layout: the layout here.
"""

import json
from collections import Counter
from dataclasses import asdict, dataclass, field

GROUPS = (
    "Title-block fields",
    "Legend tags",
    "Notes and keynotes",
    "Schedules",
    "Counts",
    "Marks within 1/2 inch",
    "Easy-to-miss items",
    "Ask AI answers",
)
REAL_DRAWINGS = (
    "These are clean, computer-drawn SAMPLE sheets: the result does not show that the model "
    "will do as well on real drawings (10.7). Treat AI counts as a cross-check, AI mark "
    "positions as unverified and AI citations as claims to check (8.4b)."
)


@dataclass(frozen=True)
class Graded:
    """One graded item: the sample, the task, the 10.7 group, what was expected and got."""

    sample: str
    task: str
    group: str
    item: str
    expected: str
    got: str
    correct: bool


@dataclass(frozen=True)
class Failure:
    """A call that gave no gradable answer (refused, failed its schema, service error)."""

    sample: str
    task: str
    message: str


@dataclass(frozen=True)
class EvalReport:
    connector: str
    service: str
    model: str
    started: str  # ISO date-time
    finished: str
    calls: int
    graded: tuple[Graded, ...] = ()
    failures: tuple[Failure, ...] = ()
    banner: str = ""
    narrowed: tuple[str, ...] = field(default=())  # --only, --no-tko04, --no-chat as given


def summary(report: EvalReport) -> dict[str, tuple[int, int]]:
    """Group -> (correct, graded), in the 10.7 order, for the groups that were graded."""
    right = Counter(g.group for g in report.graded if g.correct)
    total = Counter(g.group for g in report.graded)
    return {g: (right[g], total[g]) for g in GROUPS if total[g]}


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def markdown(report: EvalReport) -> str:
    edge = [f"**{report.banner.upper()}**", ""] if report.banner else []
    lines = [
        *edge,
        "# AI evaluation report (SAMPLE drawings)",
        "",
        f"- Connector: {report.connector} ({report.service}, model {report.model})",
        f"- Run: {report.started} to {report.finished}; {report.calls} calls",
        f"- Narrowed by: {', '.join(report.narrowed) or 'nothing (full run)'}",
        "",
        REAL_DRAWINGS,
        "",
        "## Summary",
        "",
        "| Group | Correct | Graded |",
        "|---|---|---|",
        *[f"| {g} | {r} | {t} |" for g, (r, t) in summary(report).items()],
        "",
        "## Failed calls",
        "",
        *([f"- {f.sample} {f.task}: {_cell(f.message)}" for f in report.failures] or ["None."]),
        "",
        "## Graded items",
        "",
        "| Sample | Task | Group | Item | Expected | Got | Result |",
        "|---|---|---|---|---|---|---|",
        *[
            f"| {g.sample} | {g.task} | {g.group} | {_cell(g.item)} | {_cell(g.expected)} | "
            f"{_cell(g.got)} | {'Correct' if g.correct else 'Wrong'} |"
            for g in report.graded
        ],
    ]
    if report.banner:
        lines += ["", f"**{report.banner.upper()}**"]
    return "\n".join(lines) + "\n"


def as_json(report: EvalReport) -> bytes:
    data = asdict(report)
    data["summary"] = {g: {"correct": r, "graded": t} for g, (r, t) in summary(report).items()}
    data["note"] = REAL_DRAWINGS
    return json.dumps(data, indent=2, ensure_ascii=False).encode()
