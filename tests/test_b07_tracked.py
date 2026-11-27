"""B07: Tracked, TrackedDate, total() and rounding (design 5.1, AT-X5). All values are SAMPLE."""

import itertools
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from app.rules import contracts
from app.rules.tracked import (
    CALC,
    STORE,
    Marker,
    NotApplicableFactor,
    Total,
    Tracked,
    TrackedDate,
    total,
)

# One SAMPLE value for each marker.
PLAIN = Tracked(Decimal("3"), Marker.NONE, source_ref="SAMPLE")
NOT_VERIFIED = Tracked(Decimal("2"), Marker.NOT_VERIFIED, source_ref="SAMPLE")
KNOWN_ZERO = Tracked.known_zero("SAMPLE: no freight")
UNKNOWN = Tracked.unknown("SAMPLE: price not yet quoted")
NOT_APPLICABLE = Tracked.not_applicable("SAMPLE: freight N/A on a delivered cost")
ALL = [PLAIN, NOT_VERIFIED, KNOWN_ZERO, UNKNOWN, NOT_APPLICABLE]
D1 = TrackedDate(date(2026, 1, 5), Marker.NONE)
D_UNKNOWN = TrackedDate.unknown("SAMPLE: date not given")


def _is_unknown(t: Tracked) -> bool:
    return t.marker is Marker.UNKNOWN and t.value is None


def test_at_x5_tracked_rules() -> None:
    """AT-X5 (11.3): invalid pairs refused; total() with Unknown; 2.665 -> 2.67; Unknown dates."""
    # Invalid value and marker pairs are refused, including Known zero other than 0 and a float.
    with pytest.raises(ValueError, match="Known zero must be 0"):
        Tracked(Decimal("1"), Marker.KNOWN_ZERO, reason="SAMPLE")
    with pytest.raises(TypeError, match="binary floats"):
        Tracked(1.5, Marker.NONE)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="needs a value"):
        Tracked(None, Marker.NONE)
    with pytest.raises(ValueError, match="needs a value"):
        Tracked(None, Marker.NOT_VERIFIED)
    with pytest.raises(ValueError, match="must not carry a value"):
        Tracked(Decimal("1"), Marker.UNKNOWN)
    with pytest.raises(ValueError, match="must not carry a value"):
        Tracked(Decimal("1"), Marker.NOT_APPLICABLE, reason="SAMPLE")
    with pytest.raises(ValueError, match="requires a reason"):
        Tracked(None, Marker.NOT_APPLICABLE)
    with pytest.raises(ValueError, match="requires a reason"):
        Tracked(Decimal(0), Marker.KNOWN_ZERO, reason="")

    # total() of values including an Unknown: known subtotal and Unknown count, never complete.
    t = total([PLAIN, NOT_VERIFIED, UNKNOWN, NOT_APPLICABLE, UNKNOWN])
    assert t == Total(Decimal("5"), 2, 1, 5, 1)
    assert not t.complete
    assert _is_unknown(t.as_tracked())

    # 2.665 rounds to 2.67 (half-up, as Excel ROUND).
    assert Tracked(Decimal("2.665"), Marker.NONE).to_cents().value == Decimal("2.67")

    # An Unknown TrackedDate makes every date calculation Unknown.
    assert _is_unknown(D_UNKNOWN.days_until(D1))
    assert _is_unknown(D1.days_until(D_UNKNOWN))
    assert D_UNKNOWN.plus_days(PLAIN).marker is Marker.UNKNOWN
    assert D_UNKNOWN.plus_days(PLAIN).value is None
    assert D1.plus_days(UNKNOWN).value is None


# ---- Unknown never becomes zero: every operator, every marker combination ----
ADDITIVE = [("+", lambda a, b: a + b), ("-", lambda a, b: a - b)]
MULTIPLICATIVE = [("*", lambda a, b: a * b), ("/", lambda a, b: a / b)]


@pytest.mark.parametrize(("name", "op"), ADDITIVE + MULTIPLICATIVE)
@pytest.mark.parametrize(("a", "b"), list(itertools.product(ALL, repeat=2)))
def test_unknown_never_becomes_zero(name: str, op: object, a: Tracked, b: Tracked) -> None:
    has_unknown = Marker.UNKNOWN in (a.marker, b.marker)
    has_na = Marker.NOT_APPLICABLE in (a.marker, b.marker)
    if name in "*/" and has_na:
        with pytest.raises(NotApplicableFactor):
            op(a, b)  # type: ignore[operator]
        return
    result = op(a, b)  # type: ignore[operator]
    if has_unknown:
        assert _is_unknown(result), f"{a.marker!r} {name} {b.marker!r} gave {result!r}"
    else:
        assert result.marker is not Marker.UNKNOWN or (name == "/" and b.value == 0)


def test_division_by_zero_is_unknown() -> None:
    assert _is_unknown(PLAIN / KNOWN_ZERO)
    assert _is_unknown(PLAIN / Tracked(Decimal("0"), Marker.NONE))


