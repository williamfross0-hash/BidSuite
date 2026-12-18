// BidSuite takeoff viewer (design 8.1 step 6, 8.3a rows 1-3; B35b).
// Renders one sheet with PDF.js, draws Count, Length, Area (with Add deduction) and Volume,
// and saves each measurement through the B35a endpoint. Check scale (B96, 8.1 step 4) picks
// the two ends of a written dimension and records the check through the scale-check endpoint.
// B109a: each measurement is saved with its Takeoff Detail line (confidence and the T4
// columns of the save panel); Highlight draws one line's geometry in red; the panel's fields
// are remembered in this browser between measurements and reloads (8.3a). Geometry is sent in PDF points; the
// server recomputes every quantity in Decimal (the readout here is a display aid only).
const cfg = JSON.parse(document.getElementById("viewer-config").textContent);
const $ = (id) => document.getElementById(id);
const SVG = "http://www.w3.org/2000/svg";
const stage = $("stage"), canvas = $("sheet"), svg = $("overlay");
const perPoint = cfg.scale.per_point ? Number(cfg.scale.per_point) : null;
const state = { tool: "", current: [], outline: null, deductions: [], zoom: 1.5, viewport: null };
let page = null, task = null, lit = "";
const MEMORY = `bidsuite-takeoff-fields-${cfg.measurements_url}`;
// The package is not restored after a reload: it starts blank unless the bid has one (8.1 step 6).
const remembered = ["description", "tag", "depth", "confidence"];

function fields() {
  const out = {};
  document.querySelectorAll("[data-field]").forEach((i) => { if (i.value.trim()) out[i.dataset.field] = i.value.trim(); });
  return out;
}

function remember() {
  // 8.3a "Package, system, size and other fields are remembered between measurements".
  const kept = { fields: fields() };
  remembered.forEach((id) => { kept[id] = $(id).value; });
  try { localStorage.setItem(MEMORY, JSON.stringify(kept)); } catch { /* storage off: page memory only */ }
}

function restore() {
  let kept = null;
  try { kept = JSON.parse(localStorage.getItem(MEMORY) || "null"); } catch { kept = null; }
  if (!kept) return;
  remembered.forEach((id) => {
    const node = $(id);
    if (kept[id] === undefined) return;
    if (node.tagName === "SELECT" && ![...node.options].some((o) => o.value === kept[id])) return;
    node.value = kept[id];
  });
  document.querySelectorAll("[data-field]").forEach((i) => { i.value = kept.fields?.[i.dataset.field] || ""; });
}

function say(text) { $("message").textContent = text; }

function colour(tag) {
  // 8.3a "Count marks are coloured by legend tag" (also labelled, so never colour alone).
  if (!tag) return "#555";
  let h = 0;
  for (const ch of tag) h = (h * 31 + ch.codePointAt(0)) % 360;
  return `hsl(${h}, 70%, 38%)`;
}

const toView = (p) => state.viewport.convertToViewportPoint(Number(p[0]), Number(p[1]));
const toPdf = (x, y) => state.viewport.convertToPdfPoint(x, y);

function el(name, attrs, parent = svg) {
  const node = document.createElementNS(SVG, name);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  parent.appendChild(node);
  return node;
}

function shape(points, closed, attrs, parent) {
  const pts = points.map((p) => toView(p).join(",")).join(" ");
  return el(closed ? "polygon" : "polyline", { points: pts, fill: "none", "stroke-width": 2, ...attrs }, parent);
}

function mark(p, tag, cls, parent) {
  const [x, y] = toView(p);
  const g = el("g", { class: cls }, parent);
  el("circle", { cx: x, cy: y, r: 6, fill: colour(tag), "fill-opacity": 0.5, stroke: colour(tag) }, g);
  if (tag) el("text", { x: x + 8, y: y - 8, fill: colour(tag), "font-size": 12 }, g).textContent = tag;
}

