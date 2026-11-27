"""Shared B07 database cases for TrackedField and TrackedDateField (design 5.1). SAMPLE data only.

Used by tests/test_b07_fields.py on the test database (SQLite) and, through pg_check.py,
on PostgreSQL 18.
"""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from django.db import IntegrityError, models, transaction
from django.db.backends.base.base import BaseDatabaseWrapper

from app.rules.fields import TrackedDateField, TrackedField
from app.rules.tracked import Marker, Tracked, TrackedDate

D = "2026-01-05"
DT = "2026-01-05 09:00:00+00:00"
NV, UNK, NA, KZ = "Not verified", "Unknown", "Not applicable", "Known zero"

# (field, value, marker, reason, accepted by the CHECK?)
RAW_CASES: list[tuple[str, Any, str, str | None, bool]] = [
    ("amount", "5", "", None, True),
    ("amount", "5", NV, None, True),
    ("amount", "0", KZ, "SAMPLE", True),
    ("amount", None, UNK, None, True),
    ("amount", None, NA, "SAMPLE", True),
    ("amount", None, "", None, False),
    ("amount", None, NV, None, False),
    ("amount", "5", UNK, None, False),
    ("amount", "5", NA, "SAMPLE", False),
    ("amount", "3", KZ, "SAMPLE", False),
    ("amount", "0", KZ, None, False),
    ("amount", "0", KZ, "", False),
    ("amount", None, KZ, "SAMPLE", False),
    ("amount", None, NA, None, False),
    ("amount", None, NA, "", False),
    ("amount", "5", "bogus", None, False),
]
for _f, _v in (("due", D), ("opened_at", DT)):
    RAW_CASES += [
        (_f, _v, "", None, True),
        (_f, _v, NV, None, True),
        (_f, None, UNK, None, True),
        (_f, None, NA, "SAMPLE", True),
        (_f, None, "", None, False),
        (_f, _v, UNK, None, False),
        (_f, _v, NA, "SAMPLE", False),
        (_f, _v, KZ, "SAMPLE", False),
        (_f, None, KZ, "SAMPLE", False),
        (_f, None, NA, None, False),
    ]

VALID = {"amount": ("5", ""), "due": (D, ""), "opened_at": (DT, "")}

ROUND_TRIP = [
    Tracked(Decimal("12.5"), Marker.NONE, source_ref="SAMPLE quote", as_of=date(2026, 1, 2)),
    Tracked(Decimal("7"), Marker.NOT_VERIFIED, source_ref="SAMPLE AI row"),
    Tracked.known_zero("SAMPLE: no freight"),
    Tracked.unknown("SAMPLE: not quoted"),
    Tracked.not_applicable("SAMPLE: delivered cost"),
]


def define_model() -> type[models.Model]:
    class B07Sample(models.Model):  # noqa: DJ008 (SAMPLE test model)
        amount = TrackedField()
        due = TrackedDateField()
        opened_at = TrackedDateField(with_time=True)

        class Meta:
            app_label = "rules"

    return B07Sample


def _raw_insert(conn: BaseDatabaseWrapper, model: type[models.Model], row: dict[str, Any]) -> None:
    q = conn.ops.quote_name
    cols = ", ".join(q(c) for c in row)
    marks = ", ".join(["%s"] * len(row))
    with conn.cursor() as cur:
        sql = f"INSERT INTO {q(model._meta.db_table)} ({cols}) VALUES ({marks})"  # noqa: S608
        cur.execute(sql, list(row.values()))  # SAMPLE test SQL; names are fixed, values bound


def run_cases(conn: BaseDatabaseWrapper, model: type[models.Model]) -> dict[str, Any]:
    """Runs every case and returns plain results (JSON-safe) for check_results()."""
    raw: list[bool] = []
    for field, value, marker, reason, _ok in RAW_CASES:
        row: dict[str, Any] = {}
        for name, (v, m) in VALID.items():
            row.update({name: v, f"{name}_m": m})
        row.update({field: value, f"{field}_m": marker, f"{field}_reason": reason})
        try:
            with transaction.atomic(using=conn.alias):
                _raw_insert(conn, model, row)
            raw.append(True)
        except IntegrityError:
            raw.append(False)

    when = TrackedDate(date(2026, 1, 5), Marker.NONE)
    at = TrackedDate(datetime(2026, 1, 5, 9, 0, tzinfo=UTC), Marker.NOT_VERIFIED, "SAMPLE")
    trips: list[bool] = []
    for t in ROUND_TRIP:
        obj: Any = model(amount=t, due=when, opened_at=at)
        obj.save(using=conn.alias)
        back: Any = model._default_manager.using(conn.alias).get(pk=obj.pk)
        trips.append(back.amount == t and back.due == when and back.opened_at == at)
    unknown_back: Any = model._default_manager.using(conn.alias).get(
        pk=model._default_manager.using(conn.alias)
        .filter(amount_m=UNK)
        .values_list("pk", flat=True)[0]
    )

    stored: list[str] = []
    for text in ("1.00005", "0.00005", "-2.00005"):
        obj = model(amount=Tracked(Decimal(text), Marker.NONE), due=when, opened_at=at)
        obj.save(using=conn.alias)
        again: Any = model._default_manager.using(conn.alias).get(pk=obj.pk)
        stored.append(str(again.amount.value))

    try:
        with transaction.atomic(using=conn.alias):
            model(due=when, opened_at=at).save(using=conn.alias)  # amount never set
        unset_saved = True
    except IntegrityError:
        unset_saved = False

    return {
        "raw": raw,
        "round_trip": trips,
        "unknown_value_is_null": unknown_back.amount_value is None,
        "unknown_marker": unknown_back.amount.marker.value,
        "stored": stored,
        "unset_saved": unset_saved,
    }


def check_results(r: dict[str, Any]) -> None:
    expected = [ok for *_, ok in RAW_CASES]
    bad = [
        RAW_CASES[i]
        for i, (got, want) in enumerate(zip(r["raw"], expected, strict=True))
        if got != want
    ]
    assert not bad, f"CHECK disagrees with 5.1 on: {bad}"
    assert all(r["round_trip"]), r["round_trip"]
    assert r["unknown_value_is_null"] and r["unknown_marker"] == UNK  # Unknown is never stored as 0
    assert r["stored"] == ["1.0001", "0.0001", "-2.0001"], r["stored"]  # half-up, not half-even
    assert r["unset_saved"] is False
