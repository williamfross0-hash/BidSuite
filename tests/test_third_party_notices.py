"""THIRD_PARTY_NOTICES.txt names every outside package of the image and holds its licence text
(deploy/third_party_notices.py; asked for by the design owner, 2026-12-30)."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "deploy"))

import third_party_notices as notices  # noqa: E402


def test_the_notices_file_is_current() -> None:
    held = (ROOT / "THIRD_PARTY_NOTICES.txt").read_text(encoding="utf-8")
    assert held == notices.build(), "run: uv run python deploy/third_party_notices.py"


def test_every_package_has_its_licence_text() -> None:
    names = notices.runtime()
    assert {"django", "psycopg", "weasyprint"} <= {n.casefold() for n in names}
    held = notices.build()
    assert "holds no licence text" not in held and "Not stated" not in held
    for name, *_ in notices.PARTS:
        assert f"\n{name}\n" in held


def test_the_image_carries_the_file() -> None:
    assert "COPY THIRD_PARTY_NOTICES.txt ./" in (ROOT / "Dockerfile").read_text()
