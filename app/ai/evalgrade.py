"""Grading of AI answers on the evaluation kit's SAMPLE drawings against their keys (design
10.7; B69b1). Each function takes one task's validated payload (as JSON data) for one
sample and returns the graded items; nothing is written and no row is accepted.

- TKO-01: the five title-block fields (8.1 step 3), compared ignoring case and spacing.
- TKO-02: every legend tag (a Legend, Symbol key or Keynote row with that tag), every note
  or keynote (its key phrase in any row's text) and every schedule row (title, tag, quantity).
- TKO-03: per symbol, the count (new work only) and the marks: box centres in points paired
  with the key's positions by the 8.4b maximum matching within 1/2 inch (tkochecks._pair).
- TKO-04: every planted easy-to-miss category among the candidates' codes.
- CHAT-01: the answer matches the question's pattern.

TODO(design): 10.7 does not say how an item is graded: the rules above. Extra rows the model
returns (tags or candidates not in the key) are not graded.
"""

import re
from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Any

from app.ai.evaldrawings import Question, Sample, Symbol
from app.ai.schemas.takeoff import LEGEND_KINDS
from app.ai.tkochecks import _pair
from app.exports.evalreport import Graded

FIELDS = ("sheet_number", "title", "discipline", "revision", "sheet_date")


def _plain(value: object) -> str:
    return " ".join(str(value if value is not None else "").split()).casefold()


def _item(s: Sample, task: str, group: str, item: str, expected: object, got: object) -> Graded:
    want, have = _plain(expected), _plain(got)
    return Graded(s.sample_id, task, group, item, str(expected), str(got), want == have)


def tko01(s: Sample, row: Mapping[str, Any] | None) -> list[Graded]:
    row = row or {}
    return [
        _item(s, "TKO-01", "Title-block fields", f, getattr(s, f), row.get(f, "")) for f in FIELDS
    ]


def _text(row: Mapping[str, Any]) -> str:
    rfi = row.get("rfi") or {}
    parts = [row.get("tag"), row.get("description"), row.get("assumption"), *rfi.values()]
    return " ".join(str(p) for p in parts if p)


def tko02(s: Sample, payload: Mapping[str, Any] | None) -> list[Graded]:
    rows: Sequence[Mapping[str, Any]] = (payload or {}).get("items", [])
    out = []
    legend = {_plain(r.get("tag")) for r in rows if r.get("kind") in LEGEND_KINDS}
    for y in s.symbols:
        hit = _plain(y.tag) in legend
        out.append(Graded(s.sample_id, "TKO-02", "Legend tags", y.description, y.tag,
                          y.tag if hit else "not found", hit))  # fmt: skip
    texts = [_plain(_text(r)) for r in rows]
    for note, phrase in s.notes:
        hit = any(_plain(phrase) in t for t in texts)
        out.append(Graded(s.sample_id, "TKO-02", "Notes and keynotes", note, phrase,
                          phrase if hit else "not found", hit))  # fmt: skip
    for title, tag, qty in s.schedule:
        kind = [r for r in rows if r.get("kind") == "Schedule"]
        found = [r for r in kind if _plain(r.get("tag")) == _plain(tag)]
        value = (found[0].get("quantity") or {}).get("value") if found else None
        got = "not found" if not found else f"{found[0].get('schedule_title', '')} {tag} {value}"
        ok = bool(found) and value is not None and Decimal(str(value)) == qty
        out.append(Graded(s.sample_id, "TKO-02", "Schedules", f"{title} {tag}", str(qty), got, ok))
    return out


def _centre(box: Mapping[str, Any], scale: int) -> tuple[Decimal, Decimal]:
    x = (Decimal(box["x0"]) + Decimal(box["x1"])) / 2 / scale
    y = (Decimal(box["y0"]) + Decimal(box["y1"])) / 2 / scale
    return x, y


def tko03(s: Sample, y: Symbol, row: Mapping[str, Any] | None, scale: int = 2) -> list[Graded]:
    """row: the payload's count row for this symbol (None = no row). scale: page-image
    pixels per point (tkotasks.IMAGE_SCALE)."""
    boxes = list((row or {}).get("boxes", []))
    count = len(boxes) if row else None  # 10.4 3: the count is the number of boxes
    out = [Graded(s.sample_id, "TKO-03", "Counts", y.tag, str(len(y.new)),
                  "no row" if count is None else str(count), count == len(y.new))]  # fmt: skip
    marks = [_centre(b, scale) for b in boxes]
    matched = len(marks) - len(_pair(marks, list(y.new)))
    group = "Marks within 1/2 inch"
    for n in range(1, len(y.new) + 1):
        ok = n <= matched
        out.append(Graded(s.sample_id, "TKO-03", group, f"{y.tag} item {n}",
                          "a mark within 1/2 inch", "matched" if ok else "none", ok))  # fmt: skip
    for n in range(matched + 1, len(marks) + 1):
        out.append(Graded(s.sample_id, "TKO-03", group, f"{y.tag} extra {n}",
                          "no mark", "a mark with no item within 1/2 inch", False))  # fmt: skip
    return out


def tko04(s: Sample, payload: Mapping[str, Any] | None) -> list[Graded]:
    rows: Sequence[Mapping[str, Any]] = (payload or {}).get("candidates", [])
    codes = {_plain(r.get("code")) for r in rows}
    return [
        Graded(s.sample_id, "TKO-04", "Easy-to-miss items", code, code,
               code if _plain(code) in codes else "not found", _plain(code) in codes)
        for code in s.easy
    ]  # fmt: skip


def chat(q: Question, answer: str | None) -> Graded:
    ok = answer is not None and re.search(q.pattern, answer, re.IGNORECASE) is not None
    return Graded("Ask AI", "CHAT-01", "Ask AI answers", q.text, q.pattern,
                  "no answer" if answer is None else answer, ok)  # fmt: skip
