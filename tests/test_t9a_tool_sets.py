"""T9a (design 8.9.3 Saved tools and tool sets; the first part of AT-T38): the company's tool sets,
their versions, the export file and each bid's own copy. SAMPLE data only."""

import json
from typing import Any

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from test_b17b_wizard import _client
from test_b18a_steps import Team, _bid
from test_b34_takeoff import team as team
from test_b37_qa import _answer_all

from app.core import costcodes
from app.core.companysettings import SettingRefused
from app.core.models import ChangeLog, DownloadLog
from app.estimating.models import Bid
from app.takeoff import intake, toolsets
from app.takeoff.models import BidToolSet, ToolSet, ToolSetChangeRefused, ToolSetVersion

pytestmark = pytest.mark.django_db
PAGE = "/administration/company/tool-sets/"
DUCT: dict[str, Any] = {
    "name": "SAMPLE round duct 10 in", "tool": "Length", "package": "DUCT",
    "description": "SAMPLE 10 in round duct", "tag": "RD-10", "layer": "Supply",
    "slope": {"rise": "6", "run": "12"}, "waste": "5", "confidence": "High",
    "columns": {"system": "Supply air", "size": "10 in", "units_per_purchase": "10"},
}  # fmt: skip
SLAB: dict[str, Any] = {"name": "SAMPLE pad", "tool": "Volume", "description": "SAMPLE “pad” 6″"}
MARK: dict[str, Any] = {"name": "SAMPLE diffuser", "tool": "Count", "shape": "square",
                        "colour": "green"}  # fmt: skip
TOOLS = [DUCT, SLAB, MARK]


def _save(team: Team, name: str = "SAMPLE Ductwork", tools: Any = None, **more: Any) -> Any:
    given = TOOLS if tools is None else tools
    return toolsets.save_set(team.admin, name, given, reason="SAMPLE reason", **more)


def test_a_blank_stays_blank_and_wrong_values_are_refused() -> None:
    full = {**{n: "" for n in toolsets.FIELDS}, "name": " SAMPLE  pad ", "tool": "Volume",
            "slope": {}, "columns": {"notes": " "}}  # fmt: skip
    assert toolsets.clean_tool(full) == {"name": "SAMPLE pad", "tool": "Volume"}  # no depth
    assert toolsets.clean_tool(DUCT) == DUCT
    assert toolsets.clean_tool({**MARK, "package": "mech-"})["package"] == "MECH"
    assert toolsets.clean_tool({**DUCT, "waste": "0"})["waste"] == "0"  # typed, so kept
    for change, says in (
        ({"name": " "}, "enter the tool's name"),
        ({"tool": "Ruler"}, "choose what it measures"),
        ({"depth": "0"}, "the depth is a number above 0"),
        ({"depth": "NaN"}, "the depth is a number above 0"),
        ({"waste": "-1"}, "the waste % is a number 0 or more"),
        ({"hatch": "dots"}, "a Volume tool has no hatch"),
        ({"colour": "green"}, "a Volume tool has no colour"),
        ({"package": "TOO-LONG-1"}, "the package prefix"),
        ({"confidence": "Certain"}, "confidence: one of"),
        ({"columns": {"price": "5"}}, "not a Takeoff Detail column: price"),
        ({"price": "5"}, "not part of a saved tool: price"),
        ({"description": ["x"]}, "the description is text"),
        ({"layer": "x" * 61}, "60 characters"),
    ):
        with pytest.raises(toolsets.ToolRefused, match=says):
            toolsets.clean_tool({**SLAB, **change})
    with pytest.raises(toolsets.ToolRefused, match="two tools are named"):
        toolsets.clean_tools([SLAB, {**MARK, "name": "sample PAD"}])


def test_every_save_is_a_new_version(team: Team) -> None:
    first = _save(team)
    assert (first.version, first.tools) == (1, TOOLS)
    second = _save(team, name="sample ductwork", tools=[MARK, DUCT], base=1)  # the same set
    assert (second.version, second.tool_set_id) == (2, first.tool_set_id)
    first.refresh_from_db()
    assert first.tools == TOOLS
    with pytest.raises(ToolSetChangeRefused):
        first.save()
    log = ChangeLog.objects.filter(record_type__iexact="takeoff.toolsetversion").latest("pk")
    assert (log.person, log.reason) == (str(team.admin.pk), "SAMPLE reason")
    for given, says in (
        ({"tools": [MARK, DUCT]}, "nothing was changed"),
        ({"tools": [MARK], "base": 1}, "changed by someone else"),
    ):
        with pytest.raises(SettingRefused, match=says):
            _save(team, **given)
    with pytest.raises(SettingRefused, match="enter a reason"):
        toolsets.save_set(team.admin, "SAMPLE x", [], reason=" ")
    with pytest.raises(SettingRefused, match="only an Administrator"):
        toolsets.save_set(team.estimator, "SAMPLE x", [], reason="SAMPLE")
    assert ToolSetVersion.objects.count() == 2


