"""BS-117: "Measure again", "Add or remove marks" and "Add a cutout" start from the line's own
Confidence and columns, not from what the side panel was left at (design 8.1 step 6, 8.2, 8.3a).
The page's own script runs here in Node on a small stand-in for the browser's page, and what it
sends is saved by the real endpoint. SAMPLE data only."""

import json
import shutil
import subprocess
from html.parser import HTMLParser
from typing import Any

import pytest
from test_b18a_steps import Team
from test_b34_takeoff import team as team
from test_b35a_measure import _pts
from test_b35b_viewer import _config, _url
from test_b39b_manual import _rfi
from test_b167_takeoff_tools import BOX, RUN, _post
from test_t4_segments_slope_split import _line, _viewer

from app.takeoff import spaces
from app.takeoff.lineedit import edit_columns
from app.takeoff.measuredline import LINE_FIELDS, line_settings
from app.takeoff.models import Sheet
from app.takeoff.pages import STATIC

pytestmark = pytest.mark.django_db

COLUMNS = {
    **{name: f"SAMPLE {name}" for name in LINE_FIELDS},
    "linked_rfi_id": "RFI-SAMPLE-39", "units_per_purchase": "20",
}  # fmt: skip
LEFT_OVER = {  # what this browser remembers from the person's work on another line
    "description": "SAMPLE other work", "tag": "ZZ-9", "depth": "3",
    "fields": {"waste": "12", "system": "SAMPLE other system", "notes": "SAMPLE other note"},
}  # fmt: skip

# The few parts of a browser page that viewer.mjs uses, made from the page's own HTML.
BROWSER = """
import { readFileSync } from "node:fs";
const input = JSON.parse(readFileSync(0, "utf8")), sent = [], made = [];
const noop = () => {};
class El {
  #value = "";
  constructor(tag, attrs = {}, options = []) {
    this.tagName = tag.toUpperCase(); this.attrs = { ...attrs }; this.id = attrs.id || "";
    this.options = options; this.children = []; this.heard = {}; this.style = {}; this.rows = [];
    this.hidden = "hidden" in attrs; this.checked = "checked" in attrs; this.textContent = "";
    this.dataset = {}; this.classes = new Set((attrs.class || "").split(" ").filter(Boolean));
    for (const [k, v] of Object.entries(attrs)) if (k.startsWith("data-"))
      this.dataset[k.slice(5).replace(/-(.)/g, (_, c) => c.toUpperCase())] = v;
    const names = this.classes;
    this.classList = { contains: (n) => names.has(n), add: (n) => names.add(n),
      remove: (n) => names.delete(n),
      toggle: (n, on = !names.has(n)) => (on ? names.add(n) : names.delete(n)) };
    this.#value = attrs.value ?? (tag === "select"
      ? (options.find((o) => o.selected) || options[0])?.value ?? "" : "");
  }
  get value() { return this.#value; }
  set value(v) {  // a list keeps only a value it offers, as in a browser
    const text = String(v ?? "");
    this.#value = this.tagName === "SELECT" && !this.options.some((o) => o.value === text)
      ? "" : text;
  }
  set className(v) { v.split(" ").forEach((n) => this.classes.add(n)); }
  get selectedOptions() { return this.options.filter((o) => o.value === this.#value); }
  get firstElementChild() { return this.children[0] || new El("small"); }
  append(...nodes) { this.children.push(...nodes);
    if (this.tagName === "SELECT") this.options.push(...nodes); }
  replaceChildren(...nodes) { this.children = []; this.options = []; this.append(...nodes); }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return this.attrs[k] ?? null; }
  addEventListener(kind, act) { (this.heard[kind] ||= []).push(act); }
  fire(kind) { return Promise.all((this.heard[kind] || []).map((act) => act({ target: this }))); }
  insertRow() { const r = new El("tr"); this.rows.push(r); return r; }
  insertCell() { const c = new El("td"); this.append(c); return c; }
  getBoundingClientRect() { return { top: 0, left: 0, width: 900, height: 600 }; }
  querySelectorAll() { return []; }
  querySelector() { return null; }
}
for (const name of ["focus", "select", "remove", "scrollIntoView", "showModal", "close"])
  El.prototype[name] = noop;
const all = input.elements.map(([tag, attrs, options]) => new El(tag, attrs, options));
const fits = (node, selector) => {  // one plain selector: tag, #id, .class, [name], [name="value"]
  const parts = selector.trim().match(/^[a-z]+|#[\\w-]+|\\.[\\w-]+|\\[[^\\]]+\\]/g) || [];
  return parts.every((p) => {
    if (p[0] === "#") return node.id === p.slice(1);
    if (p[0] === ".") return node.classes.has(p.slice(1));
    if (p[0] !== "[") return node.tagName === p.toUpperCase();
    const [name, value] = p.slice(1, -1).split("=");
    return name in node.attrs && (!value || node.attrs[name] === value.replaceAll('"', ""));
  });
};
const find = (selector) => all.filter((n) => selector.split(",").some((s) => fits(n, s)));
const $ = (id) => all.find((n) => n.id === id) || null;
const store = new Map(Object.entries(input.store));
const answer = { item_id: "MECH-9001", tool: "Count", package: "MECH", layer: "MECH", unit: "EA",
  description: "SAMPLE new", tag: "", geometry: { marks: [["1", "1"]] },
  quantity: { value: "1", marker: "" }, ...input.answer };
const make = (tag) => { const n = new El(tag); made.push(n); return n; };
Object.assign(globalThis, {
  document: { body: new El("body"), hidden: true, getElementById: $, createElement: make,
    createElementNS: (_, tag) => make(tag), addEventListener: noop,
    querySelector: (s) => find(s)[0] || null, querySelectorAll: find },
  Option: class extends El { constructor(text, value) { super("option", { value }); } },
  localStorage: { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, v) },
  fetch: async (url, o) => { if (o?.method === "POST") sent.push(JSON.parse(o.body));
    return { ok: true, status: 201, json: async () => answer }; },
  addEventListener: noop, scrollBy: noop, innerWidth: 800, devicePixelRatio: 1,
  location: { search: "", reload: noop },
});
globalThis.window = globalThis;
$("viewer-config").textContent = JSON.stringify(input.config);
await import(input.viewer);
const panel = () => ({ description: $("description").value, tag: $("tag").value,
  confidence: $("confidence").value, fields: Object.fromEntries(
    find("[data-field]").filter((n) => n.value).map((n) => [n.dataset.field, n.value])) });
const press = (name, item) => find(`.${name}[data-item="${item}"]`)[0].fire("click");
const pick = (tool) => find(`[data-tool="${tool}"]`)[0].fire("click");
const save = () => $("finish").fire("click");
const memory = () => JSON.parse(store.get(input.memory) || "null");
"""
NO_PDF = (
    "data:text/javascript,export const GlobalWorkerOptions = {};"
    "export const getDocument = () => ({ promise: Promise.reject(new Error('no drawing here')) });"
)


