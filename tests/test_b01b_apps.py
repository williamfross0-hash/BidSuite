"""B01b: the nine BidSuite apps load; contracts.py stays empty until a module's first block.

B07 wrote app/rules/contracts.py, B10 app/core/contracts.py, B17a app/estimating/contracts.py
(and later blocks, including B31a app/forms/contracts.py),
so those modules are no longer checked for an empty file.
"""

import ast
import importlib
from io import StringIO
from pathlib import Path

import pytest
from django.apps import apps
from django.conf import settings
from django.core.management import call_command

# App name -> design sections its docstring must cite (design 12.2).
EXPECTED = {
    "rules": "Section 5",
    "core": "4A, 4B, 4C, 4D.3, 6.1, 11.1",
    "estimating": "Section 7",
    "forms": "7.10",
    "servicequote": "7.11",
    "takeoff": "Section 8",
    "purchasing": "Section 9",
    "ai": "Section 10: 10.2 and 10.2a",
    "exports": "7.9, 7.9a, 7.9b, 8.5, 9.5",
}


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_app_installed_and_loaded(name: str) -> None:
    assert f"app.{name}" in settings.INSTALLED_APPS
    config = apps.get_app_config(name)
    assert config.name == f"app.{name}"


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_docstring_cites_design_sections(name: str) -> None:
    module = importlib.import_module(f"app.{name}")
    assert module.__doc__ is not None
    assert EXPECTED[name] in module.__doc__


# B07, B10, B17a, B26a, B27a, B31a, B33a, B34, B42a
CONTRACTS_WRITTEN = {
    "rules", "core", "estimating", "exports", "ai", "forms", "servicequote", "takeoff",
    "purchasing",
}  # fmt: skip


@pytest.mark.parametrize("name", sorted(set(EXPECTED) - CONTRACTS_WRITTEN))
def test_contracts_module_is_empty(name: str) -> None:
    module = importlib.import_module(f"app.{name}.contracts")
    assert module.__file__ is not None
    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    # Only the module docstring: no imports, classes, functions or assignments.
    assert len(tree.body) == 1
    assert isinstance(tree.body[0], ast.Expr)
    assert isinstance(tree.body[0].value, ast.Constant)


def test_system_check_passes() -> None:
    call_command("check", stdout=StringIO())


@pytest.mark.django_db
def test_no_missing_migrations() -> None:
    call_command("makemigrations", "--check", "--dry-run", stdout=StringIO())
