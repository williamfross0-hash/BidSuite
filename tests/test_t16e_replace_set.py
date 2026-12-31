"""T16e (design 8.9.5, 8.3): replacing a revised drawing set in one pass by sheet number.
SAMPLE drawings only."""

from pathlib import Path
from typing import Any

import pytest
from django.conf import settings
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b34_takeoff import _stored
from test_b34_takeoff import team as team

from app.core.models import BidFile
from app.estimating.models import Bid
from app.takeoff import changes, register, replaceset
from app.takeoff.models import Sheet, SheetChange, SheetComparison
from app.takeoff.register import register_file

BLOCK = (1080, 70)  # where the title block prints the sheet number


def _set(pages: list[list[tuple[float, float, str]]]) -> bytes:
    """A SAMPLE PDF of 1224 x 792 pages, each with a border and the words given."""
    kids = " ".join(f"{4 + 2 * n} 0 R" for n in range(len(pages)))
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for n, words in enumerate(pages):
        body = "1 w 40 40 1140 710 re S 100 100 m 900 500 l S " + " ".join(
            f"BT /F1 12 Tf {x} {y} Td ({text}) Tj ET" for x, y, text in words
        )
        objects.append(
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 1224 792] "
            f"/Contents {5 + 2 * n} 0 R /Resources << /Font << /F1 3 0 R >> >> >>"
        )
        objects.append(f"<< /Length {len(body)} >>\nstream\n{body}\nendstream")
    out, at = b"%PDF-1.4\n", []
    for number, text in enumerate(objects, 1):
        at.append(len(out))
        out += f"{number} 0 obj\n{text}\nendobj\n".encode()
    size = len(objects) + 1
    rows = "".join(f"{n:010d} 00000 n \n" for n in at)
    tail = f"xref\n0 {size}\n0000000000 65535 f \n{rows}trailer\n<< /Size {size} /Root 1 0 R >>\n"
    return out + f"{tail}startxref\n{len(out)}\n%%EOF\n".encode()


def _page(number: str, *more: tuple[float, float, str]) -> list[tuple[float, float, str]]:
    return [(300, 400, "SAMPLE PLAN"), (*BLOCK, number), *more]


OLD = _set(
    [_page("M-101", (300, 200, "SEE M-501")), _page("M-102"), _page("M-501"), _page("M-900")]
)
NEW = _set(
    [
        [(300, 400, "SAMPLE COVER"), (200, 600, "M-101"), (200, 580, "M-102")],  # a list only
        _page("M-102", (300, 300, "ADDED NOTE")),
        [(300, 400, "SAMPLE PLAN"), (300, 200, "SEE M-501"), (1100, 85, "M-101")],  # moved a bit
        _page("M-601"),
    ]
)


def _file(team: Team, bid: Bid, name: str, data: bytes) -> BidFile:
    return _stored(bid, name, data, team, Path(settings.BIDSUITE_FILES_ROOT))


def _setup(team: Team) -> tuple[Bid, list[Sheet], BidFile, list[Sheet]]:
    bid = _bid(team, "SAMPLE-T16E")
    old = register_file(bid, _file(team, bid, "SAMPLE_set_R0.pdf", OLD), team.manager)
    for sheet, number in zip(old, ("M-101", "M-102", "M-501", "M-900"), strict=True):
        sheet.sheet_number = number
        sheet.save()
    file = _file(team, bid, "SAMPLE_set_R1.pdf", NEW)
    return bid, old, file, register_file(bid, file, team.manager)


@pytest.mark.django_db
def test_t16e_matches_the_title_block_and_leaves_the_rest_to_choose(team: Team) -> None:
    bid, old, file, new = _setup(team)
    rows = replaceset.rows(replaceset.new_sheets(bid, file), replaceset.old_sheets(bid, file))
    assert [r.old for r in rows] == [None, old[1], old[0], None]
    assert "same place" in rows[1].why
    assert rows[0].named == ["M-101", "M-102"]  # a drawing list is not a match
    assert rows[3].named == []
    # A number a person entered decides, whatever is printed; hyphens and case do not count.
    new[3].sheet_number = "m 501"
    new[3].save()
    rows = replaceset.rows(replaceset.new_sheets(bid, file), replaceset.old_sheets(bid, file))
    assert rows[3].old == old[2]
    # Two new sheets that look like one old sheet are both left to choose.
    new[0].sheet_number = "M-101"
    new[0].save()
    rows = replaceset.rows(replaceset.new_sheets(bid, file), replaceset.old_sheets(bid, file))
    assert rows[0].old is None and rows[2].old is None and "more than one" in rows[2].why
    # So is a number two register sheets share.
    old[3].sheet_number = "M-501"
    old[3].save()
    rows = replaceset.rows(replaceset.new_sheets(bid, file), replaceset.old_sheets(bid, file))
    assert rows[3].old is None and "more than one" in rows[3].why


@pytest.mark.django_db
def test_t16e_a_note_every_sheet_shares_is_not_a_title_block(team: Team) -> None:
    """Every sheet, M-102 too, says SEE M-102 in the same place (found by s48)."""
    bid, note = _bid(team, "SAMPLE-T16E4"), (300, 250, "SEE M-102")
    numbers = ("M-101", "M-102", "M-103")
    data = _set([_page(n, note) for n in numbers])
    old = register_file(bid, _file(team, bid, "SAMPLE_a.pdf", data), team.manager)
    for sheet, number in zip(old, numbers, strict=True):
        sheet.sheet_number = number
        sheet.save()
    again = _set([_page(n, note, (500, 500, "REV")) for n in ("M-103", "M-104", "M-102")])
    file = _file(team, bid, "SAMPLE_b.pdf", again)
    register_file(bid, file, team.manager)
    rows = replaceset.rows(replaceset.new_sheets(bid, file), replaceset.old_sheets(bid, file))
    assert [r.old for r in rows] == [old[2], None, old[1]]
    assert rows[1].named == ["M-102"]


