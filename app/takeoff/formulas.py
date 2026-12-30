"""Takeoff column formulas (design 8.9.4 Custom takeoff columns, 5.1; block T13a; AT-T42).

An expression of numbers, names, the operators + - * / ^ and brackets. parse() checks it and
gives the names it uses; Formula.evaluate() works it out with Tracked arithmetic in the 5.1
CALC context: an Unknown operand or a division by zero gives Unknown, never 0. Nothing here
runs text as code.

^ is worked out before a leading minus, so -2^2 is -4, and 2^3^2 is 2^(3^2), as in algebra.
A power with no real answer (a root of a negative number, 0^0) or one too large to hold is
Unknown.

Money words are refused as whole words (design owner, 2026-12-30): Unit price, UnitPrice and
Labor rates are refused, Floor grate is not.
"""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal, DecimalException, localcontext

from app.rules.contracts import CALC, Marker, NotApplicableFactor
from app.rules.tracked import Tracked

BUILT_IN = ("Quantity", "QuantityWithWaste", "Waste", "Depth")
FORBIDDEN = ("cost", "price", "rate")
_WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+")  # UnitPrice is Unit, Price
CURRENCY = re.compile(r"[$\u00a2-\u00a5\u20a0-\u20cf]")
MOST_TEXT, MOST_DEPTH, MOST_POWER = 300, 40, 1000
# A name is words of letters, digits and _ with single spaces between; the first starts with
# a letter. There is no multiplication without *, so words side by side are one name.
NAME = r"[^\W\d_]\w*(?: \w+)*"
_TOKEN = re.compile(
    rf"\s*(?:(?P<number>\d{{1,3}}(?:,\d{{3}})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)(?![\w.,])"
    rf"|(?P<name>{NAME})|(?P<op>[-+*/^()]))"
)

type Node = Callable[[Mapping[str, Tracked]], Tracked]


class FormulaRefused(ValueError):
    """A formula cannot be kept; the message says why."""


def forbidden(text: str) -> str:
    """The money word or sign in a text (decision 4), or ""."""
    words = {w.casefold().removesuffix("s") for w in _WORD.findall(text)}
    word = next((w for w in FORBIDDEN if w in words), "")
    return word or ("a currency sign" if CURRENCY.search(text) else "")


@dataclass(frozen=True)
class Formula:
    text: str
    names: frozenset[str]  # casefolded
    node: Node

    def evaluate(self, values: Mapping[str, Tracked]) -> Tracked:
        """The result, to 4 places. values are by casefolded name; one not given is Unknown."""
        try:
            return self.node(values).rounded()
        except NotApplicableFactor:
            return Tracked.unknown("a Not applicable value cannot be used in a formula")
        except DecimalException:
            return Tracked.unknown("the result is too large")


def _power(a: Tracked, b: Tracked) -> Tracked:
    if Marker.NOT_APPLICABLE in (a.marker, b.marker):
        raise NotApplicableFactor("a Not applicable value cannot be a factor")
    if a.value is None or b.value is None:
        return Tracked.unknown("an operand is Unknown")
    if a.value == 0 and b.value < 0:
        return Tracked.unknown("division by zero")
    if a.value == 0 and b.value == 0:
        return Tracked.unknown("0^0 has no answer")
    if abs(b.value) > MOST_POWER:
        return Tracked.unknown("the power is too large")
    if a.value < 0 and b.value != b.value.to_integral_value():
        return Tracked.unknown("a root of a negative number has no answer")
    with localcontext(CALC):
        value = a.value**b.value
    unsure = Marker.NOT_VERIFIED in (a.marker, b.marker)
    return Tracked(value, Marker.NOT_VERIFIED if unsure else Marker.NONE, "calculated")


OPS: dict[str, Callable[[Tracked, Tracked], Tracked]] = {
    "+": lambda a, b: a + b, "-": lambda a, b: a - b, "*": lambda a, b: a * b,
    "/": lambda a, b: a / b, "^": _power,
}  # fmt: skip


def _join(op: str, left: Node, right: Node) -> Node:
    work = OPS[op]
    return lambda values: work(left(values), right(values))


def _tokens(text: str) -> list[tuple[str, str]]:
    """The formula's numbers, names and operators in order, each with its kind."""
    at, text = 0, text.rstrip()
    out = []
    while at < len(text):
        found = _TOKEN.match(text, at)
        if found is None:
            raise FormulaRefused(f"the formula cannot be read at: {text[at:].strip()[:20]}")
        kind = found.lastgroup or ""
        out.append((kind, found[kind]))
        at = found.end()
    return out


def rename(text: str, old: str, new: str) -> str:
    """The formula with one name written as another, when a column is renamed."""
    tokens = _tokens(text)
    if ("name", old.casefold()) not in [(kind, t.casefold()) for kind, t in tokens]:
        return text
    named = (new if (k, t.casefold()) == ("name", old.casefold()) else t for k, t in tokens)
    return " ".join(named).replace("( ", "(").replace(" )", ")")


class _Parser:
    def __init__(self, text: str) -> None:
        self.tokens = [*_tokens(text), ("end", "the end")]
        self.names: set[str] = set()
        self.depth = 0

    def take(self, *ops: str) -> str:
        """The next operator when it is one of ops, else ""."""
        kind, text = self.tokens[0]
        if kind == "op" and text in ops:
            self.tokens.pop(0)
            return text
        return ""

    def sums(self) -> Node:
        self.depth += 1
        if self.depth > MOST_DEPTH:
            raise FormulaRefused("the formula has too many brackets inside each other")
        node = self.products()
        while op := self.take("+", "-"):
            node = _join(op, node, self.products())
        self.depth -= 1
        return node

    def products(self) -> Node:
        node = self.signed()
        while op := self.take("*", "/"):
            node = _join(op, node, self.signed())
        return node

    def signed(self) -> Node:
        sign = 1
        while op := self.take("+", "-"):
            sign = -sign if op == "-" else sign
        inner = self.powers()
        return inner if sign > 0 else lambda values: inner(values).negate()

    def powers(self) -> Node:
        base = self.atom()
        if not self.take("^"):
            return base
        self.depth += 1
        if self.depth > MOST_DEPTH:
            raise FormulaRefused("the formula has too many powers of powers")
        return _join("^", base, self.signed())

    def atom(self) -> Node:
        if self.take("("):
            node = self.sums()
            if not self.take(")"):
                raise FormulaRefused("a bracket is not closed")
            return node
        kind, text = self.tokens.pop(0)
        if kind == "number":
            fixed = Tracked(Decimal(text.replace(",", "")), Marker.NONE)
            return lambda values: fixed
        if kind == "name":
            key = text.casefold()
            self.names.add(key)
            return lambda values: values.get(key, Tracked.unknown(f"{text} is not entered"))
        raise FormulaRefused(f"a number or a name is missing before {text}")


def parse(raw: str) -> Formula:
    text = " ".join(raw.split())
    if not text:
        raise FormulaRefused("enter the formula")
    if len(text) > MOST_TEXT:
        raise FormulaRefused(f"keep the formula to {MOST_TEXT} characters")
    if found := forbidden(text):
        raise FormulaRefused(f"a takeoff formula never works out money: it contains {found}")
    parser = _Parser(text)
    node = parser.sums()
    if parser.tokens[0][0] != "end":
        raise FormulaRefused(f"an operator is missing before {parser.tokens[0][1]}")
    return Formula(text, frozenset(parser.names), node)