function drawMeasurement(m) {
  // Highlight a saved measurement again on its sheet (8.1 step 6); the Highlight button
  // draws one line in red on top of the rest (B109a).
  const g = el("g", { class: m.item_id === lit ? "lit" : "saved", "data-item": m.item_id });
  if (m.item_id === lit) {
    const geo = m.geometry, red = { stroke: "#c01c28", "stroke-width": 4 };
    if (m.tool === "Count") geo.marks.forEach((p) => { const [x, y] = toView(p); el("circle", { cx: x, cy: y, r: 10, fill: "none", ...red }, g); });
    else if (m.tool === "Length") shape(geo.points, false, red, g);
    else shape(geo.outline, true, red, g);
    return;
  }
  el("title", {}, g).textContent = `${m.item_id} ${m.tool} ${m.tag || ""}`;
  const geo = m.geometry;
  if (m.tool === "Count") geo.marks.forEach((p) => mark(p, m.tag, "", g));
  else if (m.tool === "Length") shape(geo.points, false, { stroke: "#1a5fb4" }, g);
  else {
    shape(geo.outline, true, { stroke: "#26a269", fill: "#26a269", "fill-opacity": 0.15 }, g);
    geo.deductions.forEach((d) => shape(d, true, { stroke: "#c01c28", "stroke-dasharray": "4 3" }, g));
  }
}

function dist(a, b) { return Math.hypot(a[0] - b[0], a[1] - b[1]); }
function pathLen(pts) { let t = 0; for (let i = 1; i < pts.length; i++) t += dist(pts[i - 1], pts[i]); return t; }
function areaOf(pts) {
  let t = 0;
  for (let i = 0; i < pts.length; i++) { const [a, b] = [pts[i], pts[(i + 1) % pts.length]]; t += a[0] * b[1] - b[0] * a[1]; }
  return Math.abs(t) / 2;
}
const real = (v, power = 1) => (perPoint === null ? null : v * perPoint ** power);
const shown = (v, unit) => (v === null ? "– (scale locked)" : `${v.toFixed(2)} ${unit}`);

function readout() {
  const pts = state.current, unit = cfg.scale.unit;
  let last = "–", total = "–";
  if (state.tool === "Count") total = `${pts.length} EA`;
  else if (pts.length > 1) last = shown(real(dist(pts.at(-2), pts.at(-1))), unit);
  if (state.tool === "Length" && pts.length > 1) total = shown(real(pathLen(pts)), unit);
  if (state.tool === "Area" || state.tool === "Volume") {
    const outline = state.outline || pts;
    if (outline.length > 2) {
      let net = areaOf(outline);
      state.deductions.forEach((d) => { net -= areaOf(d); });
      if (state.outline && pts.length > 2) net -= areaOf(pts);
      total = `${shown(real(net, 2), unit === "M" ? "M2" : "SF")} net`;
    }
  }
  $("readout").textContent = `Last segment: ${last} · Running total: ${total}`;
}

function redraw() {
  if (!state.viewport) return;  // the sheet is not shown yet
  svg.replaceChildren();
  svg.classList.toggle("taken-hidden", !$("show-taken").checked);
  cfg.measurements.forEach(drawMeasurement);
  const tag = $("tag").value.trim();
  if (state.tool === "Count") state.current.forEach((p) => mark(p, tag, "drawing"));
  else {
    if (state.outline) shape(state.outline, true, { stroke: "#26a269" });
    state.deductions.forEach((d) => shape(d, true, { stroke: "#c01c28" }));
    if (state.current.length) shape(state.current, false, { stroke: state.outline ? "#c01c28" : "#e66100" });
  }
  $("deduct").disabled = !["Area", "Volume"].includes(state.tool) || state.current.length < 3;
  readout();
}

async function render() {
  task?.cancel();  // Ctrl + wheel can ask again before the last render finished
  state.viewport = page.getViewport({ scale: state.zoom });
  canvas.width = state.viewport.width; canvas.height = state.viewport.height;
  svg.setAttribute("width", state.viewport.width); svg.setAttribute("height", state.viewport.height);
  stage.style.height = `${state.viewport.height}px`;
  redraw();
  task = page.render({ canvas, canvasContext: canvas.getContext("2d"), viewport: state.viewport });
  try { await task.promise; } catch (err) { if (err.name !== "RenderingCancelledException") throw err; }
}

