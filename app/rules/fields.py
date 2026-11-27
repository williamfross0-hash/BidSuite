"""Tracked database fields (design 5.1, block B07).

    unit_price = TrackedField()                    # unit_price numeric(18,4) + 4 companions
    due = TrackedDateField()                       # due date + 4 companions
    opened_at = TrackedDateField(with_time=True)   # opened_at timestamptz + 4 companions

Each field adds the column <name> (model attribute <name>_value, for queries) and the
companion columns <name>_m, <name>_source, <name>_asof and <name>_reason, plus one CHECK
constraint that enforces the 5.1 __post_init__ rules. The attribute <name> reads and writes
a Tracked or TrackedDate. Values are rounded half-up to 4 places when stored (5.1; Django's
own Decimal rounding is half-even, so the rounding happens here first).

Column choices not given by 5.1 (build choices, see BLOCKNOTES B07): _m varchar(14) storing
the Marker value ("" for none), _source and _reason text, _asof date; companions nullable.
"""

from datetime import date, datetime
from typing import Any, cast

from django.db import models
from django.db.models import Q

from app.rules.contracts import (
    COMPANION_SUFFIXES,
    MARKER_MAX_LENGTH,
    STORE,
    VALUE_ATTR_SUFFIX,
    Marker,
)
from app.rules.tracked import Tracked, TrackedDate

_MARKER_CHOICES = [(m.value, m.value or "None") for m in Marker]


def _reason_given(name: str) -> Q:
    """Q for "reason is present": 5.1 refuses a missing or empty reason (`not self.reason`)."""
    return Q(**{f"{name}_reason__isnull": False}) & ~Q(**{f"{name}_reason": ""})


def tracked_check(name: str) -> Q:
    """The 5.1 CHECK for a Tracked field <name>."""
    v, m = f"{name}{VALUE_ATTR_SUFFIX}", f"{name}_m"
    value_rule = Q(
        **{f"{v}__isnull": True, f"{m}__in": [Marker.UNKNOWN, Marker.NOT_APPLICABLE]}
    ) | Q(
        **{
            f"{v}__isnull": False,
            f"{m}__in": [Marker.NONE, Marker.NOT_VERIFIED, Marker.KNOWN_ZERO],
        }
    )
    zero_rule = ~Q(**{m: Marker.KNOWN_ZERO}) | Q(**{v: 0})
    reason_rule = ~Q(**{f"{m}__in": [Marker.NOT_APPLICABLE, Marker.KNOWN_ZERO]}) | _reason_given(
        name
    )
    return value_rule & zero_rule & reason_rule


def tracked_date_check(name: str) -> Q:
    """The CHECK for a TrackedDate field <name>, mirroring TrackedDate.__post_init__.

    TODO(design): 5.1 states the CHECK rules for Tracked; for TrackedDate it says only "with
    the same four companion columns". This mirrors TrackedDate.__post_init__ (no Known zero).
    """
    v, m = f"{name}{VALUE_ATTR_SUFFIX}", f"{name}_m"
    value_rule = Q(
        **{f"{v}__isnull": True, f"{m}__in": [Marker.UNKNOWN, Marker.NOT_APPLICABLE]}
    ) | Q(**{f"{v}__isnull": False, f"{m}__in": [Marker.NONE, Marker.NOT_VERIFIED]})
    reason_rule = ~Q(**{m: Marker.NOT_APPLICABLE}) | _reason_given(name)
    return value_rule & reason_rule


