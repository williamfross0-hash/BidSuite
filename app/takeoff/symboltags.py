"""The tag printed beside a symbol, and the legend, from the sheet's own lettering (design
8.9.5; T16g, BS-116). No AI. A scanned sheet has no lettering, so its places have no tags.

Two symbols with the same picture can be different items: only the tag tells a VAV-1 from a
VAV-2. beside() gives each place the tag nearest to it, one place to a tag, first of all where
the boxed symbol has its own. in_legend() tells the places that stand in a legend, which shows
a symbol and is not one to count. Both only sort the places for the person, who sees them all.

TODO(design): 8.9.5 does not say what a tag or a legend looks like. A tag is one to six capital
letters, then a number, with "(E)" and the like after it (TAG, NOTE); a legend is the lines of
lettering that run on below a heading of LEGEND or SYMBOLS (HEADING, LINE, ASIDE).
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass

TAG = re.compile(r"[A-Z]{1,6}[-./]?\d{1,4}[A-Z]?(-\d{1,4}[A-Z]?)?")
NOTE = re.compile(r"\([A-Z]{1,4}\)")
HEADING = re.compile(r"(LEGENDS?|SYMBOLS?):?")
SPOT = 4.0  # points: a tag this near the place where the boxed symbol has its own is the same one
NEAREST = 12.0  # points: a small symbol's tag may stand this far off; a larger one's its own size
LINE, ASIDE = 4.0, 60.0  # a legend's next line, in heights of its lettering; how far left symbols
Box = tuple[float, float, float, float]


@dataclass(frozen=True)
class Text:
    text: str
    box: Box


def _gap(a: Box, b: Box) -> float:
    dx = max(a[0] - b[2], b[0] - a[2], 0.0)
    dy = max(a[1] - b[3], b[1] - a[3], 0.0)
    return float((dx * dx + dy * dy) ** 0.5)


def _joined(a: Box, b: Box) -> Box:
    return min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])


def _after(a: Text, b: Text) -> bool:
    """b follows a on the same line, a space or so away."""
    height = a.box[3] - a.box[1]
    level = abs((a.box[1] + a.box[3]) - (b.box[1] + b.box[3])) < height
    return level and -1 <= b.box[0] - a.box[2] <= max(height, 2.0)


def tags(words: Sequence[Text]) -> list[Text]:
    found = []
    for n, word in enumerate(words):
        text = word.text.strip(".,;:")
        if not TAG.fullmatch(text):
            continue
        nxt = words[n + 1] if n + 1 < len(words) else None
        if nxt is not None and NOTE.fullmatch(nxt.text) and _after(word, nxt):
            found.append(Text(f"{text} {nxt.text}", _joined(word.box, nxt.box)))
        else:
            found.append(Text(text, word.box))
    return found


def _spot(symbol: Box, tag: Box) -> tuple[float, float]:
    """Where the tag starts, from the symbol's centre."""
    return tag[0] - (symbol[0] + symbol[2]) / 2, (tag[1] + tag[3] - symbol[1] - symbol[3]) / 2


def _reach(symbol: Box) -> float:
    return max(symbol[2] - symbol[0], symbol[3] - symbol[1], NEAREST)


def own(symbol: Box, found: Sequence[Text]) -> Text | None:
    """The boxed symbol's own tag."""
    near = [(_gap(symbol, t.box), n) for n, t in enumerate(found)]
    near = [(gap, n) for gap, n in near if gap <= _reach(symbol)]
    return found[min(near)[1]] if near else None


def beside(
    places: Sequence[Box], found: Sequence[Text], usual: tuple[float, float] | None
) -> list[str]:
    """The tag of each place, or "". usual is where the boxed symbol has its tag (_spot)."""
    pairs = []
    for p, place in enumerate(places):
        for t, tag in enumerate(found):
            gap = _gap(place, tag.box)
            if gap > _reach(place):
                continue
            x, y = _spot(place, tag.box)
            same = usual is not None and max(abs(x - usual[0]), abs(y - usual[1])) <= SPOT
            pairs.append((not same, gap, p, t))
    out, used = [""] * len(places), set()
    for _, _, p, t in sorted(pairs):
        if not out[p] and t not in used:
            out[p] = found[t].text
            used.add(t)
    return out


def legends(words: Sequence[Text]) -> list[Box]:
    """Each legend: its heading and the lines that run on below it, with room for the symbols
    left of them."""
    out = []
    for heading in (w for w in words if HEADING.fullmatch(w.text.upper())):
        box, tall = heading.box, max(heading.box[3] - heading.box[1], 4.0)
        lines: list[Text] = sorted(words, key=lambda w: -w.box[3])
        last = heading.box
        for w in lines:
            below = last[1] - w.box[3]
            if w.box[3] > heading.box[1] or below > LINE * tall:
                continue
            if w.box[0] < heading.box[0] - ASIDE:
                continue  # the drawing beside it
            level = w.box[3] > last[1]  # on the line read last
            starts = w.box[0] <= heading.box[0] + ASIDE
            if starts or (level and w.box[0] - box[2] <= 3 * tall):
                box = _joined(box, w.box)
                last = w.box if not level else _joined(last, w.box)
        if box != heading.box:
            out.append((box[0] - ASIDE, box[1] - tall, box[2], box[3] + tall))
    return out


def in_legend(place: Box, found: Sequence[Box]) -> bool:
    x, y = (place[0] + place[2]) / 2, (place[1] + place[3]) / 2
    return any(b[0] <= x <= b[2] and b[1] <= y <= b[3] for b in found)