class _Page(HTMLParser):
    """Every element of the page as [tag, attributes, options of a list]."""

    def __init__(self, html: str) -> None:
        super().__init__()
        self.found: list[list[Any]] = []
        self._list: list[Any] | None = None
        self._words: str | None = None  # the text of an option that gives no value
        self.feed(html)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        given = {k: v or "" for k, v in attrs}
        if tag == "option":
            self._end_option()
            if self._list is not None:
                chosen = "selected" in given
                self._list[2].append({"value": given.get("value", ""), "selected": chosen})
                self._words = None if "value" in given else ""
            return
        row: list[Any] = [tag, given, []]
        self.found.append(row)
        if tag == "select":
            self._list = row

    def handle_data(self, data: str) -> None:
        if self._words is not None:
            self._words += data

    def handle_endtag(self, tag: str) -> None:
        if tag in ("option", "select"):
            self._end_option()
        if tag == "select":
            self._list = None

    def _end_option(self) -> None:
        if self._words is not None and self._list is not None:
            self._list[2][-1]["value"] = self._words.strip()
        self._words = None


def _run(client: Any, sheet: Sheet, script: str, *, left_over: dict[str, Any] | None,
         answer: dict[str, Any] | None = None) -> Any:  # fmt: skip
    """Open the sheet's page with what the browser remembers, run `script`, give its result."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    html = client.get(_url(sheet)).content.decode()
    config = _config(html) | {"pdfjs": NO_PDF}
    config |= {k: (STATIC / f"{k}.mjs").as_uri() for k in ("vectors", "fill")}
    memory = f"bidsuite-takeoff-fields-{config['measurements_url']}"
    given = {
        "elements": _Page(html).found, "config": config, "memory": memory,
        "viewer": (STATIC / "viewer.mjs").as_uri(), "answer": answer or {},
        "store": {memory: json.dumps(left_over)} if left_over else {},
    }  # fmt: skip
    code = f"{BROWSER}\nconsole.log(JSON.stringify(await (async () => {{ {script} }})()));"
    done = subprocess.run(  # noqa: S603 (a fixed program and this file's own script)
        [node, "--input-type=module", "-e", code + "process.exit(0);"],
        input=json.dumps(given), capture_output=True, text=True, timeout=120,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def _saved(
    people: Team, sheet: Sheet, client: Any, url: str, tool: str, geometry: dict[str, Any],
    confidence: str,
) -> str:  # fmt: skip
    body = {"tool": tool, "geometry": geometry, "package": "MECH", "tag": "P-1",
            "description": "SAMPLE pipe", "confidence": confidence,
            "fields": {**COLUMNS, "waste": "5"}}  # fmt: skip
    _rfi(sheet.bid, people)
    made = _post(client, url, body)
    assert made.status_code == 201, made.content
    return str(made.json()["item_id"])


@pytest.mark.parametrize(("own", "left"), [("High", "Medium"), ("Medium", "High"), ("Low", "High")])
@pytest.mark.parametrize(
    ("button", "tool", "geometry"),
    [("redo", "Length", {"points": RUN}), ("redo", "Count", {"marks": _pts((5, 5), (9, 9))}),
     ("cutout", "Area", {"outline": BOX})],
)  # fmt: skip
def test_bs117_the_new_line_keeps_the_settings_of_the_line(
    team: Team, button: str, tool: str, geometry: dict[str, Any], own: str, left: str
) -> None:
    sheet, client, url = _viewer(team)
    item = _saved(team, sheet, client, url, tool, geometry, own)
    before = line_settings(_line(sheet, item))
    script = f"await press('{button}', '{item}'); await save(); return sent;"
    sent = _run(client, sheet, script, left_over={**LEFT_OVER, "confidence": left})
    assert len(sent) == 1 and sent[0]["replaces"] == item
    assert sent[0]["confidence"] == own
    assert sent[0]["tag"] == "P-1" and sent[0]["fields"] == {**COLUMNS, "waste": "5"}
    answer = _post(client, url, sent[0])
    assert answer.status_code == 201, answer.content
    new = _line(sheet, answer.json()["item_id"])
    assert new.item_id != item and new.confidence == own
    assert line_settings(new) == before


def test_bs117_the_person_may_still_change_a_value_before_saving(team: Team) -> None:
    sheet, client, url = _viewer(team)
    item = _saved(team, sheet, client, url, "Length", {"points": RUN}, "High")
    script = f"await press('redo', '{item}'); $('confidence').value = 'Low'; await save();"
    sent = _run(client, sheet, script + "return sent;", left_over=None)
    assert sent[0]["confidence"] == "Low"
    new = _post(client, url, sent[0]).json()["item_id"]
    assert _line(sheet, new).confidence == "Low"


def test_bs117_a_raster_sheet_still_holds_the_confidence_at_medium(team: Team) -> None:
    sheet, client, url = _viewer(team)
    Sheet.objects.filter(pk=sheet.pk).update(kind="Raster")
    item = _saved(team, sheet, client, url, "Count", {"marks": _pts((5, 5))}, "High")
    assert _line(sheet, item).confidence == "Medium"
    script = f"await press('redo', '{item}'); await save(); return sent;"
    sent = _run(client, sheet, script, left_over={**LEFT_OVER, "confidence": "High"})
    assert sent[0]["confidence"] == "Medium"
    asked = _post(client, url, {**sent[0], "confidence": "High"}).json()["item_id"]
    assert _line(sheet, asked).confidence == "Medium"


def test_bs117_the_values_come_from_the_line_as_it_stands_now(team: Team) -> None:
    """A line changed after it was measured, and a Location that only its space gave it."""
    sheet, client, url = _viewer(team)
    spaces.add(sheet, name="SAMPLE Room 1", outline=BOX, parent="", by=team.manager)
    body = {"tool": "Count", "geometry": {"marks": _pts((9, 9))}, "package": "MECH",
            "description": "SAMPLE valve", "confidence": "High"}  # fmt: skip
    line = _line(sheet, _post(client, url, body).json()["item_id"])
    assert line.location == "SAMPLE Room 1"
    edit_columns(line, by=team.estimator, description="SAMPLE gate valve", confidence="Low",
                 texts={"location": line.location, "system": "CHWS"})  # fmt: skip
    script = f"await press('redo', '{line.item_id}'); return panel();"
    got = _run(client, sheet, script, left_over={**LEFT_OVER, "confidence": "High"})
    assert got == {"description": "SAMPLE gate valve", "tag": "", "confidence": "Low",
                   "fields": {"system": "CHWS"}}  # fmt: skip


def test_bs117_a_line_just_saved_brings_its_own_settings(team: Team) -> None:
    """Its button works before the page is loaded again, after another line has been drawn."""
    sheet, client, _measure = _viewer(team)
    script = """await pick('Count'); $('description').value = 'SAMPLE mine'; await save();
      $('confidence').value = 'High';
      await made.find((n) => n.classes.has('redo')).fire('click'); return panel();"""
    its = {"confidence": "Low", "waste": "5", "columns": {"system": "CHWR"}}
    got = _run(client, sheet, script, left_over=None, answer=its)
    assert got == {"description": "SAMPLE new", "tag": "", "confidence": "Low",
                   "fields": {"system": "CHWR", "waste": "5"}}  # fmt: skip


def test_bs117_the_lines_settings_do_not_stay_for_the_next_new_line(team: Team) -> None:
    sheet, client, url = _viewer(team)
    item = _saved(team, sheet, client, url, "Length", {"points": RUN}, "Low")
    left = {**LEFT_OVER, "confidence": "High"}
    script = f"""$('bends').checked = true; await press('redo', '{item}');
      const during = [panel().confidence, $('bends').checked];
      await pick('Count'); const after = panel();
      await press('redo', '{item}'); await save();
      return {{ during, after, memory: memory(), sent: sent.length }};"""
    got = _run(client, sheet, script, left_over=left)
    assert got["during"] == ["Low", False]  # a tick left over adds no second line of fittings
    assert got["after"] == {k: v for k, v in left.items() if k != "depth"}
    assert got["memory"] == left and got["sent"] == 1
