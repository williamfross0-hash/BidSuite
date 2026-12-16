"""Saved grid views (block B83d2a; design 11.2a "Grids", 6.3 grid_view).

Each person saves views of a register grid: the columns shown, the f_<column> filters and the
sort. An Administrator shares a view with every holder of one designation; a shared view is
read-only for everyone (the Administrator changes it by sharing it again under the same name),
and anyone who sees it can save a copy as their own. Every write is a logged change (B12a);
no view is ever deleted.

The register grid that a view belongs to is checked by the page (app.estimating), which
knows the grid's columns: this module checks the name, the owner and the designation.
Refusals say what is wrong and what to enter (11.2a "Errors that say the fix").
"""

from collections.abc import Iterable, Mapping

from django.contrib.auth.base_user import AbstractBaseUser
from django.contrib.auth.models import AnonymousUser
from django.db import transaction
from django.db.models import Q

from app.core.access import DbRoleTable, is_administrator
from app.core.contracts import Designation
from app.core.models import GridView, User

NAME_MAX = 80
DESIGNATIONS = tuple(d.value for d in Designation)


class ViewRefused(Exception):
    """A view was not saved. errors maps a field name to a message that says the fix."""

    def __init__(self, errors: Mapping[str, str]) -> None:
        super().__init__("; ".join(errors.values()))
        self.errors = dict(errors)


def designations(user: AbstractBaseUser | AnonymousUser) -> frozenset[str]:
    """The designations the person holds now (4A grants); none for an Administrator."""
    if not isinstance(user, User) or user.pk is None:
        return frozenset()
    return frozenset(str(d) for d in DbRoleTable().designations_of(str(user.pk)))


def visible(user: User, page: str) -> list[GridView]:
    """The person's own views of the grid, then the views shared with a designation they
    hold, each group by name."""
    held = designations(user)
    rows = GridView.objects.filter(page=page).filter(
        Q(owner=user) | Q(owner__isnull=True, shared_designation__in=held)
    )
    return sorted(rows, key=lambda v: (v.owner_id is None, v.name.lower(), v.view_id))


def find(user: User, page: str, view_id: str) -> GridView | None:
    """One view of the grid that the person may open, or None."""
    if not view_id.isdecimal():
        return None
    return next((v for v in visible(user, page) if str(v.view_id) == view_id), None)


def read_only(user: User, view: GridView) -> bool:
    """A shared view is read-only for everyone but through the Administrator's share page."""
    return view.owner_id != user.pk


def _name(name: str) -> str:
    name = name.strip()
    if not name or len(name) > NAME_MAX:
        raise ViewRefused(
            {
                "name": f"The view needs a name of 1 to {NAME_MAX} characters. Enter a name, "
                'for example "Open RFIs".'
            }
        )
    return name


def _values(columns: Iterable[str], filters: Mapping[str, str], sort: str) -> dict[str, object]:
    kept = {k: v.strip() for k, v in filters.items() if v.strip()}
    return {"columns": list(columns), "filters": kept, "sort": sort.strip()}


@transaction.atomic
def save_view(
    user: User,
    page: str,
    name: str,
    columns: Iterable[str],
    filters: Mapping[str, str],
    sort: str,
) -> GridView:
    """Save the person's own view; saving again under one of their names changes that view."""
    if not isinstance(user, User) or user.pk is None or is_administrator(user):
        raise ViewRefused(
            {
                "name": "Only a User saves views of a bid's grid; an "
                "Administrator shares views on the Shared grid views page."
            }
        )
    name = _name(name)
    values = _values(columns, filters, sort)
    view = GridView.objects.select_for_update().filter(owner=user, page=page, name=name).first()
    if view is None:
        view = GridView(owner=user, page=page, name=name, created_by=user)
    for field, value in values.items():
        setattr(view, field, value)
    view.save()
    return view


def share_errors(name: str, designation: str) -> dict[str, str]:
    """The refused name and designation of a view to share, each with its fix."""
    errors: dict[str, str] = {}
    try:
        _name(name)
    except ViewRefused as refused:
        errors |= refused.errors
    if designation not in DESIGNATIONS:
        errors["designation"] = (
            f"Choose the designation whose holders will see the view: {', '.join(DESIGNATIONS)}."
        )
    return errors


@transaction.atomic
def share_view(
    admin: User,
    page: str,
    name: str,
    designation: str,
    columns: Iterable[str],
    filters: Mapping[str, str],
    sort: str,
) -> GridView:
    """An Administrator shares a view with every holder of a designation (6.3); sharing again
    under the same page, designation and name changes that shared view."""
    if not is_administrator(admin):
        raise ViewRefused(
            {
                "designation": "Only an Administrator shares a view. Save it as "
                "your own view instead."
            }
        )
    if errors := share_errors(name, designation):
        raise ViewRefused(errors)
    name = name.strip()
    values = _values(columns, filters, sort)
    view = (
        GridView.objects.select_for_update()
        .filter(owner__isnull=True, shared_designation=designation, page=page, name=name)
        .first()
    )
    if view is None:
        view = GridView(
            page=page, name=name, shared_designation=designation, created_by=admin, shared_by=admin
        )
    for field, value in values.items():
        setattr(view, field, value)
    view.shared_by = admin
    view.save()
    return view


@transaction.atomic
def copy_view(user: User, view: GridView, name: str) -> GridView:
    """Save a copy of a view the person can open as their own (6.3 "anyone can save a copy").
    The copy needs a name the person has not used on this grid."""
    if view.view_id not in {v.view_id for v in visible(user, view.page)}:
        raise ViewRefused(
            {
                "view": "That view is not one you can open. Choose one of the "
                "views listed above the grid."
            }
        )
    name = _name(name or f"{view.name} (copy)")
    if GridView.objects.filter(owner=user, page=view.page, name=name).exists():
        raise ViewRefused(
            {
                "name": f'You already have a view called "{name}" on this grid. '
                "Enter another name for the copy."
            }
        )
    return save_view(user, view.page, name, view.columns, view.filters, view.sort)


def params_of(view: GridView) -> dict[str, str]:
    """The grid page's query for a view: cols, sort and the f_<column> filters."""
    params = {f"f_{k}": str(v) for k, v in dict(view.filters).items()}
    if view.columns:
        params["cols"] = ",".join(view.columns)
    if view.sort:
        params["sort"] = view.sort
    return params