def test_t9a_a_tool_set_survives_export_and_import(team: Team) -> None:
    saved = _save(team)
    file = toolsets.to_json("SAMPLE Ductwork", saved.tools)
    assert toolsets.from_json(file) == ("SAMPLE Ductwork", TOOLS)
    admin = _client(team.admin, team.admin_secret)
    out = admin.get(reverse("takeoff_tool_set_export", args=[saved.tool_set_id]))
    assert out.content == file and "Tool_set_SAMPLE_Ductwork.json" in out["Content-Disposition"]
    assert DownloadLog.objects.latest("download_id").file_ref == f"tool-set:{saved.tool_set_id}"
    # into another name: the same tools in the same order
    other = json.loads(file) | {"name": "SAMPLE Copy"}
    form = {"action": "import", "reason": "SAMPLE", "file": _file(json.dumps(other).encode())}
    assert admin.post(PAGE, form).status_code == 302
    assert toolsets.latest(ToolSet.objects.get(name="SAMPLE Copy")).tools == saved.tools
    for bad in (b"not json", b"\xff\xfe", b"[]", b'{"format": "other", "name": "x", "tools": []}',
                json.dumps(other | {"tools": [{"name": "x", "tool": "Count", "cost": 1}]}).encode(),
                b"x" * (toolsets.MOST_BYTES + 1)):  # fmt: skip
        refused = admin.post(PAGE, {**form, "file": _file(bad)})
        assert refused.status_code == 400 and b"Not saved" in refused.content
    assert ToolSet.objects.count() == 2


def _file(data: bytes) -> SimpleUploadedFile:
    return SimpleUploadedFile("SAMPLE.json", data, content_type="application/json")


def test_t9a_a_bid_keeps_its_copy_when_the_company_set_changes(team: Team) -> None:
    saved = _save(team)
    _save(team, name="SAMPLE Retired", tools=[MARK])
    _save(team, name="SAMPLE Retired", tools=[MARK], active=False)
    bid: Bid = _bid(team, "SAMPLE-T9A-1")
    _answer_all(bid, team)
    costcodes.choose_masterformat(team.admin, "SAMPLE choice")
    assert not BidToolSet.objects.filter(bid=bid).exists()
    intake.complete(bid, by=team.manager)
    copy = BidToolSet.objects.get(bid=bid)  # the retired set is not given out
    assert (copy.name, copy.tools, copy.company_version) == ("SAMPLE Ductwork", TOOLS, saved)
    _save(team, tools=[MARK])
    copy.refresh_from_db()
    assert copy.tools == TOOLS
    assert toolsets.copy_to_bid(bid, by=team.manager) == []  # what the bid has is left alone


def test_the_pages(team: Team) -> None:
    admin = _client(team.admin, team.admin_secret)
    assert PAGE in admin.get("/administration/").content.decode()
    assert 'id="none"' in admin.get(PAGE).content.decode()
    made = admin.post(PAGE, {"action": "new", "name": "SAMPLE Pipe", "reason": "SAMPLE"})
    assert made.status_code == 302
    again = admin.post(PAGE, {"action": "new", "name": "sample  pipe", "reason": "SAMPLE"})
    assert again.status_code == 400 and b"already" in again.content
    pk = ToolSet.objects.get().pk
    url = f"{PAGE}{pk}/"

    def tools() -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = toolsets.latest(ToolSet.objects.get()).tools
        return found

    def act(**form: str) -> Any:
        base = str(toolsets.latest(ToolSet.objects.get()).version)
        return admin.post(url, {"base": base, "reason": "SAMPLE", **form})

    assert act(action="add", name="SAMPLE run", tool="Length", slope_rise="6", slope_run="12",
               column_size="2 in", waste="5").status_code == 302  # fmt: skip
    assert act(action="add", name="SAMPLE valve", tool="Count", shape="star").status_code == 302
    assert tools() == [
        {"name": "SAMPLE run", "tool": "Length", "slope": {"rise": "6", "run": "12"},
         "waste": "5", "columns": {"size": "2 in"}},
        {"name": "SAMPLE valve", "tool": "Count", "shape": "star"},
    ]  # fmt: skip
    form = admin.get(url + "?edit=0").content.decode()
    assert 'value="SAMPLE run"' in form and 'value="2 in"' in form and "Save the change" in form
    assert act(action="change", at="0", name="SAMPLE run", tool="Length").status_code == 302
    assert tools()[0] == {"name": "SAMPLE run", "tool": "Length"}
    assert act(action="up", at="1").status_code == 302
    assert [t["name"] for t in tools()] == ["SAMPLE valve", "SAMPLE run"]
    assert act(action="up", at="0").status_code == 400
    assert act(action="remove", at="9").status_code == 400
    wrong = act(action="add", name="SAMPLE bad", tool="Count", depth="3")
    assert wrong.status_code == 400 and b"a Count tool has no depth" in wrong.content
    assert b'value="SAMPLE bad"' in wrong.content  # what was typed is kept
    stale = act(action="remove", at="0", base="1")
    assert stale.status_code == 409 and len(tools()) == 2
    assert act(action="remove", at="0").status_code == 302 and len(tools()) == 1
    assert act(action="retire").status_code == 302
    assert not toolsets.latest(ToolSet.objects.get()).active
    assert "New bids do not get this set" in admin.get(url).content.decode()
    assert act(action="restore").status_code == 302

    user = _client(team.estimator, team.estimator_secret)
    for address in (PAGE, url, f"{url}export/"):
        assert user.get(address).status_code == 403
    assert user.post(url, {"action": "retire", "reason": "SAMPLE"}).status_code == 403
    assert admin.get(f"{PAGE}999999/").status_code == 404