@pytest.mark.parametrize("n", range(1, 4))
def test_total_with_any_unknown_is_never_complete(n: int) -> None:
    for combo in itertools.product(ALL, repeat=n):
        t = total(combo)
        if any(v.marker is Marker.UNKNOWN for v in combo):
            assert not t.complete
            assert _is_unknown(t.as_tracked())
        else:
            assert t.complete


def test_total_states() -> None:
    assert total([]).as_tracked() == Tracked.known_zero("no components")
    assert total([NOT_APPLICABLE, NOT_APPLICABLE]).as_tracked().marker is Marker.NOT_APPLICABLE
    done = total([PLAIN, NOT_APPLICABLE, KNOWN_ZERO]).as_tracked()
    assert (done.value, done.marker) == (Decimal("3"), Marker.NONE)
    nv = total([PLAIN, NOT_VERIFIED]).as_tracked()
    assert (nv.value, nv.marker) == (Decimal("5"), Marker.NOT_VERIFIED)


def test_unknown_survives_rounding_negation_and_comparison() -> None:
    assert UNKNOWN.rounded() is UNKNOWN
    assert UNKNOWN.to_cents() is UNKNOWN
    assert UNKNOWN.negate() is UNKNOWN
    assert UNKNOWN.ge(PLAIN) is None
    assert PLAIN.ge(UNKNOWN) is None
    with pytest.raises(NotApplicableFactor):
        PLAIN.ge(NOT_APPLICABLE)


def test_not_applicable_adds_nothing_and_sign() -> None:
    assert PLAIN + NOT_APPLICABLE is PLAIN
    assert NOT_APPLICABLE + PLAIN is PLAIN
    assert (NOT_APPLICABLE - PLAIN).value == Decimal("-3")
    assert (NOT_APPLICABLE + NOT_APPLICABLE).marker is Marker.NOT_APPLICABLE


def test_not_verified_propagates() -> None:
    assert (PLAIN + NOT_VERIFIED).marker is Marker.NOT_VERIFIED
    assert (PLAIN * PLAIN).marker is Marker.NONE
    assert (PLAIN * PLAIN).source_ref == "calculated"
    assert not NOT_VERIFIED.usable
    assert PLAIN.usable and KNOWN_ZERO.usable


def test_rounding_half_up() -> None:
    assert Tracked(Decimal("2.675"), Marker.NONE).to_cents().value == Decimal("2.68")
    assert Tracked(Decimal("-2.665"), Marker.NONE).to_cents().value == Decimal("-2.67")
    assert Tracked(Decimal("1.00005"), Marker.NONE).rounded().value == Decimal("1.0001")
    assert STORE == Decimal("0.0001")
    assert CALC.prec == 28
    # The calculation context: 28 significant digits, halves rounded up.
    third = Tracked(Decimal(1), Marker.NONE) / Tracked(Decimal(3), Marker.NONE)
    assert third.value == Decimal("0.3333333333333333333333333333")


def test_int_becomes_decimal() -> None:
    assert isinstance(Tracked(5, Marker.NONE).value, Decimal)  # type: ignore[arg-type]


def test_tracked_date_rules() -> None:
    with pytest.raises(ValueError, match="Known zero does not apply"):
        TrackedDate(date(2026, 1, 1), Marker.KNOWN_ZERO, reason="SAMPLE")
    with pytest.raises(ValueError, match="needs a value"):
        TrackedDate(None, Marker.NONE)
    with pytest.raises(ValueError, match="must not carry a value"):
        TrackedDate(date(2026, 1, 1), Marker.UNKNOWN)
    with pytest.raises(ValueError, match="requires a reason"):
        TrackedDate(None, Marker.NOT_APPLICABLE)
    with pytest.raises(ValueError, match="time zone"):
        TrackedDate(datetime(2026, 1, 1, 9, 0), Marker.NONE)  # noqa: DTZ001
    later = TrackedDate(datetime(2026, 1, 15, 9, 0, tzinfo=UTC), Marker.NOT_VERIFIED)
    days = D1.days_until(later)
    assert (days.value, days.marker) == (Decimal(10), Marker.NOT_VERIFIED)
    moved = D1.plus_days(Tracked(Decimal(30), Marker.NONE))
    assert moved.value == date(2026, 2, 4)
    with pytest.raises(ValueError, match="whole"):
        D1.plus_days(Tracked(Decimal("1.5"), Marker.NONE))
    na = TrackedDate(None, Marker.NOT_APPLICABLE, reason="SAMPLE")
    with pytest.raises(NotApplicableFactor):
        D1.days_until(na)
    with pytest.raises(NotApplicableFactor):
        D1.plus_days(NOT_APPLICABLE)


def test_classes_satisfy_contracts() -> None:
    """Static check (mypy): the 5.1 classes match the frozen Protocols in contracts.py."""
    value: contracts.TrackedValue = PLAIN
    result: contracts.TotalResult = total([PLAIN])
    fn: contracts.TotalFunction[Tracked] = total
    when: contracts.TrackedDateValue[Tracked] = D1
    assert value and result and fn and when
    assert Marker is contracts.Marker
    assert NotApplicableFactor is contracts.NotApplicableFactor