class _TrackedGroupBase:
    """Adds <name> and its four companion columns, the CHECK, and the Tracked accessor."""

    def column_names(self, name: str) -> tuple[str, str, str, str, str]:
        m, source, asof, reason = (name + s for s in COMPANION_SUFFIXES)
        return (name, m, source, asof, reason)

    def _value_field(self, name: str) -> models.Field[Any, Any]:
        raise NotImplementedError

    def _check(self, name: str) -> Q:
        raise NotImplementedError

    def _to_python(self, name: str, instance: models.Model) -> Tracked | TrackedDate:
        raise NotImplementedError

    def _store(self, name: str, instance: models.Model, value: object) -> None:
        raise NotImplementedError

    def contribute_to_class(self, cls: type, name: str) -> None:
        model = cast(type[models.Model], cls)
        if model._meta.abstract:
            # Fields would be copied to children but this CHECK would not (Django copies only
            # concrete fields). Not needed by B07; refuse rather than lose the constraint.
            raise TypeError(f"{name}: tracked fields are not supported on abstract models")
        _, m, source, asof, reason = self.column_names(name)
        model.add_to_class(f"{name}{VALUE_ATTR_SUFFIX}", self._value_field(name))
        model.add_to_class(
            m, models.CharField(max_length=MARKER_MAX_LENGTH, choices=_MARKER_CHOICES)
        )
        model.add_to_class(source, models.TextField(null=True, blank=True))
        model.add_to_class(asof, models.DateField(null=True, blank=True))
        model.add_to_class(reason, models.TextField(null=True, blank=True))
        constraint = models.CheckConstraint(
            condition=self._check(name),
            name=f"{model._meta.app_label}_{model._meta.model_name}_{name}_tracked",
        )
        model._meta.constraints = [*model._meta.constraints, constraint]
        # Migrations (ModelState.from_model) read constraints only when Meta declared them;
        # without this, makemigrations would leave the CHECK out.
        model._meta.original_attrs["constraints"] = model._meta.constraints

        group = self

        def fget(instance: models.Model) -> Tracked | TrackedDate:
            return group._to_python(name, instance)

        def fset(instance: models.Model, value: object) -> None:
            group._store(name, instance, value)

        # A property, so Model(<name>=Tracked(...)) works in constructors too.
        setattr(model, name, property(fget, fset))

    @staticmethod
    def _companions(name: str, instance: models.Model) -> tuple[Marker, Any, Any, Any]:
        return (
            Marker(getattr(instance, f"{name}_m")),
            getattr(instance, f"{name}_source"),
            getattr(instance, f"{name}_asof"),
            getattr(instance, f"{name}_reason"),
        )

    @staticmethod
    def _set(name: str, instance: models.Model, value: Any, t: Tracked | TrackedDate) -> None:
        setattr(instance, f"{name}{VALUE_ATTR_SUFFIX}", value)
        setattr(instance, f"{name}_m", t.marker.value)
        setattr(instance, f"{name}_source", t.source_ref)
        setattr(instance, f"{name}_asof", t.as_of)
        setattr(instance, f"{name}_reason", t.reason)


class TrackedField(_TrackedGroupBase):
    """A Tracked value stored as <name> numeric(18,4) plus its four companion columns."""

    def _value_field(self, name: str) -> models.Field[Any, Any]:
        return models.DecimalField(max_digits=18, decimal_places=4, null=True, db_column=name)

    def _check(self, name: str) -> Q:
        return tracked_check(name)

    def _to_python(self, name: str, instance: models.Model) -> Tracked:
        marker, source, asof, reason = self._companions(name, instance)
        return Tracked(
            getattr(instance, f"{name}{VALUE_ATTR_SUFFIX}"), marker, source, asof, reason
        )

    def _store(self, name: str, instance: models.Model, value: object) -> None:
        if not isinstance(value, Tracked):
            raise TypeError(f"{name} takes a Tracked value, not {type(value).__name__}")
        stored = value.rounded(STORE)  # 5.1: half-up to 4 places when stored
        self._set(name, instance, stored.value, stored)


class TrackedDateField(_TrackedGroupBase):
    """A TrackedDate stored as <name> date (or timestamptz with with_time=True) plus companions."""

    def __init__(self, *, with_time: bool = False) -> None:
        self.with_time = with_time

    def _value_field(self, name: str) -> models.Field[Any, Any]:
        if self.with_time:
            return models.DateTimeField(null=True, db_column=name)
        return models.DateField(null=True, db_column=name)

    def _check(self, name: str) -> Q:
        return tracked_date_check(name)

    def _to_python(self, name: str, instance: models.Model) -> TrackedDate:
        marker, source, asof, reason = self._companions(name, instance)
        return TrackedDate(
            getattr(instance, f"{name}{VALUE_ATTR_SUFFIX}"), marker, source, asof, reason
        )

    def _store(self, name: str, instance: models.Model, value: object) -> None:
        if not isinstance(value, TrackedDate):
            raise TypeError(f"{name} takes a TrackedDate, not {type(value).__name__}")
        v = value.value
        if v is not None:
            if self.with_time and not isinstance(v, datetime):
                raise TypeError(f"{name} stores a date and time; got a date")
            if not self.with_time and (isinstance(v, datetime) or not isinstance(v, date)):
                raise TypeError(f"{name} stores a date; got a date and time")
        self._set(name, instance, v, value)