@pytest.mark.django_db
def test_t16e_the_page_replaces_the_matched_sheets_once_a_person_confirms(
    team: Team, django_capture_on_commit_callbacks: Any
) -> None:
    bid, old, file, new = _setup(team)
    client = _client(team.estimator, team.estimator_secret)
    url = reverse("takeoff_replace_set", args=[bid.bid_id, file.pk])
    text = client.get(url).content.decode()
    assert "<strong>2</strong> of 4 matched" in text and "Earlier sheets with no match · 2" in text
    assert not Sheet.objects.filter(replaced_by__isnull=False).exists()  # looking saves nothing
    assert (
        reverse("takeoff_replace_set", args=[bid.bid_id, file.pk])
        in client.get(reverse("takeoff_register", args=[bid.bid_id])).content.decode()
    )

    form = {f"old-{new[1].pk}": old[1].pk, f"old-{new[2].pk}": old[0].pk, f"old-{new[0].pk}": ""}
    missing = client.post(url, form)
    assert missing.status_code == 400 and "revision tag" in missing.content.decode()
    twice = client.post(url, {**form, "revision_tag": "1", f"old-{new[3].pk}": old[0].pk})
    assert twice.status_code == 400 and "more than one new sheet" in twice.content.decode()
    assert not Sheet.objects.filter(replaced_by__isnull=False).exists()  # all or none

    with django_capture_on_commit_callbacks(execute=True):
        saved = client.post(url, {**form, "revision_tag": "1", f"tag-{new[2].pk}": "1A"})
    assert saved.status_code == 302
    for sheet in (*old, *new):
        sheet.refresh_from_db()
    assert [s.replaced_by for s in old] == [new[2], new[1], None, None]
    assert [s.sheet_number for s in new] == ["", "M-102", "M-101", ""]
    assert (new[1].revision, new[2].revision) == ("1", "1A")
    assert SheetComparison.objects.filter(status="Done").count() == 2
    assert SheetChange.objects.filter(new_sheet=new[1], source="Text").exists()
    after = client.get(saved["Location"]).content.decode()
    assert "2 sheet(s) replaced" in after and "Sheets this set replaced · 2" in after
    again = client.post(url, {**form, "revision_tag": "2"})  # an old page sent twice
    assert again.status_code == 400


@pytest.mark.django_db
def test_t16e_add_as_a_revised_set_and_access(team: Team) -> None:
    bid = _bid(team, "SAMPLE-T16E2")
    register_file(bid, _file(team, bid, "SAMPLE_set_R0.pdf", OLD), team.manager)
    file = _file(team, bid, "SAMPLE_set_R1.pdf", NEW)
    client = _client(team.estimator, team.estimator_secret)
    home = reverse("takeoff_register", args=[bid.bid_id])
    assert "Add as a revised set" in client.get(home).content.decode()
    sent = client.post(home, {"action": "add_set", "file": str(file.pk)})
    url = reverse("takeoff_replace_set", args=[bid.bid_id, file.pk])
    assert sent.status_code == 302 and sent["Location"].startswith(url)
    text = client.get(url).content.decode()
    assert "<strong>0</strong> of 4 matched" in text  # no number on the register: no guess
    outsider = _client(team.outsider, team.outsider_secret)
    assert outsider.get(url).status_code in (403, 404)
    other = _bid(team, "SAMPLE-T16E3")
    assert (
        client.get(reverse("takeoff_replace_set", args=[other.bid_id, file.pk])).status_code == 404
    )


@pytest.mark.django_db
def test_t16e_each_file_is_checked_once_in_a_set(
    team: Team, monkeypatch: pytest.MonkeyPatch
) -> None:
    bid, old, file, new = _setup(team)
    seen: list[int] = []
    real = register._checked_path

    def spy(row: BidFile) -> Path:
        seen.append(row.pk)
        return real(row)

    monkeypatch.setattr(register, "_checked_path", spy)
    pairs = {new[1].pk: (old[1].pk, "1"), new[2].pk: (old[0].pk, "1")}
    assert replaceset.replace(bid, file, pairs, by=team.manager) == 0
    assert sorted(seen) == sorted({old[0].bid_file_id, file.pk})
    register._stored_path(file)
    register._stored_path(file)
    assert len(seen) == 4  # outside a set, every time


def test_bs115_a_page_whose_text_does_not_line_up_is_read_letter_by_letter(tmp_path: Path) -> None:
    import pypdfium2 as pdfium  # type: ignore[import-untyped]  # noqa: PLC0415

    path = tmp_path / "a.pdf"
    path.write_bytes(_set([_page("M-101")]))
    wanted = changes.words(path, 1)
    pdf = pdfium.PdfDocument(path)
    page = pdf[0]

    class Short:
        """The page, but its whole text comes back one letter short."""

        def get_textpage(self) -> Any:
            real = page.get_textpage()
            whole = real.get_text_range
            real.get_text_range = lambda *a, **k: whole(*a, **k)[:-1]
            return real

    assert changes.page_words(Short()) == wanted and "M-101" in [w.text for w in wanted]
    pdf.close()