function clear() { state.current = []; state.outline = null; state.deductions = []; redraw(); }

function choose(tool) {
  if (cfg.locked_because && !["Count", "Scale"].includes(tool)) { say(`Locked: ${cfg.locked_because}`); return; }
  state.tool = tool;
  document.querySelectorAll("[data-tool]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.tool === tool)));
  $("scale-pick")?.setAttribute("aria-pressed", String(tool === "Scale"));
  if (tool === "Scale") say("Click the two ends of a written dimension, then enter the stated scale and the written value.");
  clear();
}

function addDeduction() {
  // 8.3a "Draw an area, choose Add deduction and trace each opening".
  if (state.current.length < 3) return;
  if (state.outline) state.deductions.push(state.current); else state.outline = state.current;
  state.current = [];
  say("Trace the opening, then press Enter to save or Add deduction for another.");
  redraw();
}

function geometry() {
  const pts = state.current.map((p) => [p[0].toFixed(3), p[1].toFixed(3)]);
  const fix = (list) => list.map((p) => [p[0].toFixed(3), p[1].toFixed(3)]);
  if (state.tool === "Count") return { marks: pts };
  if (state.tool === "Length") return { points: pts };
  const deductions = state.deductions.map(fix);
  if (state.outline && state.current.length > 2) deductions.push(pts);
  return { outline: fix(state.outline || state.current), deductions };
}

async function saveScale() {
  // 8.1 step 4: the server works out pass or fail against the bid's tolerance.
  if (state.current.length !== 2) { say("Pick the two ends of a written dimension first."); return; }
  const [a, b] = state.current.map((p) => [p[0].toFixed(3), p[1].toFixed(3)]);
  const body = { first: a, second: b, stated_scale: $("stated-scale").value.trim(), written_value: $("written-value").value.trim() };
  const csrf = document.querySelector("[name=csrfmiddlewaretoken]").value;
  const answer = await fetch(cfg.scale_check_url, {
    method: "POST", credentials: "same-origin",
    headers: { "Content-Type": "application/json", "X-CSRFToken": csrf }, body: JSON.stringify(body),
  });
  const data = await answer.json();
  if (answer.status !== 201) { say(`Scale check not recorded: ${data.error}`); return; }
  say(`Scale check ${data.result}.${data.scaled_tools_open ? " Length, Area and Volume are open." : ` Still locked: ${data.locked_because}.`} Reloading the sheet…`);
  window.location.reload();  // the lock and the scale readout change
}

async function finish() {
  if (!state.tool) { say("Choose a tool first."); return; }
  if (state.tool === "Scale") { saveScale(); return; }
  const body = {
    tool: state.tool, geometry: geometry(), package: $("package").value,
    description: $("description").value, tag: $("tag").value.trim(),
    confidence: $("confidence").value, fields: fields(),
  };
  if (state.tool === "Volume" && $("depth").value.trim()) body.depth = $("depth").value.trim();
  const csrf = document.querySelector("[name=csrfmiddlewaretoken]").value;
  const answer = await fetch(cfg.measurements_url, {
    method: "POST", credentials: "same-origin",
    headers: { "Content-Type": "application/json", "X-CSRFToken": csrf }, body: JSON.stringify(body),
  });
  const data = await answer.json();
  if (answer.status !== 201) { say(`Not saved: ${data.error}`); return; }
  cfg.measurements.push(data);  // the panel stays filled (8.3a)
  remember();
  const lineRows = $("line-rows");
  if (lineRows) {
    const tr = lineRows.insertRow();
    tr.dataset.item = data.item_id;
    [data.item_id, data.description, data.package, `${data.quantity.value ?? data.quantity.marker} ${data.unit}`, $("confidence").value, "–"]
      .forEach((t) => { tr.insertCell().textContent = t; });
    $("line-count").textContent = String(lineRows.rows.length);
    $("no-lines")?.remove();
  }
  const rows = $("taken-rows");
  if (rows) {
    const tr = rows.insertRow();
    const q = `${data.quantity.value ?? data.quantity.marker} ${data.unit}`;
    tr.dataset.item = data.item_id;
    [data.item_id, data.tool, data.package, data.tag, data.description, q].forEach((t) => { tr.insertCell().textContent = t; });
    $("taken-count").textContent = String(rows.rows.length);
    $("empty")?.remove();
  }
  say(`Saved ${data.item_id}: ${data.quantity.value ?? data.quantity.marker} ${data.unit}`);
  clear();
}

async function makeLine(itemId) {
  // A measurement saved before B109a gets its line, with the panel's confidence and columns.
  const csrf = document.querySelector("[name=csrfmiddlewaretoken]").value;
  const answer = await fetch(cfg.measurements_url, {
    method: "POST", credentials: "same-origin",
    headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
    body: JSON.stringify({ line_for: itemId, confidence: $("confidence").value, fields: fields() }),
  });
  const data = await answer.json();
  if (answer.status !== 201) { say(`Line not made: ${data.error}`); return; }
  say(`Line made for ${itemId}. Reloading the sheet…`);
  window.location.reload();
}

svg.addEventListener("click", (e) => {
  if (!state.viewport) return;
  if (!state.tool) { say("Choose a tool first."); return; }
  const box = svg.getBoundingClientRect();
  let [x, y] = toPdf(e.clientX - box.left, e.clientY - box.top);
  const prev = state.current.at(-1);
  if (e.shiftKey && prev) {  // Shift draws straight lines
    if (Math.abs(x - prev[0]) >= Math.abs(y - prev[1])) y = prev[1]; else x = prev[0];
  }
  if (state.tool === "Scale" && state.current.length >= 2) state.current = [];  // start again
  state.current.push([x, y]);
  redraw();
});

document.addEventListener("keydown", (e) => {
  if (e.target.closest("input, select, textarea")) return;
  if (e.key === "Enter") { e.preventDefault(); finish(); }
  else if (e.key === "Escape") clear();
  else if (e.key === "Backspace") { e.preventDefault(); state.current.pop(); redraw(); }
});

stage.addEventListener("wheel", (e) => {
  if (!e.ctrlKey) return;  // Ctrl + wheel zooms
  e.preventDefault();
  state.zoom = Math.min(8, Math.max(0.25, state.zoom * (e.deltaY < 0 ? 1.1 : 1 / 1.1)));
  render();
}, { passive: false });

document.querySelectorAll("[data-tool]").forEach((b) => b.addEventListener("click", () => choose(b.dataset.tool)));
$("deduct").addEventListener("click", addDeduction);
$("finish").addEventListener("click", finish);
$("scale-pick")?.addEventListener("click", () => choose("Scale"));
$("scale-save")?.addEventListener("click", saveScale);
$("show-taken").addEventListener("change", redraw);  // 8.3a "Show taken off"
$("tag").addEventListener("input", redraw);
document.querySelectorAll(".highlight").forEach((b) => b.addEventListener("click", () => {
  lit = lit === b.dataset.item ? "" : b.dataset.item;
  b.setAttribute("aria-pressed", String(lit === b.dataset.item));
  redraw();
}));
document.querySelectorAll(".make-line").forEach((b) => b.addEventListener("click", () => makeLine(b.dataset.item)));
restore();

const pdfjs = await import(cfg.pdfjs);
pdfjs.GlobalWorkerOptions.workerSrc = cfg.worker;
try {
  const doc = await pdfjs.getDocument({ url: cfg.pdf, withCredentials: true }).promise;
  page = await doc.getPage(cfg.page);
  await render();
} catch (err) {
  say(`The sheet could not be shown: ${err.message}`);
}
