// BidSuite takeoff viewer (design 8.1 step 6, 8.3a rows 1-3; B35b).
// Renders one sheet with PDF.js, draws Count, Length, Area (with Add deduction) and Volume,
// and saves each measurement through the B35a endpoint. Check scale (B96, 8.1 step 4) picks
// the two ends of a written dimension and records the check through the scale-check endpoint.
// B109a: each measurement is saved with its Takeoff Detail line (confidence and the T4
// columns of the save panel); Highlight draws one line's geometry in red; the panel's fields
// are remembered in this browser between measurements and reloads (8.3a). Geometry is sent in PDF points; the
// server recomputes every quantity in Decimal (the readout here is a display aid only).
// B165 (BS-099): every key has a button (Undo point, Clear, Save, Zoom in, Zoom out, Fit width),
// the sheet opens at Fit width, and choosing a tool says what to do next.
// B166: markups (Note, Arrow, Cloud, Highlight, Dimension: never a quantity), a Ruler that saves
// nothing, Move the sheet by dragging, Rectangle (two clicks) for Area and Volume, Close the loop
// for a perimeter, and drops and risers added to a Length.
// B167: tools sit in a strip left of the drawing and each tool shows only its own options; Wall
// area (run x height), slope, curves (drawn as short straight pieces), a count at each bend, a
// detail's own scale, snap, rotate, the earlier revision laid under the sheet, dragging a point
// before saving, and Measure again (the old line is superseded, never changed).
const cfg = JSON.parse(document.getElementById("viewer-config").textContent);
const $ = (id) => document.getElementById(id);
const SVG = "http://www.w3.org/2000/svg";
const stage = $("stage"), canvas = $("sheet"), svg = $("overlay");
const TURN = `bidsuite-takeoff-turn-${cfg.measurements_url}`;
const state = { tool: "", current: [], outline: null, deductions: [], zoom: 1.5, viewport: null, steps: [], arc: null, curve: false, replaces: "", panel: null, turn: 0, region: null, typed: null, edges: [], edge: null, symbols: null };
try { state.turn = [0, 90, 180, 270].includes(Number(localStorage.getItem(TURN))) ? Number(localStorage.getItem(TURN)) : 0; } catch { state.turn = 0; }
let page = null, task = null, lit = "", pdfjs = null, oldPage = null;
// 8.9.1 Scale regions: the smallest rectangle holding a point; its scale is used by itself.
const spread = (r) => (r[2] - r[0]) * (r[3] - r[1]);
function regionAt(p) {
  return cfg.views.filter((v) => v.region && p[0] >= +v.region[0] && p[1] >= +v.region[1] && p[0] <= +v.region[2] && p[1] <= +v.region[3])
    .sort((a, b) => spread(a.region) - spread(b.region))[0] || null;
}
const drawnPoints = () => [...(state.outline || []), ...state.deductions.flatMap((d) => (Array.isArray(d) ? d : [])), ...state.current];
const regionNow = () => { const p = drawnPoints()[0]; return p ? regionAt(p) : null; };
const crossesScales = () => new Set(drawnPoints().map((p) => regionAt(p)?.name ?? "")).size > 1;
function scaleNow(name) {
  // The scale a measurement is read at: the sheet's, or a detail's own (B167). A display aid.
  const view = name === undefined && regionNow() || cfg.views.find((v) => v.name === (name ?? $("scale-used")?.value ?? ""));
  if (view) return { per: view.per_point ? Number(view.per_point) : null, unit: view.unit };
  return { per: cfg.scale.per_point ? Number(cfg.scale.per_point) : null, unit: cfg.scale.unit };
}
function feetInches(feet) {
  // 8.9.1 Display precision: 20'-0 13/16", to the nearest 1/16 inch; the same as the server's.
  const total = Math.round(feet * 192), rest = total % 192, whole = Math.floor(rest / 16);
  let part = rest % 16, of = 16;
  while (part && part % 2 === 0) { part /= 2; of /= 2; }
  return `${Math.floor(total / 192)}'-${whole}${part ? ` ${part}/${of}` : ""}"`;
}
const inFeet = (unit) => cfg.feet_inches && unit === "LF";
const lengthText = (v, unit) => (inFeet(unit) ? feetInches(v) : `${v.toFixed(2)} ${unit}`);
const HINTS = {
  Count: "Count: click each item on the drawing, then press Save the measurement.",
  Length: "Length: click along the run, point by point, then press Save the measurement.",
  Area: "Area: click each corner of the outline, then press Save the measurement. Add deduction takes an opening out.",
  Wall: "Wall area: click along the wall or run, enter the Height in the side panel, then press Save the measurement.",
  Volume: "Volume: click each corner of the outline, enter the Depth in the side panel, then press Save the measurement.",
  Note: "Note: type the text in the bar above, then click where the note goes.",
  Arrow: "Arrow: click the tail, then the tip. Text is optional.",
  Cloud: "Cloud: click two opposite corners.",
  Highlight: "Highlight: click two opposite corners.",
  Dimension: "Dimension: click two points. It is kept as a markup, not as a takeoff line.",
  Ruler: "Ruler: click two points to read the distance. Nothing is saved.",
  Angle: "Angle: click a point on one line, the corner, then a point on the other line. Nothing is saved unless you press Keep as a note.",
  Diameter: "Diameter: click two points across the circle. Nothing is saved unless you press Keep as a note.",
  Radius: "Radius: click the centre, then a point on the edge. Nothing is saved unless you press Keep as a note.",
  Radius3: "3-point radius: click three points on the edge of the curve. Nothing is saved unless you press Keep as a note.",
  Table: "Quantity table: click where its top left corner goes on the sheet.",
  Space: "Space: click two opposite corners of a room, or every corner of it, then enter its name in the side panel and press Save the space.",
  Move: "Move the sheet: hold the mouse button down on the drawing and drag.",
};
const MARKUPS = ["Note", "Arrow", "Cloud", "Highlight", "Dimension"];
// 8.9.2 look-only checks: the tool, its name on the server and how many clicks it takes.
const CHECKS = { Angle: ["Angle", 3], Diameter: ["Diameter", 2], Radius: ["Radius", 2], Radius3: ["3-point radius", 3] };
function checkValue(kind, p, per, unit) {
  // The value of a check from its points (PDF points); null while it is not complete.
  if (p.length < CHECKS_BY_NAME[kind]) return null;
  if (kind === "Angle") {
    const u = [p[0][0] - p[1][0], p[0][1] - p[1][1]], v = [p[2][0] - p[1][0], p[2][1] - p[1][1]];
    if (!Math.hypot(...u) || !Math.hypot(...v)) return null;
    return `Angle ${((Math.atan2(Math.abs(u[0] * v[1] - u[1] * v[0]), u[0] * v[0] + u[1] * v[1]) * 180) / Math.PI).toFixed(2)}°`;
  }
  let size = dist(p[0], p[1]);
  if (kind === "3-point radius") {
    const twice = Math.abs((p[1][0] - p[0][0]) * (p[2][1] - p[0][1]) - (p[2][0] - p[0][0]) * (p[1][1] - p[0][1]));
    const sides = dist(p[0], p[1]) * dist(p[1], p[2]) * dist(p[2], p[0]);
    if (!sides || twice / sides < 1e-9) return "the three points lie on a line";
    size = sides / (2 * twice);
  }
  if (per === null) return "scale not checked";
  return `${kind === "Diameter" ? "Diameter" : "Radius"} ${lengthText(size * per, unit)}${kind === "3-point radius" ? " (3 points)" : ""}`;
}
const CHECKS_BY_NAME = Object.fromEntries(Object.values(CHECKS));
function drawCheck(kind, points, text, parent, id) {
  const pts = points.map(toView), g = el("g", { class: "markup check", "data-markup": id ?? "", "data-check": kind }, parent);
  if (pts.length > 1) el("polyline", { points: pts.map((p) => p.join(",")).join(" "), fill: "none", stroke: INK, "stroke-width": 1.5, "stroke-dasharray": kind === "3-point radius" ? "2 3" : "6 3" }, g);
  if (kind === "Radius" && pts.length === 2) el("circle", { cx: pts[0][0], cy: pts[0][1], r: dist(pts[0], pts[1]), fill: "none", stroke: INK, "stroke-width": 1, "stroke-opacity": 0.5 }, g);
  pts.forEach((p) => el("circle", { cx: p[0], cy: p[1], r: 3.5, fill: INK }, g));
  const at = pts[kind === "Angle" && pts.length > 1 ? 1 : 0];
  if (text) label(at[0] + 8, at[1] - 8, text, g);
}
const TWO_CLICKS = ["Scale", "Region", "Symbol", "Ruler", "Arrow", "Cloud", "Highlight", "Dimension"];
const INK = "#813d9c";  // markups: one colour that no takeoff shape uses
const isArea = () => ["Area", "Volume"].includes(state.tool);
const isLine = () => ["Length", "Wall"].includes(state.tool);
const SCALED = ["Length", "Wall", "Area", "Volume"];
const MEMORY = `bidsuite-takeoff-fields-${cfg.measurements_url}`;
// The package is not restored after a reload: it starts blank unless the bid has one (8.1 step 6).
const remembered = ["description", "tag", "depth", "confidence"];

function fields() {
  const out = {};
  document.querySelectorAll("[data-field]").forEach((i) => { if (i.value.trim()) out[i.dataset.field] = i.value.trim(); });
  return out;
}

function panelNow() {
  const now = { fields: fields() };
  remembered.forEach((id) => { now[id] = $(id).value; });
  return now;
}

function remember() {
  // 8.3a "Package, system, size and other fields are remembered between measurements".
  try { localStorage.setItem(MEMORY, JSON.stringify(panelNow())); } catch { /* storage off: page memory only */ }
}

function restore() {
  let kept = null;
  try { kept = JSON.parse(localStorage.getItem(MEMORY) || "null"); } catch { kept = null; }
  if (kept) fillPanel(kept);
}

function fillPanel(kept) {
  remembered.forEach((id) => {
    const node = $(id);
    if (kept[id] === undefined) return;
    if (node.tagName === "SELECT" && ![...node.options].some((o) => o.value === kept[id])) return;
    node.value = kept[id];
  });
  document.querySelectorAll("[data-field]").forEach((i) => { i.value = kept.fields?.[i.dataset.field] || ""; });
}

function dropAgain() {
  // BS-117: a line is no longer being measured again. Its values leave the panel, so that the
  // next new line does not take them; what the person had entered comes back.
  if (!state.replaces) return;
  state.replaces = "";
  fillPanel(state.panel);
}

function steady(change) {
  // BS-106: a hint or a tool's options must not move the drawing under the mouse.
  const before = stage.getBoundingClientRect().top;
  change();
  const moved = stage.getBoundingClientRect().top - before;
  if (moved && !document.body.classList.contains("takeoff-full")) window.scrollBy(0, moved);
}
function say(text) { steady(() => { $("message").textContent = text; }); }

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

// 8.9.2 Count marks: eight shapes and eight colours (also labelled by tag, so never colour alone).
const PALETTE = { blue: "#1a5fb4", orange: "#c64600", green: "#26a269", red: "#c01c28", purple: "#813d9c", brown: "#865e3c", pink: "#c2477f", grey: "#5e5c64" };
const ring = (n, r, turn = 0, inner = 0) => Array.from({ length: inner ? n * 2 : n }, (_, i) => {
  const a = turn + (i * Math.PI * 2) / (inner ? n * 2 : n), k = inner && i % 2 ? inner : r;
  return `${(k * Math.sin(a)).toFixed(2)},${(-k * Math.cos(a)).toFixed(2)}`;
}).join(" ");
const MARKS = {
  square: () => ["polygon", { points: ring(4, 8.5, Math.PI / 4) }],
  triangle: () => ["polygon", { points: ring(3, 8) }],
  diamond: () => ["polygon", { points: ring(4, 8) }],
  hexagon: () => ["polygon", { points: ring(6, 7.5, Math.PI / 6) }],
  star: () => ["polygon", { points: ring(5, 9, 0, 4) }],
  cross: () => ["path", { d: "M-6,-6 L6,6 M-6,6 L6,-6", "stroke-width": 3, fill: "none" }],
  tick: () => ["path", { d: "M-7,0 L-2,6 L7,-6", "stroke-width": 3, fill: "none" }],
};
function mark(p, tag, cls, parent, style) {
  const [x, y] = toView(p);
  const g = el("g", { class: cls }, parent);
  const ink = PALETTE[style?.colour] || colour(tag);
  const drawn = MARKS[style?.shape]?.();  // the default circle keeps its cx and cy
  // 8.9.3 Real-size marks: at the scale in use where the mark is, else the fixed screen size.
  const per = Number((regionAt([Number(p[0]), Number(p[1])]) || cfg.scale).per_point) || 0, size = Number(style?.size) || 0;
  const half = per && size ? (size / per / 2) * state.zoom : 0, k = half ? half / 8 : 1;
  const [name, attrs] = drawn ? [drawn[0], { ...drawn[1], transform: `translate(${x} ${y})${half ? ` scale(${k})` : ""}` }] : ["circle", { cx: x, cy: y, r: half || 6 }];
  el(name, { fill: ink, "fill-opacity": 0.5, stroke: ink, ...attrs, "data-shape": style?.shape || "circle", "data-real": half ? size : "", "vector-effect": "non-scaling-stroke" }, g);
  if (tag) el("text", { x: x + 9, y: y - 9, fill: ink, "font-size": 12 }, g).textContent = tag;
}
function markShape(tag, style, parent) {  // a sample of a count's mark, without its tag
  const ink = PALETTE[style?.colour] || colour(tag), [name, attrs] = MARKS[style?.shape]?.() || ["circle", { cx: 0, cy: 0, r: 6 }];
  el(name, { fill: ink, "fill-opacity": 0.5, stroke: ink, ...attrs }, parent);
}
const markEntered = () => ({ shape: $("mark-shape").value, colour: $("mark-colour").value, size: $("mark-size").value.trim() });

// 8.9.2 Ellipse and circle deductions: {ellipse: [corner, corner]} or {circle: [centre, edge]}.
const roundKind = (d) => (Array.isArray(d) ? "" : Object.keys(d)[0]);
const nums = (list) => list.map((p) => [Number(p[0]), Number(p[1])]);
function openingArea(d) {
  const kind = roundKind(d);
  if (!kind) return areaOf(d);
  const [a, b] = nums(d[kind]);
  return kind === "circle" ? Math.PI * ((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) : (Math.PI * Math.abs(b[0] - a[0]) * Math.abs(b[1] - a[1])) / 4;
}
function drawOpening(d, attrs, parent) {
  const kind = roundKind(d);
  if (!kind) return shape(d, true, attrs, parent);
  const [a, b] = nums(d[kind]), va = toView(a), vb = toView(b);
  if (kind === "circle") return el("circle", { cx: va[0], cy: va[1], r: dist(va, vb), fill: "none", "stroke-width": 2, ...attrs, "data-opening": kind }, parent);
  return el("ellipse", { cx: (va[0] + vb[0]) / 2, cy: (va[1] + vb[1]) / 2, rx: Math.abs(vb[0] - va[0]) / 2, ry: Math.abs(vb[1] - va[1]) / 2, fill: "none", "stroke-width": 2, ...attrs, "data-opening": kind }, parent);
}

// 8.9.3 Layers: a measurement's layer is its package unless it names another. Hiding a layer
// hides its shapes only; a highlighted line is always drawn.
const hidden = new Set(cfg.choices.hidden_layers || []);
const layersHere = () => [...new Set(cfg.measurements.map((m) => m.layer))].sort();
async function prefer(change) {  // kept with the person's account
  const [status, data] = await post(cfg.choices_url, change);
  if (status !== 200) say(`Your viewer choice was not kept: ${data.error}`);
}
function layersChanged() {
  const here = layersHere(), away = here.filter((n) => hidden.has(n)), rows = $("layer-rows");
  rows.replaceChildren(...here.map((name) => {
    const li = document.createElement("li"), lab = document.createElement("label"), box = document.createElement("input"), only = document.createElement("button");
    const n = cfg.measurements.filter((m) => m.layer === name).length;
    box.type = "checkbox"; box.className = "layer"; box.value = name; box.checked = !hidden.has(name);
    box.addEventListener("change", () => { if (box.checked) hidden.delete(name); else hidden.add(name); keepLayers(); });
    lab.append(box, ` ${name} (${n})`);
    only.type = "button"; only.className = "only-layer"; only.dataset.layer = name; only.textContent = "Only this one";
    only.addEventListener("click", () => { here.forEach((x) => (x === name ? hidden.delete(x) : hidden.add(x))); keepLayers(); });
    li.append(lab, " ", only);
    return li;
  }));
  $("no-layers").hidden = here.length > 0;
  $("layers-hidden").hidden = !away.length;
  $("layers-hidden").textContent = `${away.length} layer${away.length === 1 ? "" : "s"} hidden: show all`;
}
function keepLayers() { layersChanged(); redraw(); prefer({ hidden_layers: [...hidden] }); }

// 8.9.3 Hatch: how an area is filled on the drawing. Plain is the light fill used before.
const HATCH = { diagonal: "M0,10 L10,0", cross: "M0,10 L10,0 M0,0 L10,10", horizontal: "M0,5 L10,5", vertical: "M5,0 L5,10" };
function hatchDefs(defs) {
  [...Object.keys(HATCH), "dots"].forEach((name) => {
    const p = el("pattern", { id: `hatch-${name}`, width: 10, height: 10, patternUnits: "userSpaceOnUse" }, defs);
    if (name === "dots") el("circle", { cx: 5, cy: 5, r: 1.8, fill: "#26a269" }, p);
    else el("path", { d: HATCH[name], stroke: "#26a269", "stroke-width": 1.2, fill: "none" }, p);
  });
}
const hatchFill = (name) => (!name ? { fill: "#26a269", "fill-opacity": 0.15 } : name === "solid" ? { fill: "#26a269", "fill-opacity": 0.45 } : { fill: `url(#hatch-${name})`, "fill-opacity": 0.8 });
function caption(m, g) {
  // 8.9.3 Captions: the quantity and unit on the shape, as saved; an Unknown is said so.
  if (!$("show-captions").checked) return;
  const geo = m.geometry, pts = nums(geo.marks || geo.points || geo.outline).map(toView);
  const mid = geo.outline ? [pts.reduce((t, p) => t + p[0], 0) / pts.length, pts.reduce((t, p) => t + p[1], 0) / pts.length]
    : geo.marks ? [pts[0][0], pts[0][1] + 22] : halfway(pts);
  const v = m.quantity.value, said = v === null ? `Unknown ${m.unit}` : inFeet(m.unit) ? feetInches(Number(v)) : `${geo.marks ? Number(v) : Number(v).toFixed(2)} ${m.unit}`;
  label(mid[0] + 4, mid[1] - 5, said, el("g", { class: "caption" }, g));
}
function halfway(pts) {
  let left = pathLen(pts) / 2;
  for (let i = 1; i < pts.length; i++) {
    const d = dist(pts[i - 1], pts[i]);
    if (d >= left && d > 0) return [0, 1].map((k) => pts[i - 1][k] + ((pts[i][k] - pts[i - 1][k]) * left) / d);
    left -= d;
  }
  return pts[0];
}

function drawMeasurement(m) {
  if (hidden.has(m.layer) && m.item_id !== lit) return;
  // Highlight a saved measurement again on its sheet (8.1 step 6); the Highlight button
  // draws one line in red on top of the rest (B109a).
  const g = el("g", { class: m.item_id === lit ? "lit" : "saved", "data-item": m.item_id });
  if (m.item_id === lit) {
    const geo = m.geometry, red = { stroke: "#c01c28", "stroke-width": 4 };
    if (m.tool === "Count") geo.marks.forEach((p) => { const [x, y] = toView(p); el("circle", { cx: x, cy: y, r: 10, fill: "none", ...red }, g); });
    else if (geo.points) { shape(geo.points, false, red, g); segmentLabels(geo.points.map((p) => [Number(p[0]), Number(p[1])]), g, geo.scale_view ?? ""); }
    else { shape(geo.outline, true, red, g); segmentLabels([...geo.outline, geo.outline[0]].map((p) => [Number(p[0]), Number(p[1])]), g, geo.scale_view ?? ""); }
    return;
  }
  el("title", {}, g).textContent = `${m.item_id} ${m.tool} ${m.tag || ""}`;
  const geo = m.geometry;
  if (m.tool === "Count") geo.marks.forEach((p) => mark(p, m.tag, "", g, geo.mark));
  else if (m.tool === "Length") shape(geo.points, false, { stroke: "#1a5fb4" }, g);
  else if (geo.points) shape(geo.points, false, { stroke: "#26a269", "stroke-width": 5, "stroke-opacity": 0.6 }, g);  // wall area
  else {
    shape(geo.outline, true, { stroke: "#26a269", ...hatchFill(geo.hatch) }, g);
    geo.deductions.forEach((d) => drawOpening(d, { stroke: "#c01c28", "stroke-dasharray": "4 3" }, g));
  }
  caption(m, g);
}

function cloudPath(a, b) {
  // A box drawn with small arcs along each side.
  const [x1, y1] = [Math.min(a[0], b[0]), Math.min(a[1], b[1])], [x2, y2] = [Math.max(a[0], b[0]), Math.max(a[1], b[1])];
  const side = (xa, ya, xb, yb) => {
    const n = Math.max(1, Math.round(Math.hypot(xb - xa, yb - ya) / 16));
    let d = "";
    for (let i = 1; i <= n; i++) d += ` A 8 8 0 0 1 ${xa + ((xb - xa) * i) / n} ${ya + ((yb - ya) * i) / n}`;
    return d;
  };
  return `M ${x1} ${y1}${side(x1, y1, x2, y1)}${side(x2, y1, x2, y2)}${side(x2, y2, x1, y2)}${side(x1, y2, x1, y1)} Z`;
}

function label(x, y, text, parent) {
  if (!text) return;
  const t = el("text", { x, y, fill: INK, "font-size": 13, "font-weight": 600, stroke: "#fff", "stroke-width": 3, "paint-order": "stroke" }, parent);
  t.textContent = text;
}

function drawMarkup(m, parent = svg) {
  // B166: a markup is drawn from its PDF points, like a measurement, and is never a quantity.
  if (m.kind === "Table") { drawTable(m.geometry.table, m.geometry.points[0], { "data-markup": m.id }); return; }
  if (m.kind === "Check") { drawCheck(m.geometry.check, m.geometry.points.map((p) => [Number(p[0]), Number(p[1])]), m.text, parent, m.id); return; }
  const pts = m.geometry.points.map(toView), g = el("g", { class: "markup", "data-markup": m.id ?? "" }, parent);
  const [a, b] = [pts[0], pts[1] || pts[0]];
  if (m.kind === "Note") {
    el("rect", { x: a[0] - 5, y: a[1] - 5, width: 10, height: 10, fill: INK }, g);
    label(a[0] + 9, a[1] + 4, m.text, g);
  } else if (m.kind === "Arrow") {
    el("line", { x1: a[0], y1: a[1], x2: b[0], y2: b[1], stroke: INK, "stroke-width": 2.5, "marker-end": "url(#arrow-head)" }, g);
    label(a[0] + 6, a[1] - 6, m.text, g);
  } else if (m.kind === "Cloud") {
    el("path", { d: cloudPath(a, b), fill: "none", stroke: INK, "stroke-width": 2 }, g);
    label(Math.min(a[0], b[0]), Math.min(a[1], b[1]) - 12, m.text, g);
  } else if (m.kind === "Highlight") {
    el("rect", { x: Math.min(a[0], b[0]), y: Math.min(a[1], b[1]), width: Math.abs(b[0] - a[0]), height: Math.abs(b[1] - a[1]), fill: "#f6d32d", "fill-opacity": 0.4, stroke: "#e5a50a" }, g);
    label(Math.min(a[0], b[0]), Math.min(a[1], b[1]) - 5, m.text, g);
  } else {
    el("line", { x1: a[0], y1: a[1], x2: b[0], y2: b[1], stroke: INK, "stroke-width": 1.5, "stroke-dasharray": "6 3" }, g);
    pts.slice(0, 2).forEach((p) => el("circle", { cx: p[0], cy: p[1], r: 3.5, fill: INK }, g));
    const at = scaleNow(m.geometry.scale_view ?? (m.id === undefined ? undefined : ""));
    const real_ = at.per === null ? null : dist(m.geometry.points[0].map(Number), m.geometry.points[1].map(Number)) * at.per;
    const said = real_ === null ? "scale not checked" : lengthText(real_, at.unit);
    label((a[0] + b[0]) / 2 + 6, (a[1] + b[1]) / 2 - 6, m.text ? `${said} – ${m.text}` : said, g);
  }
}

function dist(a, b) { return Math.hypot(a[0] - b[0], a[1] - b[1]); }
function pathLen(pts) { let t = 0; for (let i = 1; i < pts.length; i++) t += dist(pts[i - 1], pts[i]); return t; }
function areaOf(pts) {
  let t = 0;
  for (let i = 0; i < pts.length; i++) { const [a, b] = [pts[i], pts[(i + 1) % pts.length]]; t += a[0] * b[1] - b[0] * a[1]; }
  return Math.abs(t) / 2;
}
const real = (v, power = 1) => (scaleNow().per === null ? null : v * scaleNow().per ** power);
const num = (id) => { const v = Number($(id).value.trim()); return $(id).value.trim() && Number.isFinite(v) ? v : null; };
function slopeFactor() {
  // 8.9.2: a rise in a run, degrees or a percent grade; all become rise over run.
  const kind = $("slope-kind").value, v = num("slope-rise"), run = num("slope-run");
  if (v === null || v < 0) return 1;
  if (kind === "degrees") return v >= 90 ? 1 : 1 / Math.cos((v * Math.PI) / 180);
  if (kind === "percent") return Math.hypot(v, 100) / 100;
  return !run || run < 0 ? 1 : Math.hypot(v, run) / run;
}
function slopeEntered() {
  const kind = $("slope-kind").value, v = $("slope-rise").value.trim(), run = $("slope-run").value.trim();
  if (kind === "ratio") return v || run ? { rise: v, run } : null;
  return v ? { [kind]: v } : null;
}
function slopeKind(kind) {
  $("slope-kind").value = kind;
  $("slope-rise-label").textContent = { ratio: "Rise", degrees: "Degrees", percent: "Percent" }[kind];
  $("slope-run-box").hidden = kind !== "ratio";
}
function segmentLabels(points, parent, view) {
  // 8.9.2 Segment values: each segment's real length beside its middle (a display aid). A
  // saved line is labelled at the scale it was measured at (BS-109).
  const at = scaleNow(view);
  if (!$("show-segments").checked || at.per === null) return;
  for (let i = 1; i < points.length; i++) {
    const a = toView(points[i - 1]), b = toView(points[i]);
    if (dist(a, b) < 28) continue;  // too short to label (a curve's small pieces)
    label((a[0] + b[0]) / 2 + 4, (a[1] + b[1]) / 2 - 4, inFeet(at.unit) ? feetInches(dist(points[i - 1], points[i]) * at.per) : (dist(points[i - 1], points[i]) * at.per).toFixed(2), parent);
  }
}
function alsoEntered() {
  const also = {};
  if ($("also-perimeter").checked) also.perimeter = true;
  if ($("also-wall").checked) also.wall = { height: $("also-height").value.trim() };
  if ($("also-volume").checked) also.volume = { depth: $("also-depth").value.trim() };
  return Object.keys(also).length ? also : null;
}
const shown = (v, unit) => (v === null ? "– (scale locked)" : lengthText(v, unit));

const CROSSES = "This shape crosses two scales. Measure each part on its own.";
function drawRegions() {
  const box = (r, attrs, text) => {
    const [a, b] = [toView([+r[0], +r[1]]), toView([+r[2], +r[3]])];
    const g = el("g", { class: "region" });
    el("rect", { x: Math.min(a[0], b[0]), y: Math.min(a[1], b[1]), width: Math.abs(b[0] - a[0]), height: Math.abs(b[1] - a[1]), fill: "none", stroke: "#0b7285", "stroke-width": 2, "stroke-dasharray": "10 4 2 4", ...attrs }, g);
    label(Math.min(a[0], b[0]) + 4, Math.min(a[1], b[1]) + 14, text, g);
  };
  if ($("show-regions")?.checked) cfg.views.filter((v) => v.region).forEach((v) => box(v.region, {}, `Detail ${v.name}: ${v.per_point ? v.scale : "scale check failed"}`));
  if (state.region) box([...state.region[0], ...state.region[1]], { "stroke-width": 3 }, "Detail's rectangle, not saved yet");
}

// 8.9.3 Spaces: named outlines on the sheet. The server decides which space a line lies in.
const SPACE = "#5c4d00";
const boxed = (pts) => (pts.length === 2 ? [pts[0], [pts[1][0], pts[0][1]], pts[1], [pts[0][0], pts[1][1]]] : pts);
function drawSpaces() {
  const outline = (pts, name, attrs, inside = 0) => {  // inside: how many spaces it is part of
    const at = pts.map(toView), g = el("g", { class: "space", "data-space": name });
    el("polygon", { points: at.map((p) => p.join(",")).join(" "), fill: "none", stroke: SPACE, "stroke-width": 1.5, "stroke-dasharray": "2 5", ...attrs }, g);
    const left = at.reduce((a, b) => (b[0] + b[1] < a[0] + a[1] ? b : a));
    label(left[0] + 4, left[1] + 13 + 15 * inside, name, g);  // a room's name goes under its floor's
  };
  if ($("show-spaces").checked) cfg.spaces.forEach((s) => outline(s.outline.map((p) => [Number(p[0]), Number(p[1])]), s.name, {}, s.full_name.split(" > ").length - 1));
  if (state.tool === "Space" && state.current.length > 1) outline(boxed(state.current), $("space-name").value.trim() || "New space", { "stroke-width": 3 });
}
function spacesChanged() {
  $("space-rows").replaceChildren(...cfg.spaces.map((s) => {
    const li = document.createElement("li"), b = document.createElement("button");
    b.type = "button"; b.className = "retire-space"; b.dataset.space = s.id; b.textContent = "Retire";
    b.title = "Stops using it for new lines; Locations already filled in stay";
    b.addEventListener("click", () => retireSpace(s));
    li.append(`${s.full_name} `, b);
    return li;
  }));
  const chosen = $("space-parent").value;
  $("space-parent").replaceChildren(new Option("Nothing larger", ""), ...cfg.spaces.map((s) => new Option(s.full_name, s.id)));
  if (cfg.spaces.some((s) => String(s.id) === chosen)) $("space-parent").value = chosen;
  $("no-spaces").hidden = cfg.spaces.length > 0;
  document.querySelectorAll(".split-spaces, #fill-locations").forEach((b) => { b.hidden = !cfg.spaces.length; });
}
async function saveSpace() {
  if (state.current.length < 2) { say(HINTS.Space); return; }
  const name = $("space-name").value.trim();
  if (!name) {
    if (document.body.classList.contains("details-hidden")) fullView(true, true);
    $("spaces").open = true; say("Enter the space's name."); $("space-name").focus(); return;
  }
  const outline = boxed(state.current).map((p) => [p[0].toFixed(3), p[1].toFixed(3)]);
  const [status, data] = await post(cfg.spaces_url, { name, outline, parent: $("space-parent").value });
  if (status !== 201) { say(`Not saved: ${data.error}`); return; }
  cfg.spaces = data.spaces; $("space-name").value = "";
  if (!$("show-spaces").checked) { $("show-spaces").checked = true; prefer({ spaces: true }); }
  spacesChanged(); clear();
  say(`${name} is saved. Draw the next space, or choose a measuring tool. Lines already saved keep their Location; Fill empty locations fills the blank ones.`);
}
async function retireSpace(s) {
  const [status, data] = await post(cfg.spaces_url, { retire: s.id });
  if (status !== 200) { say(`Not retired: ${data.error}`); return; }
  cfg.spaces = data.spaces; spacesChanged(); redraw();
  say(`${s.full_name} is retired. Lines that have it as their Location keep it.`);
}
async function fillLocations() {
  const [status, data] = await post(cfg.spaces_url, { fill: true });
  if (status !== 200) { say(`Not filled: ${data.error}`); return; }
  if (!data.filled.length) { say("No line was changed: none has both an empty Location and a space."); return; }
  say(`Location filled in for ${data.filled.join(", ")}. Reloading the sheet…`);
  window.location.reload();
}
async function splitBySpace(itemId) {
  const [status, data] = await post(cfg.measurements_url, { split_spaces: itemId });
  if (status !== 201) { say(`Not split: ${data.error}`); return; }
  say(`${itemId} split into ${data.split.map((m) => m.item_id).join(", ")}. Reloading the sheet…`);
  window.location.reload();
}

// 8.9.3 Quantity tables: worked out by the server each time; a frozen copy is a markup. The
// text is sized by the sheet, so that it prints at a size that can be read.
function wrap(text, most) {
  const out = [""];
  String(text).split(" ").forEach((w) => {
    if (out.at(-1) && out.at(-1).length + w.length + 1 > most) out.push("");
    out[out.length - 1] += (out.at(-1) ? " " : "") + w;
  });
  return out;
}
function drawTable(t, place, attrs) {
  const [x, y] = toView(place.map(Number)), g = el("g", { class: "quantity-table", ...attrs });
  const size = Math.max(8, state.viewport.width / state.zoom / 130) * state.zoom, pad = size * 0.5, row = size * 1.35;
  const head = ["", "Description", ...t.columns, "Quantity", "Unit"];
  const body = t.rows.map((r) => [[""], wrap(r.description, 44), ...r.extra.map((v) => wrap(v, 28)), [r.quantity], [r.unit]]);
  const wide = (s, bold) => s.length * size * (bold ? 0.62 : 0.56) + 2 * pad;
  const cols = head.map((h, i) => (i ? Math.max(wide(h, true), ...body.map((r) => Math.max(...r[i].map((s) => wide(s))))) : size * 2.6));
  const total = Math.max(cols.reduce((a, b) => a + b, 0), wide(t.title, true));
  cols[1] += total - cols.reduce((a, b) => a + b, 0);
  const lefts = cols.map((_, i) => cols.slice(0, i).reduce((a, b) => a + b, x));
  const back = el("rect", { x, y, width: total, fill: "#fff", stroke: "#222", "stroke-width": 1 }, g);
  const write = (s, i, at, bold) => { if (!s) return; const right = head[i] === "Quantity"; el("text", { x: right ? lefts[i] + cols[i] - pad : lefts[i] + pad, y: at, "font-size": size, fill: "#111", "font-weight": bold ? 700 : 400, "text-anchor": right ? "end" : "start" }, g).textContent = s; };
  const rule = (at) => el("line", { x1: x, y1: at, x2: x + total, y2: at, stroke: "#999", "stroke-width": 0.7 }, g);
  el("text", { x: x + pad, y: y + size * 1.15, "font-size": size, "font-weight": 700, fill: "#111" }, g).textContent = t.title;
  let at = y + row + pad / 2;
  rule(at); head.forEach((h, i) => write(h, i, at + size * 1.05, true)); at += row; rule(at);
  if (!body.length) { write("No takeoff lines here yet.", 1, at + size * 1.05); at += row; }
  body.forEach((cells, n) => {
    const tall = Math.max(...cells.map((c) => c.length)) * row, mid = at + row / 2;
    sample(t.rows[n].sample, lefts[0] + cols[0] / 2, mid, size, g);
    cells.forEach((c, i) => c.forEach((s, k) => write(s, i, at + k * row + size * 1.02)));
    at += tall; rule(at);
  });
  back.setAttribute("height", at - y);
}
function sample(s, x, y, size, parent) {
  if (!s) return;
  if (s.tool === "Count") { const g = el("g", { transform: `translate(${x} ${y}) scale(${size / 18})` }, parent); markShape(s.tag, s.mark, g); return; }
  const w = size * 1.7, h = size * 0.8;
  if (s.tool === "Length") el("line", { x1: x - w / 2, y1: y, x2: x + w / 2, y2: y, stroke: "#1a5fb4", "stroke-width": size / 6 }, parent);
  else if (s.tool === "Wall") el("line", { x1: x - w / 2, y1: y, x2: x + w / 2, y2: y, stroke: "#26a269", "stroke-opacity": 0.6, "stroke-width": size / 3 }, parent);
  else el("rect", { x: x - w / 2, y: y - h / 2, width: w, height: h, stroke: "#26a269", ...hatchFill(s.hatch) }, parent);
}
function tablesChanged() {
  $("table-rows").replaceChildren(...cfg.tables.map((t) => {
    const li = document.createElement("li");
    li.append(`${t.title} `);
    [["freeze-table", "Freeze a copy", freezeTable, "Keeps what it shows today as a markup that does not change"], ["remove-table", "Remove", removeTable, "Takes the table off the sheet; no takeoff line changes"]].forEach(([cls, text, act, why]) => {
      const b = document.createElement("button");
      b.type = "button"; b.className = cls; b.dataset.table = t.id; b.textContent = text; b.title = why;
      b.addEventListener("click", () => act(t));
      li.append(b, " ");
    });
    return li;
  }));
}
async function refreshTables() {  // after a line is saved, so that a table never lags behind
  if (!cfg.tables.length) return;
  const answer = await fetch(cfg.tables_url, { credentials: "same-origin" });
  if (!answer.ok) { say("The quantity tables could not be worked out again. Reload the sheet before you use them."); return; }
  cfg.tables = (await answer.json()).tables; tablesChanged(); redraw();
}
const chosenIn = (id) => [...$(id).selectedOptions].map((o) => o.value);
// 8.9.5 Symbol search: the worker finds places like the boxed symbol; they are shown as marks of
// a count that is not saved, for the person to check, change and save (8.9.0 rule 6).
const alikeNow = () => Number($("symbol-alike").value) / 100;
const alike = () => (state.symbols?.matches || []).filter((m) => Number(m.alike) >= alikeNow());
// T16g: matches are sorted by the tag printed beside them; the person ticks the ones to mark.
const LEGEND_GROUP = "\u0000legend";
const groupOf = (m) => (m.in_legend ? LEGEND_GROUP : m.tag || "");
const groupName = (g) => (g === LEGEND_GROUP ? "In the legend" : g || "No tag beside it");
const likely = () => alike().filter((m) => state.symbols.groups.has(groupOf(m)));
function symbolsOff() { state.symbols = null; $("symbol-alike-box").hidden = true; $("symbol-tags").hidden = true; }
async function askSymbols(corners) {
  choose("Move");
  const sheets = chosenIn("symbol-sheets");
  const [status, data] = await post(cfg.symbols_url, { box: corners.map((p) => p.map((v) => v.toFixed(3))), turned: $("symbol-turned").checked, sheets });
  if (status !== 201) { say(`Not searched: ${data.error}`); return; }
  const here = data.searches.find((s) => s.sheet === cfg.sheet_id);
  if (here) { cfg.symbol_searches.unshift(here); symbolRows(); }
  const others = data.searches.length - (here ? 1 : 0);
  if (!here) { say(`Looking on ${others} other ${others === 1 ? "sheet" : "sheets"}. Open a sheet to check what was found there.`); return; }
  say(`Looking for the symbol${others ? `, on ${others} other ${others === 1 ? "sheet" : "sheets"} too` : ""}…`);
  await waitFor(here, true);
}
async function waitFor(row, show) {
  for (let n = 0; ; n++) {
    await new Promise((done) => setTimeout(done, n < 10 ? 700 : 3000));
    let now;
    try { now = await (await fetch(`${cfg.symbols_url}?search=${row.id}`, { credentials: "same-origin" })).json(); } catch { continue; }
    if (now.status === "Waiting") { if (show && n === 25) say("Still looking. You can go on working; the matches will be listed under Find a symbol."); continue; }
    const i = cfg.symbol_searches.findIndex((s) => s.id === row.id);
    if (now.status === "Failed") { if (i >= 0) cfg.symbol_searches.splice(i, 1); symbolRows(); say(`Not searched: ${now.note}`); return; }
    if (i >= 0) cfg.symbol_searches[i] = now;
    symbolRows();
    if (show && !state.current.length && !state.outline) showSymbols(now);  // never over work in hand
    return;
  }
}
async function showSymbols(row) {
  if (!row.matches.length && row.found) row = await (await fetch(`${cfg.symbols_url}?search=${row.id}`, { credentials: "same-origin" })).json();
  if (!row.matches.length) { say("No place on this sheet is like that symbol."); return; }
  choose("Count");
  // At first: the boxed symbol's own tag; without one, all but the legend.
  const all = new Set(row.matches.map(groupOf)), own = row.tag && all.has(row.tag);
  state.symbols = { ...row, groups: new Set([...all].filter((g) => (own ? g === row.tag : g !== LEGEND_GROUP))) };
  if (!state.symbols.groups.size) state.symbols.groups = all;
  $("symbol-alike-box").hidden = false; $("symbol-search").open = true;
  if (own && !$("tag").value) $("tag").value = row.tag;
  markSymbols();
}
function tagBoxes() {
  const count = new Map(), box = $("symbol-tags"), rank = (g) => (g === state.symbols.tag ? 0 : g === LEGEND_GROUP ? 3 : g ? 1 : 2);
  state.symbols.matches.forEach((m) => count.set(groupOf(m), 0));
  alike().forEach((m) => count.set(groupOf(m), count.get(groupOf(m)) + 1));
  box.querySelectorAll("label").forEach((n) => n.remove());
  box.hidden = count.size < 2;
  [...count].filter(([g, n]) => n || state.symbols.groups.has(g)).sort((a, b) => rank(a[0]) - rank(b[0]) || a[0].localeCompare(b[0])).forEach(([g, n]) => {
    const label = document.createElement("label"), tick = document.createElement("input");
    tick.type = "checkbox"; tick.checked = state.symbols.groups.has(g); tick.dataset.group = groupName(g);
    tick.addEventListener("change", () => { if (tick.checked) state.symbols.groups.add(g); else state.symbols.groups.delete(g); markSymbols(groupName(g)); });
    label.append(tick, ` ${groupName(g)} (${n})`); box.append(label, " ");
  });
}
function markSymbols(from = "") {
  if (!state.symbols) return;
  const near = likely(), rest = alike().length - near.length, tag = state.symbols.tag;
  const only = tag && state.symbols.groups.size === 1 && state.symbols.groups.has(tag);
  tagBoxes();
  if (typeof from === "string" && from) [...document.querySelectorAll("#symbol-tags input")].find((n) => n.dataset.group === from)?.focus();
  state.current = near.map((m) => [Number(m.x), Number(m.y)]); state.steps = []; $("remove-mark").checked = false;
  $("symbol-alike-now").textContent = `${$("symbol-alike").value}%`;
  redraw();
  const others = rest ? ` ${rest} more ${rest === 1 ? "looks" : "look"} alike but ${rest === 1 ? "has" : "have"} another tag, no tag or a place in the legend: tick them under Find a symbol to add them.` : "";
  say(`${near.length} ${near.length === 1 ? "place" : "places"}${only ? ` with the tag ${tag}` : ""} ${near.length === 1 ? "is" : "are"} marked; nothing is saved yet.${others} Tick Remove a mark to take wrong ones off, click any that were missed, then press Save the measurement.${state.symbols.note ? ` ${state.symbols.note}` : ""}`);
}
function symbolRows() {
  $("symbol-rows").replaceChildren(...cfg.symbol_searches.map((s) => {
    const li = document.createElement("li"), b = document.createElement("button");
    li.textContent = s.status === "Waiting" ? `Symbol from ${s.source}: looking… ` : `Symbol from ${s.source}: ${s.found} found, not counted yet. `;
    if (s.status !== "Waiting" && s.found) { b.type = "button"; b.textContent = "Check them"; b.addEventListener("click", () => showSymbols(s)); li.append(b); }
    return li;
  }));
}
function drawSymbols() {
  if (!state.symbols) return;
  const ticked = new Set(likely());
  alike().forEach((m) => {
    const [x, y] = [Number(m.x), Number(m.y)], a = toView([x - m.width / 2, y - m.height / 2]), b = toView([x + m.width / 2, y + m.height / 2]);
    el("rect", { x: Math.min(a[0], b[0]) - 3, y: Math.min(a[1], b[1]) - 3, width: Math.abs(b[0] - a[0]) + 6, height: Math.abs(b[1] - a[1]) + 6, fill: "none", stroke: ticked.has(m) ? "#e66100" : "#77767b", "stroke-width": ticked.has(m) ? 1.5 : 1, "stroke-dasharray": ticked.has(m) ? "4 3" : "2 3", class: ticked.has(m) ? "symbol-match" : "symbol-other" });
  });
}

async function placeTable(p) {
  const body = {
    place: [p[0].toFixed(3), p[1].toFixed(3)], scope: $("table-scope").value, tool_set: $("table-tool-set").value,
    columns: [...document.querySelectorAll("#table-columns input:checked")].map((b) => b.value),
    sheets: chosenIn("table-sheets"), layers: chosenIn("table-layers"), packages: chosenIn("table-packages"),
  };
  const [status, data] = await post(cfg.tables_url, body);
  state.current = [];
  if (status !== 201) { say(`Not placed: ${data.error}`); redraw(); return; }
  cfg.tables = data.tables; tablesChanged(); choose("Move");
  say("Quantity table placed. It is worked out again each time it is shown, and it prints with the sheet.");
}
async function freezeTable(t) {
  const [status, data] = await post(cfg.tables_url, { freeze: t.id });
  if (status !== 201) { say(`Not frozen: ${data.error}`); return; }
  cfg.tables = data.tables; cfg.markups.push(data.markup); markupRow(data.markup); redraw();
  say("A dated copy is kept as a markup in the same place. Remove the live table to see the copy, or place a new table somewhere else.");
}
async function removeTable(t) {
  const [status, data] = await post(cfg.tables_url, { remove: t.id });
  if (status !== 200) { say(`Not removed: ${data.error}`); return; }
  cfg.tables = data.tables; tablesChanged(); redraw(); say("Quantity table removed. No takeoff line changed.");
}

function readout() {
  const pts = state.current, unit = scaleNow().unit, k = slopeFactor();
  let last = "–", total = "–";
  if (state.tool === "Count") total = `${pts.length} EA`;
  else if (pts.length > 1 && state.tool !== "Space") last = shown(real(dist(pts.at(-2), pts.at(-1))), unit);
  if (state.tool === "Length" && pts.length > 1) {
    const flat = real(pathLen(pts)), plan = flat === null ? null : flat * k, extra = vertical();
    total = shown(plan === null || !extra ? plan : plan + Number(extra.count) * Number(extra.each), unit);
    if (k !== 1) total += " (on the slope)";
    if (extra) total += ` (with ${extra.count} × ${extra.each} drops and risers)`;
  }
  if (state.tool === "Wall" && pts.length > 1) {
    const run = real(pathLen(pts)), h = num("wall-height");
    total = run === null ? shown(null, unit) : h ? `${(run * h).toFixed(2)} ${unit === "M" ? "M2" : "SF"} (run ${lengthText(run, unit)} × height ${h})` : `run ${lengthText(run, unit)}; enter the Height`;
  }
  if (state.tool === "Ruler") total = pts.length > 1 ? `${last} (not saved)` : "–";
  if (CHECKS[state.tool]) {
    const found = checkValue(CHECKS[state.tool][0], pts, scaleNow().per, unit);
    last = "–"; total = found ? `${found} (not saved)` : `– (click ${CHECKS[state.tool][1]} points)`;
    $("keep-check").disabled = !found || !/\d/.test(found);
  }
  if (state.tool === "Area" || state.tool === "Volume") {
    const outline = state.outline || pts;
    if (outline.length > 2) {
      let net = areaOf(outline);
      state.deductions.forEach((d) => { net -= openingArea(d); });
      if (state.outline && pts.length > 2) net -= areaOf(pts);
      const flat = real(net, 2);
      total = `${shown(flat === null || state.tool !== "Area" ? flat : flat * k, unit === "M" ? "M2" : "SF")} net${k !== 1 && state.tool === "Area" ? " (on the slope)" : ""}`;
    }
  }
  const inside = state.tool && state.tool !== "Count" && cfg.views.some((v) => v.region) ? regionNow() : null;
  let note = inside ? ` · Scale: detail ${inside.name} (${inside.per_point ? inside.scale : "its check failed"})` : "";
  if (["Ruler", "Dimension", "Diameter", "Radius", "Radius3", ...SCALED].includes(state.tool) && crossesScales()) { total = "–"; note = ` · ${CROSSES}`; }
  $("readout").textContent = `Last segment: ${last} · Running total: ${total}${note}`;
}

function redraw() {
  if (!state.viewport) return;  // the sheet is not shown yet
  svg.replaceChildren();
  svg.classList.toggle("taken-hidden", !$("show-taken").checked);
  const defs = el("defs", {});
  el("path", { d: "M 0 0 L 10 5 L 0 10 z", fill: INK }, el("marker", { id: "arrow-head", viewBox: "0 0 10 10", refX: 9, refY: 5, markerWidth: 7, markerHeight: 7, orient: "auto-start-reverse" }, defs));
  hatchDefs(defs);
  drawRegions();
  drawSpaces();
  cfg.measurements.filter((m) => m.item_id !== lit).forEach(drawMeasurement);
  cfg.measurements.filter((m) => m.item_id === lit).forEach(drawMeasurement);  // on top (BS-114)
  if ($("show-markups").checked) cfg.markups.forEach((m) => drawMarkup(m));
  drawChanges();
  cfg.tables.forEach((t) => drawTable(t, t.place, { "data-table": t.id }));
  svg.classList.toggle("moving", state.tool === "Move");
  const tag = $("tag").value.trim();
  if (state.tool === "Count") { state.current.forEach((p) => mark(p, tag, "drawing", svg, markEntered())); drawSymbols(); }
  else if (CHECKS[state.tool]) drawCheck(CHECKS[state.tool][0], state.current, checkValue(CHECKS[state.tool][0], state.current, scaleNow().per, scaleNow().unit) || "", svg);
  else if (state.tool === "Ruler" || state.tool === "LineUp" || MARKUPS.includes(state.tool)) {
    if (state.tool === "Ruler" && state.current.length === 2) drawMarkup({ kind: "Dimension", text: "not saved", geometry: { points: state.current } });
    else state.current.forEach((p) => { const [x, y] = toView(p); el("circle", { cx: x, cy: y, r: 4, fill: INK }); });
  } else {
    if (filling()) {  // boundary lines, never saved
      [...state.edges, ...(state.edge ? [[state.edge, state.edge]] : [])].forEach(([a, b]) => {
        const [p, q] = [toView(a), toView(b)];
        el("line", { x1: p[0], y1: p[1], x2: q[0], y2: q[1], stroke: "#e66100", "stroke-width": 2, "stroke-dasharray": "6 4", class: "fill-edge" });
        [p, q].forEach(([cx, cy]) => el("circle", { cx, cy, r: 3, fill: "#e66100" }));
      });
    }
    if (state.current.length && filling()) shape(state.current, true, { stroke: "#26a269" });
    if (state.outline) shape(state.outline, true, { stroke: "#26a269" });
    state.deductions.forEach((d) => drawOpening(d, { stroke: "#c01c28" }));
    const twoCorners = state.tool === "Space" && state.current.length === 2;  // drawn as its box
    if (state.current.length && !twoCorners && !filling()) shape(state.current, false, { stroke: state.outline ? "#c01c28" : "#e66100" });
    if (state.tool !== "Space" && !filling()) segmentLabels(state.current);
    state.current.filter((p) => !p.soft).forEach((p) => { const [x, y] = toView(p); el("circle", { cx: x, cy: y, r: 3.5, fill: "#fff", stroke: "#e66100", "stroke-width": 1.5, class: "handle" }); });
  }
  if (state.arc) { const [x, y] = toView(state.arc); el("circle", { cx: x, cy: y, r: 4, fill: "#e66100" }); }
  $("deduct").disabled = !isArea() || state.current.length < 3;
  $("close-loop").disabled = !isLine() || state.current.length < 3;
  readout();
}

const turned = (pg) => (pg.rotate + state.turn) % 360;

function fitWidth() {
  // The largest zoom that shows the whole width; in Full view, the whole sheet (B168).
  const whole = page.getViewport({ scale: 1, rotation: turned(page) });
  let fit = (stage.clientWidth - 4) / whole.width;
  if (document.body.classList.contains("takeoff-full")) fit = Math.min(fit, (stage.clientHeight - 4) / whole.height);
  return Math.min(8, Math.max(0.25, fit));
}

const FULL = "bidsuite-takeoff-full", DETAILS = "bidsuite-takeoff-details";
// 8.9.3: Full view and Details are kept with the account; this browser's memory is the
// starting point for a person who has not chosen since.
const kept = (key) => {
  const mine = { [FULL]: cfg.choices.full_view, [DETAILS]: cfg.choices.details }[key];
  if (mine !== undefined) return key === FULL ? (mine ? "on" : "off") : mine ? "shown" : "hidden";
  return stored(key);
};
const stored = (key) => { try { return localStorage.getItem(key); } catch { return null; } };
const keep = (key, value) => { try { localStorage.setItem(key, value); } catch { /* storage off */ } };

function fullView(on, details = kept(DETAILS) !== "hidden") {
  // B168: the drawing and its tools fill the window; the lists stay on the page underneath.
  document.body.classList.toggle("takeoff-full", on);
  document.body.classList.toggle("details-hidden", on && !details);
  $("full-view").textContent = on ? "Exit full view" : "Full view";
  $("details-toggle").textContent = details ? "Hide details" : "Show details";
  svg.dataset.full = on ? "on" : "off";
}

async function zoomTo(value) {
  // Keeps the middle of what is shown in the middle.
  const old = state.viewport, cx = old ? (stage.scrollLeft + stage.clientWidth / 2) / old.width : 0.5;
  const cy = old ? (stage.scrollTop + stage.clientHeight / 2) / old.height : 0;
  state.zoom = Math.min(8, Math.max(0.25, value));
  size();
  stage.scrollLeft = cx * state.viewport.width - stage.clientWidth / 2;
  stage.scrollTop = cy * state.viewport.height - stage.clientHeight / 2;
  await paint();  // the place is set before the slow part, so moving meanwhile is kept
}

async function render() { size(); await paint(); }

function size() {
  task?.cancel();  // a zoom can ask again before the last render finished
  if ($("earlier")) { $("earlier").hidden = true; svg.dataset.earlier = ""; }  // redrawn at the new size
  state.viewport = page.getViewport({ scale: state.zoom, rotation: turned(page) });
  svg.dataset.zoom = String(state.zoom); svg.dataset.turn = String(state.turn);
  canvas.width = state.viewport.width; canvas.height = state.viewport.height;
  svg.setAttribute("width", state.viewport.width); svg.setAttribute("height", state.viewport.height);
  stage.style.height = `${state.viewport.height}px`;
  $("zoom-level").textContent = `${Math.round(state.zoom * 100)}%`;
  redraw();
}

async function paint() {
  const mine = task = page.render({ canvas, canvasContext: canvas.getContext("2d", { willReadFrequently: true }), viewport: state.viewport });
  try { await mine.promise; } catch (err) { if (err.name !== "RenderingCancelledException") throw err; return; }
  svg.dataset.drawn = String(state.zoom);
  await drawEarlier(mine);
}

function tint(c, ink) {
  // Every dark line takes the ink's colour; white stays white.
  const x = c.getContext("2d");
  x.save(); x.globalCompositeOperation = "lighten"; x.fillStyle = ink; x.fillRect(0, 0, c.width, c.height); x.restore();
}

const turnedBack = ([a, b, c, d, e, f]) => { const k = a * d - b * c; return [d / k, -b / k, -c / k, a / k, (c * f - d * e) / k, (b * e - a * f) / k]; };
const through = ([a, b, c, d, e, f], [x, y]) => [a * x + c * y + e, b * x + d * y + f];

// 8.9.5 (T16d): places drawn differently, as clouds over the two colours. Proposals only.
const CHANGE_INK = { Added: "#1c71d8", Removed: "#c01c28", Changed: "#813d9c" };
function drawChanges() {
  if (!cfg.earlier || !$("overlay-earlier")?.checked || !$("show-changes").checked) return;
  cfg.earlier.compared.changes.forEach((r) => {
    const [x0, y0, x1, y1] = r.box, a = toView([x0 - 4, y0 - 4]), b = toView([x1 + 4, y1 + 4]);
    const g = el("g", { class: "sheet-change", "data-change": r.id });
    el("path", { d: cloudPath(a, b), fill: r.id === shownChange ? CHANGE_INK[r.kind] : "none", "fill-opacity": 0.15, stroke: CHANGE_INK[r.kind], "stroke-width": r.id === shownChange ? 3.5 : 2 }, g);
    label(Math.min(a[0], b[0]), Math.min(a[1], b[1]) - 12, `${r.row} ${r.kind}`, g);
  });
}
let shownChange = 0;
async function comparisonNow(started) {
  // Waits for the worker, then shows the sheets lined up with their changes.
  for (let n = 0; n < 200; n++) {
    let now;
    try { now = await (await fetch(cfg.earlier.compare_url, { credentials: "same-origin" })).json(); } catch { now = null; }
    if (now && now.status !== "Waiting") {
      cfg.earlier.compared = now;
      const open = now.changes.filter((r) => r.status === "Proposed").length;
      if (now.status === "Failed") say(`Not compared: ${now.note}.`);
      else if (now.status) say(`${open} ${open === 1 ? "change" : "changes"} to decide, on List of changes. No takeoff line has changed.${now.note ? ` ${now.note}` : ""}`);
      await zoomTo(state.zoom);
      return;
    }
    if (started && n === 0) say("Comparing the two sheets…");
    await new Promise((done) => setTimeout(done, n < 10 ? 700 : 3000));
  }
}
const LINE_UP = [
  "Line up: click a corner on the earlier sheet (red).",
  "Now click the same corner on this sheet (blue).",
  "Click a second corner on the earlier sheet (red), far from the first.",
  "Now click the same second corner on this sheet (blue).",
];
async function lineUp(p) {
  // The red sheet may already be moved: its points go back to its own page first.
  const m = cfg.earlier.compared.matrix, back = m ? turnedBack(m) : [1, 0, 0, 1, 0, 0];
  const pairs = [[through(back, p[0]), p[1]], [through(back, p[2]), p[3]]];
  choose("Move");
  const [status, data] = await post(cfg.earlier.compare_url, { pairs });
  if (status !== 201) { say(`Not lined up: ${data.error}`); return; }
  await comparisonNow(true);
}

async function drawEarlier(mine) {
  // B167: the sheet this one replaced, in red under this one in blue; what is on both goes dark.
  const c = $("earlier");
  if (!c) return;
  const on = $("overlay-earlier").checked;
  c.hidden = !on;
  svg.dataset.earlier = "";
  if (!on) return;
  if (!oldPage) oldPage = await (await pdfjs.getDocument({ url: cfg.earlier.pdf, withCredentials: true }).promise).getPage(cfg.earlier.page);
  if (mine !== task) return;  // a newer render started
  const vp = oldPage.getViewport({ scale: state.zoom, rotation: turned(oldPage) }), m = cfg.earlier.compared.matrix;
  c.width = m ? canvas.width : vp.width; c.height = m ? canvas.height : vp.height;
  // Lined up (T16d): from the old sheet's PDF points to the new one's, then to this view.
  const transform = m ? pdfjs.Util.transform(state.viewport.transform, pdfjs.Util.transform(m, turnedBack(vp.transform))) : null;
  await oldPage.render({ canvas: c, canvasContext: c.getContext("2d"), viewport: vp, transform }).promise;
  if (mine !== task) return;
  tint(c, "#e01b24"); tint(canvas, "#1c71d8");
  svg.dataset.earlier = "shown";
}

function clear() {
  if (state.replaces && !cfg.measurements.some((m) => m.item_id === state.replaces)) { dropAgain(); $("live-note").hidden = true; }  // T16f: someone else replaced it
  if (!state.current.length && !state.outline) { state.edges = []; state.edge = null; } state.current = []; state.outline = null; state.deductions = []; state.steps = []; state.arc = null; state.typed = null; symbolsOff(); $("deduction-shape").value = ""; typedList(); redraw();
}  // a Fill's boundary lines go at the second Clear, or at Save

function undo() {
  if (filling()) { if (state.edge) state.edge = null; else if (state.outline || state.current.length) { clear(); return; } else state.edges.pop(); redraw(); return; }
  if (state.arc) { state.arc = null; redraw(); return; }
  if (state.typed && !state.outline) { undoTyped(); return; }
  state.current.splice(Math.max(0, state.current.length - (state.steps.pop() || 1)));
  redraw();
}

function arc(a, b, c) {
  // The points of the circle arc from a through b to c (a left out), as short straight pieces.
  const d = 2 * (a[0] * (b[1] - c[1]) + b[0] * (c[1] - a[1]) + c[0] * (a[1] - b[1]));
  if (Math.abs(d) < 1e-6) return [c];  // in a straight line
  const sq = (p) => p[0] * p[0] + p[1] * p[1];
  const ux = (sq(a) * (b[1] - c[1]) + sq(b) * (c[1] - a[1]) + sq(c) * (a[1] - b[1])) / d;
  const uy = (sq(a) * (c[0] - b[0]) + sq(b) * (a[0] - c[0]) + sq(c) * (b[0] - a[0])) / d;
  const r = Math.hypot(a[0] - ux, a[1] - uy), ang = (p) => Math.atan2(p[1] - uy, p[0] - ux), full = 2 * Math.PI;
  const from = ang(a), turn = (p) => (((ang(p) - from) % full) + full) % full;
  let sweep = turn(c);
  if (turn(b) > sweep) sweep -= full;  // the way round that passes b
  const n = Math.max(8, Math.ceil(Math.abs(sweep) / (Math.PI / 36)));
  const out = [];
  for (let i = 1; i < n; i++) { const p = [ux + r * Math.cos(from + (sweep * i) / n), uy + r * Math.sin(from + (sweep * i) / n)]; p.soft = true; out.push(p); }
  out.push(c);
  return out;
}

// 8.9.5 Snap to the drawing's own lines, and the 45° lock. `drawn` holds the lines once read.
const SNAP = 10;
let vectors = null, drawn = null;
const perPixel = () => dist(toPdf(0, 0), toPdf(100, 0)) / 100;
async function readLines(tell) {
  if (drawn || !page) return;
  try {
    const found = vectors.lines(await page.getOperatorList(), pdfjs.OPS);
    drawn = { ...vectors.index(found.pieces), picture: found.picture };
    if (!tell) return;
    if (!found.pieces.length) say("Snap is on. This sheet has no drawn lines (it may be a scan), so a click goes to the nearest dark spot.");
    else say(`Snap is on: a click goes to the nearest corner, crossing or line of the drawing.${found.full ? " This sheet has more lines than BidSuite reads; the rest are left out." : ""}`);
  } catch (err) { say(`Snap could not read the drawing's lines (${err.message}); a click goes to the nearest dark spot.`); }
}
// 8.9.5 Fill: one click outlines the closed-in area around it, as a proposal to look over.
let filler = null, dark = null, busy = false;
const filling = () => isArea() && $("fill").checked;
const edging = () => $("fill-edge").getAttribute("aria-pressed") === "true";
function fillOff() { $("fill").checked = false; $("fill-options").hidden = true; state.edges = []; state.edge = null; $("fill-edge").setAttribute("aria-pressed", "false"); }
const FILL_HINT = "Fill: click inside a closed-in area. If it runs out through a door, enter Close gaps up to, or press Boundary line and draw across the opening.";
const WHY = {
  outside: "Click on the sheet itself.",
  line: "That click is on a line. Click in the open part of the area.",
  open: "This area is not closed: the fill ran to the edge of the sheet. Enter Close gaps up to, or press Boundary line and draw across the opening.",
  narrow: "There is no room there as wide as the gaps to close. Click nearer the middle, or enter a smaller gap.",
  small: "That space is too small to fill. Zoom in and click again, or trace it.",
};
async function scanned(box) {
  // A scanned sheet has no lines to read, so its dark spots are the walls. Drawn apart from the
  // sheet on the screen, which may be turned or tinted.
  if (dark) return dark;
  const g = filler.grid(box), c = document.createElement("canvas"), one = page.getViewport({ scale: 1, rotation: 0 });
  const vp = page.getViewport({ scale: (box[2] - box[0]) / g.cell / one.width, rotation: 0 });
  c.width = Math.ceil(vp.width); c.height = Math.ceil(vp.height);
  await page.render({ canvas: c, canvasContext: c.getContext("2d", { willReadFrequently: true }), viewport: vp }).promise;
  const d = c.getContext("2d").getImageData(0, 0, c.width, c.height).data, out = new Uint8Array(g.nx * g.ny);
  for (let y = 0; y < c.height; y++) {
    const j = c.height - 1 - y + 2;
    if (j >= g.ny) continue;
    for (let x = 0; x < c.width && x + 2 < g.nx; x++) { const o = 4 * (y * c.width + x); if ((d[o] + d[o + 1] + d[o + 2]) / 3 < 150) out[j * g.nx + x + 2] = 1; }
  }
  dark = out;
  return dark;
}
const within = (p, ring) => ring.reduce((odd, a, i) => { const b = ring[(i + 1) % ring.length]; return (a[1] > p[1]) !== (b[1] > p[1]) && p[0] < ((b[0] - a[0]) * (p[1] - a[1])) / (b[1] - a[1]) + a[0] ? !odd : odd; }, false);
async function fillAt(p) {
  if (busy) return;
  if (state.outline && within(p, state.outline)) {  // keep one island in
    const i = state.deductions.findIndex((d) => Array.isArray(d) && within(p, d));
    if (i >= 0) { state.deductions.splice(i, 1); say(`That part is kept in the area. ${state.deductions.length} still taken out.`); redraw(); return; }
  }
  const typed = $("fill-gap").value.trim(), feet = typed ? Number(typed) : 0;
  if (!Number.isFinite(feet) || feet < 0) { say("Close gaps up to is a number of feet, or metres on a metric sheet. Leave it empty to close none."); $("fill-gap").focus(); return; }
  const per = scaleNow(regionAt(p)?.name ?? ($("scale-used")?.value || "")).per;
  if (feet && !per) { say("The scale is not checked here, so a gap's size is not known."); return; }
  busy = true; state.current = []; state.outline = null; state.deductions = []; state.steps = []; state.typed = null; typedList();
  say("Filling…");
  await new Promise((done) => setTimeout(done, 30));  // the message shows first
  try {
    await readLines(false);
    filler ??= await import(cfg.fill);
    const box = page.view, all = (box[2] - box[0]) * (box[3] - box[1]);
    const scan = !drawn?.pieces.length || drawn.picture > all / 4;
    const got = filler.fill({
      box, seed: p, gap: per ? feet / per : 0, dark: scan ? await scanned(box) : null,
      pieces: [...(drawn?.pieces || []), ...state.edges.map(([a, b]) => [...a, ...b, true, true])],
    });
    if (got.why) { say(WHY[got.why]); return; }
    const out = $("fill-islands").checked ? got.islands : [];
    if (out.length) { state.outline = got.outline; state.deductions = out; } else state.current = got.outline;
    redraw();
    const took = out.length ? ` ${out.length} ${out.length === 1 ? "part" : "parts"} standing inside ${out.length === 1 ? "is" : "are"} taken out (red): click one to keep it in.` : "";
    say(`Filled. Check the outline before you save.${took}${out.length ? "" : " Drag a corner to adjust it."} Click somewhere else to fill there instead.`);
  } catch (err) { say(`Not filled (${err.message}). Trace the outline instead.`); } finally { busy = false; redraw(); }
}
function fillClick(p) {
  if (!edging()) { fillAt(p); return; }
  if (!state.edge) { state.edge = p; say("Now click the other end of the boundary line."); redraw(); return; }
  state.edges.push([state.edge, p]); state.edge = null;
  $("fill-edge").setAttribute("aria-pressed", "false");
  say("Boundary line drawn; it is only for filling and is never saved. Now click inside the area, or press Boundary line for another.");
  redraw();
}

const locks = () => $("lock-45").checked && state.current.length > 0 && !filling() && !state.curve
  && ((isLine() || ["Space", "Ruler", "Arrow", "Dimension"].includes(state.tool))
    || (isArea() && !$("rect").checked && !(state.outline && ROUND_HINT[$("deduction-shape").value])));

function target(vx, vy, straight) {
  // Where a click lands: locked or straight first, then snapped along that direction.
  const raw = toPdf(vx, vy), prev = state.current.at(-1), snap = $("snap").checked;
  if (locks() && !straight) {
    const from = prev.map(Number), held = vectors.lock(from, ...raw);
    const on = snap && drawn?.pieces.length ? vectors.along(drawn, from, held, SNAP * perPixel()) : null;
    return on || { p: held.p, kind: "lock" };
  }
  const hit = snap ? snapped(vx, vy) : { p: raw, kind: "" };
  if (straight && prev) {  // Shift draws straight lines
    const [x, y] = hit.p;
    return { p: Math.abs(x - prev[0]) >= Math.abs(y - prev[1]) ? [x, prev[1]] : [prev[0], y], kind: "" };
  }
  return hit;
}

const TARGETS = { point: "circle", end: "square", crossing: "cross", line: "diamond", level: "diamond", ink: "circle", lock: "circle" };
let aim = null, pending = null;
function showTarget(e) {
  // A small mark shows where the click would land, before it is made.
  pending = e && !drag && !grip && state.viewport && state.tool && state.tool !== "Move" && ($("snap").checked || locks()) && (!filling() || edging()) ? [...at(e), e.shiftKey] : null;
  if (aim) return;
  aim = requestAnimationFrame(() => {
    aim = null;
    svg.querySelector("#snap-mark")?.remove();
    if (!pending) return;
    const { p, kind } = target(...pending);
    if (!kind) return;
    const [x, y] = toView(p), g = el("g", { id: "snap-mark", "data-kind": kind, fill: "none", stroke: "#e66100", "stroke-width": 2, "pointer-events": "none" });
    if (TARGETS[kind] === "square") el("rect", { x: x - 6, y: y - 6, width: 12, height: 12 }, g);
    else if (TARGETS[kind] === "cross") el("path", { d: `M${x - 6},${y - 6} L${x + 6},${y + 6} M${x - 6},${y + 6} L${x + 6},${y - 6}` }, g);
    else if (TARGETS[kind] === "diamond") el("path", { d: `M${x},${y - 7} L${x + 7},${y} L${x},${y + 7} L${x - 7},${y} Z` }, g);
    else el("circle", { cx: x, cy: y, r: 6 }, g);
  });
}

function snapped(vx, vy) {
  // Snap: the nearest point already drawn, else the drawing's own lines (8.9.5), else its
  // nearest dark pixel (a scan or lettering; B167), within 10 pixels. Returns the PDF point and its kind.
  const R = SNAP;
  let best = null, gap = R + 1;
  const try_ = (p) => { const [x, y] = toView(p), d = Math.hypot(x - vx, y - vy); if (d < gap) { gap = d; best = [Number(p[0]), Number(p[1])]; } };
  state.current.forEach(try_); (state.outline || []).forEach(try_);
  if ($("show-taken").checked) cfg.measurements.filter((m) => !hidden.has(m.layer)).forEach((m) => [...(m.geometry.points || []), ...(m.geometry.outline || []), ...(m.geometry.marks || [])].forEach(try_));
  if (best) return { p: best, kind: "point" };
  if (drawn?.pieces.length) {
    const found = vectors.nearest(drawn, ...toPdf(vx, vy), R * perPixel());
    if (found) return found;  // else a dark spot: a scan may still carry a drawn border or stamp
  }
  const x0 = Math.max(0, Math.round(vx) - R), y0 = Math.max(0, Math.round(vy) - R);
  const w = Math.min(canvas.width - x0, 2 * R + 1), h = Math.min(canvas.height - y0, 2 * R + 1);
  if (w <= 0 || h <= 0) return { p: toPdf(vx, vy), kind: "" };
  const px = canvas.getContext("2d", { willReadFrequently: true }).getImageData(x0, y0, w, h).data;
  for (let j = 0; j < h; j++) for (let i = 0; i < w; i++) {
    const o = 4 * (j * w + i);
    if (px[o + 3] > 0 && (px[o] + px[o + 1] + px[o + 2]) / 3 < 150) {
      const d = Math.hypot(x0 + i + 0.5 - vx, y0 + j + 0.5 - vy);
      if (d < gap) { gap = d; best = [x0 + i + 0.5, y0 + j + 0.5]; }
    }
  }
  return best ? { p: toPdf(best[0], best[1]), kind: "ink" } : { p: toPdf(vx, vy), kind: "" };
}

function choose(tool) {
  if (cfg.locked_because && SCALED.includes(tool)) { say(`Locked: ${cfg.locked_because}`); return; }
  dropAgain();
  state.tool = tool; $("saved-tool").value = "";
  steady(() => document.querySelectorAll("[data-for]").forEach((n) => { n.hidden = !n.dataset.for.split(" ").includes(tool); }));
  document.querySelectorAll("[data-tool]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.tool === tool)));
  $("scale-pick")?.setAttribute("aria-pressed", String(tool === "Scale"));
  if (tool === "Scale") say("Click the two ends of a written dimension, then enter the stated scale and the written value.");
  else if (tool === "LineUp") say(LINE_UP[0]);
  else if (tool === "Symbol") say("Click two opposite corners around one symbol, close to its edges.");
  else if (tool === "Region") say("Click two opposite corners around the detail.");
  else if (HINTS[tool]) say(HINTS[tool]);
  $("region-pick")?.setAttribute("aria-pressed", String(tool === "Region"));
  $("space-pick").setAttribute("aria-pressed", String(tool === "Space"));
  $("table-pick").setAttribute("aria-pressed", String(tool === "Table"));
  $("symbol-pick").setAttribute("aria-pressed", String(tool === "Symbol"));
  $("line-up")?.setAttribute("aria-pressed", String(tool === "LineUp"));
  clear();
  if (filling()) say(FILL_HINT);
}

const ROUND_HINT = {
  ellipse: "Ellipse deduction: click two opposite corners of the box around it.",
  circle: "Circle deduction: click its centre, then a point on its edge.",
};
function roundClick(x, y) {
  // An ellipse or circle deduction is two clicks; it joins the deductions at the second.
  const kind = $("deduction-shape").value;
  state.current.push([x, y]); state.steps.push(1);
  if (state.current.length === 2) {
    state.deductions.push({ [kind]: state.current });
    state.current = []; state.steps = [];
    say(`${kind === "circle" ? "Circle" : "Ellipse"} deduction added. Click two more points for another, or press Save the measurement.`);
  }
  redraw();
}

function addDeduction() {
  // 8.3a "Draw an area, choose Add deduction and trace each opening".
  if (state.current.length < 3) return;
  if (filling()) fillOff();  // the opening is traced by hand
  if (state.outline) state.deductions.push(state.current); else state.outline = state.current;
  state.current = []; state.steps = [];
  say(ROUND_HINT[$("deduction-shape").value] || "Trace the opening, then press Enter to save or Add deduction for another.");
  redraw();
}

// 8.9.2 Type the size. The server works the points out from the typed values, here and again
// when the measurement is saved; the browser only draws them.
const TYPED_HELP = {
  rectangle: "Click the lower left corner on the drawing, then type the width and height.",
  circle: "Click the centre on the drawing, then type the radius.",
  sides: "Click the start on the drawing, then add each side in turn. An area is closed for you.",
};
function typedForm() {
  const kind = $("typed-shape").value;
  document.querySelectorAll(".typed-rectangle, .typed-circle, .typed-sides").forEach((n) => { n.hidden = !n.classList.contains(`typed-${kind}`); });
  $("typed-help").textContent = `${TYPED_HELP[kind]} Sizes are in feet, or metres on a metric sheet.`;
  $("typed-draw").textContent = kind === "sides" ? "Add this side" : "Draw it";
}
function typedList() {
  $("typed-list").textContent = (state.typed?.sides || []).map((s, i) => `${i + 1}: ${s.length} at ${s.angle}°`).join("; ");
}
function drawnTyped(points, shape) {  // a circle is grabbed at four of its many points
  return points.map((p, i) => { const q = [Number(p[0]), Number(p[1])]; if (shape === "circle" && i % 18) q.soft = true; return q; });
}
async function drawTyped(typed) {
  const geo = { typed: { ...typed, start: typed.start.map((v) => Number(v).toFixed(3)) } };
  if (viewUsed()) geo.scale_view = viewUsed();
  const [status, data] = await post(cfg.measurements_url, { draw_typed: true, tool: state.tool, geometry: geo });
  if (status !== 200) { say(`Not drawn: ${data.error}`); return false; }
  state.typed = typed; state.current = drawnTyped(data.points, typed.shape); state.steps = [];
  typedList(); redraw();
  return true;
}
async function typeSize() {
  const kind = $("typed-shape").value, v = (id) => $(id).value.trim(), start = state.typed?.start || state.current[0];
  if (state.outline) { say("The outline is finished. Press Clear to type another size."); return; }
  if (!start) { say(TYPED_HELP[kind]); return; }
  const typed = { shape: kind, start: [start[0], start[1]], turn: state.typed?.turn ?? state.viewport.rotation };
  if (kind === "rectangle") Object.assign(typed, { width: v("typed-width"), height: v("typed-height") });
  else if (kind === "circle") typed.radius = v("typed-radius");
  else typed.sides = [...(state.typed?.sides || []), { length: v("typed-length"), angle: v("typed-angle") || "0" }];
  if (!(await drawTyped(typed))) return;
  if (kind === "sides") { $("typed-length").value = ""; $("typed-angle").value = ""; $("typed-length").focus(); }
  say(kind === "sides" ? "Side added. Add the next one, or press Save the measurement." : "Drawn at the typed size. Drag a point to move it, then press Save the measurement.");
}
function undoTyped() {
  const { typed } = state, sides = typed.sides?.slice(0, -1) || [];
  if (sides.length) { drawTyped({ ...typed, sides }); return; }
  state.current = [typed.start]; state.typed = null; typedList(); redraw();
}

function vertical() {
  // B166: drops and risers; the server checks them and adds count × height to the length.
  const count = $("vertical-count").value.trim(), each = $("vertical-each").value.trim();
  return count || each ? { count, each } : null;
}

// 8.9.5 (T16f): what other people save on this sheet appears here within seconds. The page
// asks while it is in sight; asking is not use of BidSuite, so the idle time runs on (11.1).
const LIVE_EVERY = 4000, LIVE_SLOW = 30000;
let posts = 0, saving = 0, liveNext = 0, liveHide = 0;  // saves of this page begun; still under way
const scaleState = (s) => JSON.stringify([s.locked_because, s.scale, s.views]);
const liveScale = scaleState(cfg);
function liveNote(text, { stay = false, link = null } = {}) {
  const box = $("live-note");
  box.textContent = text;
  if (link) { const a = document.createElement("a"); a.href = link.url; a.textContent = link.text; box.append(" ", a); }
  box.hidden = false;
  clearTimeout(liveHide);
  if (!stay) liveHide = setTimeout(() => { box.hidden = true; }, 15000);
}
const few = (ids) => (ids.length > 4 ? `${ids.slice(0, 3).join(", ")} and ${ids.length - 3} more` : ids.join(", "));
function news(now) {
  // Who else did what since the last answer: {person: [what, ...]}.
  const people = {}, had = new Set(cfg.measurements.map((m) => m.item_id)), has = new Set(now.measurements.map((m) => m.item_id));
  const add = (who, what, id) => { ((people[who] ??= {})[what] ??= []).push(id); };
  now.measurements.forEach((m) => { if (!had.has(m.item_id) && now.others.made[m.item_id]) add(now.others.made[m.item_id], "saved", m.item_id); });
  had.forEach((id) => { if (!has.has(id) && now.others.gone[id]) add(now.others.gone[id], "replaced", id); });
  const marks = new Set(cfg.markups.map((m) => String(m.id)));
  now.markups.forEach((m) => { if (!marks.has(String(m.id)) && now.others.markups[m.id]) add(now.others.markups[m.id], "added a", m.kind.toLowerCase()); });
  return Object.entries(people).map(([who, did]) => `${who} ${Object.entries(did).map(([what, ids]) => `${what} ${few(ids)}`).join("; ")}.`).join(" ");
}
function showLive(now) {
  const said = news(now);
  cfg.version = now.version;
  ["measurements", "markups", "spaces", "tables", "lines"].forEach((k) => { cfg[k] = now[k]; });
  const splits = Object.fromEntries([...document.querySelectorAll(".split-at")].map((n) => [n.dataset.item, n.value]));
  [["line", "no-lines"], ["taken", "empty"], ["markup", "no-markups"]].forEach(([name, none]) => {
    const rows = $(`${name}-rows`);
    rows.innerHTML = now.rows[name];  // made by the server's own template, escaped there
    rowButtons(rows);
    $(`${name}-count`).textContent = String(rows.rows.length);
    if (rows.rows.length) $(none)?.remove();
  });
  document.querySelectorAll(".split-at").forEach((n) => { if ([...n.options].some((o) => o.value === splits[n.dataset.item])) n.value = splits[n.dataset.item]; });
  if (lit && !cfg.measurements.some((m) => m.item_id === lit)) lit = "";
  document.querySelectorAll(".highlight").forEach((b) => b.setAttribute("aria-pressed", String(lit === b.dataset.item)));
  layersChanged(); spacesChanged(); tablesChanged(); redraw();
  if (now.replaced) { liveNote("This sheet was replaced by a revised one.", { stay: true, link: { url: now.replaced.url, text: `Open ${now.replaced.name}` } }); return; }
  if (scaleState(now.scale) !== liveScale) { liveNote("The scale of this sheet was changed. Save or clear what you are drawing, then load the page again.", { stay: true }); return; }
  const mine = state.replaces && now.others.gone[state.replaces];
  if (mine) liveNote(`${mine} has already replaced ${state.replaces}, the line you are measuring again. Press Clear and look at the new line.`, { stay: true });
  else if (said) liveNote(said);
}
async function askLive() {
  clearTimeout(liveNext);
  if (document.hidden) return;  // asked again when the page is back in sight
  let wait = LIVE_EVERY;
  const before = posts;
  try {
    const answer = await fetch(`${cfg.live_url}?version=${cfg.version}`, { credentials: "same-origin" });
    if (answer.redirected || [401, 403, 404].includes(answer.status)) {
      liveNote("You are signed out, or this sheet is no longer open to you. Sign in again in another tab before you save.", { stay: true });
      return;
    }
    if (!answer.ok) throw new Error(String(answer.status));
    const now = await answer.json();
    // A save of this page that was under way is left to the next question.
    if (now.version !== cfg.version && before === posts && !saving) showLive(now);
  } catch { wait = LIVE_SLOW; }
  clearTimeout(liveNext);
  liveNext = setTimeout(askLive, wait);
}
document.addEventListener("visibilitychange", () => { if (!document.hidden) askLive(); });

async function post(url, body) {
  posts += 1; saving += 1;
  try { return await send(url, body); } finally { saving -= 1; }
}
async function send(url, body) {
  const csrf = document.querySelector("[name=csrfmiddlewaretoken]").value;
  const answer = await fetch(url, {
    method: "POST", credentials: "same-origin",
    headers: { "Content-Type": "application/json", "X-CSRFToken": csrf }, body: JSON.stringify(body),
  });
  return [answer.status, await answer.json()];
}

function markupRow(m) {
  const tr = $("markup-rows").insertRow();
  tr.dataset.markup = m.id;
  [m.kind, m.text, m.by, m.on].forEach((t) => { tr.insertCell().textContent = t; });
  const b = document.createElement("button");
  b.type = "button"; b.className = "remove-markup"; b.dataset.markup = m.id; b.textContent = "Remove";
  b.addEventListener("click", () => removeMarkup(m.id));
  tr.insertCell().appendChild(b);
  $("markup-count").textContent = String($("markup-rows").rows.length);
  $("no-markups")?.remove();
}

async function keepCheck() {
  // 8.9.2 "Keep as a note": the server works the value out again and keeps it as a Check markup.
  const [name] = CHECKS[state.tool];
  const geo = { points: state.current.map((p) => [p[0].toFixed(3), p[1].toFixed(3)]), check: name };
  if (name !== "Angle" && viewUsed()) geo.scale_view = viewUsed();
  const [status, data] = await post(cfg.markups_url, { kind: "Check", geometry: geo, text: $("markup-text").value });
  if (status !== 201) { say(`Not kept: ${data.error}`); return; }
  state.current = [];
  cfg.markups.push(data);
  markupRow(data);
  say(`Kept as a note: ${data.text}. It is a markup only: no quantity changed.`);
  redraw();
}

const viewUsed = () => regionNow()?.name ?? ($("scale-used")?.value || "");
async function saveMarkup(kind) {
  if (kind === "Dimension" && crossesScales()) { state.current = []; say(`Markup not saved: ${CROSSES}`); redraw(); return; }
  const points = state.current.map((p) => [p[0].toFixed(3), p[1].toFixed(3)]);
  const geo = kind === "Dimension" && viewUsed() ? { points, scale_view: viewUsed() } : { points };
  const [status, data] = await post(cfg.markups_url, { kind, geometry: geo, text: $("markup-text").value });
  state.current = [];
  if (status !== 201) { say(`Markup not saved: ${data.error}`); redraw(); return; }
  cfg.markups.push(data);
  markupRow(data);
  if (kind === "Note") $("markup-text").value = "";
  say(`${kind} saved. It is a markup only: no quantity changed.`);
  redraw();
}

async function removeMarkup(id) {
  const [status, data] = await post(cfg.markups_url, { remove: id });
  if (status !== 200) { say(`Not removed: ${data.error}`); return; }
  cfg.markups = cfg.markups.filter((m) => String(m.id) !== String(id));
  document.querySelector(`#markup-rows tr[data-markup="${id}"]`)?.remove();
  $("markup-count").textContent = String($("markup-rows").rows.length);
  say("Markup removed.");
  redraw();
}

function geometry() {
  const pts = state.current.map((p) => [p[0].toFixed(3), p[1].toFixed(3)]);
  const fix = (list) => list.map((p) => [p[0].toFixed(3), p[1].toFixed(3)]);
  if (state.tool === "Count") return { marks: pts, mark: markEntered() };
  const more = viewUsed() ? { scale_view: viewUsed() } : {};
  if (slopeEntered() && ["Length", "Area"].includes(state.tool)) more.slope = slopeEntered();
  if (state.typed) more.typed = { ...state.typed, start: state.typed.start.map((v) => Number(v).toFixed(3)) };
  if (state.tool === "Wall") return { points: pts, wall: { height: $("wall-height").value.trim() }, ...more, slope: undefined };
  if (state.tool === "Length") return vertical() ? { points: pts, vertical: vertical(), ...more } : { points: pts, ...more };
  const deductions = state.deductions.map((d) => (roundKind(d) ? { [roundKind(d)]: fix(d[roundKind(d)]) } : fix(d)));
  if (state.outline && state.current.length > 2) deductions.push(pts);
  if (state.tool === "Area" && $("hatch").value) more.hatch = $("hatch").value;
  return { outline: fix(state.outline || state.current), deductions, ...more };
}

async function saveScale() {
  // 8.1 step 4: the server works out pass or fail against the bid's tolerance.
  if (state.current.length !== 2) { say("Pick the two ends of a written dimension first."); return; }
  const [a, b] = state.current.map((p) => [p[0].toFixed(3), p[1].toFixed(3)]);
  const view = $("scale-view").value.trim();
  const body = { first: a, second: b, stated_scale: $("stated-scale").value.trim(), written_value: $("written-value").value.trim(), view };
  if (state.region) {
    if (!view) { say("Enter the detail's name: its rectangle belongs to it."); $("scale-view").focus(); return; }
    body.region = state.region.map((p) => [p[0].toFixed(3), p[1].toFixed(3)]);
  }
  const csrf = document.querySelector("[name=csrfmiddlewaretoken]").value;
  const answer = await fetch(cfg.scale_check_url, {
    method: "POST", credentials: "same-origin",
    headers: { "Content-Type": "application/json", "X-CSRFToken": csrf }, body: JSON.stringify(body),
  });
  const data = await answer.json();
  if (answer.status !== 201) { say(`Scale check not recorded: ${data.error}`); return; }
  if (view) say(`Scale check of the detail ${view}: ${data.result}. Reloading the sheet…`);
  else say(`Scale check ${data.result}.${data.scaled_tools_open ? " Length, Area and Volume are open." : ` Still locked: ${data.locked_because}.`} Reloading the sheet…`);
  window.location.reload();  // the lock and the scale readout change
}

async function applyScale() {
  // 8.9.1: this sheet's passing check on other sheets of the same page size and scale.
  const ids = [...document.querySelectorAll(".apply-to:checked")].map((b) => b.value);
  if (!ids.length) { say("Tick the sheets to use this scale check on first."); return; }
  const [status, data] = await post(cfg.scale_check_url, { apply_to: ids });
  if (status !== 201) { say(`Not applied: ${data.error}`); return; }
  say(`Scale check applied to ${data.applied.join(", ")}. Each shows "not checked on this sheet" and is capped at Medium confidence. Reloading…`);
  window.location.reload();
}

function listed(data, asked) {
  const confidence = data.confidence || asked;  // BS-105: as saved, which may be capped
  // A saved measurement joins the two lists under the drawing.
  cfg.measurements.push(data);
  layersChanged();
  const q = `${data.quantity.value ?? data.quantity.marker} ${data.unit}${inFeet(data.unit) && data.quantity.value ? ` = ${feetInches(Number(data.quantity.value))}` : ""}`;
  const lineRows = $("line-rows");
  if (lineRows) {
    const tr = lineRows.insertRow();
    tr.dataset.item = data.item_id;
    [data.item_id, data.description, data.package, q, confidence, "–"].forEach((t) => { tr.insertCell().textContent = t; });
    const cell = tr.insertCell();
    const acts = [["highlight", "Highlight", () => light(data.item_id)], ["redo", data.tool === "Count" ? "Add or remove marks" : "Measure again", () => measureAgain(data.item_id)]];
    if (data.geometry.outline) acts.push(["cutout", "Add a cutout", () => measureAgain(data.item_id, true)]);
    acts.push(["reuse", "Copy, change or offset", () => openReuse(data.item_id)]);
    if (data.tool === "Count" && cfg.spaces.length) acts.push(["split-spaces", "Split by space", () => splitBySpace(data.item_id)]);
    acts.push(["save-tool", "Save as a tool", () => openKeepTool(data.item_id)]);
    acts.forEach(([cls, text, act]) => {
      const b = document.createElement("button");
      b.type = "button"; b.className = cls; b.dataset.item = data.item_id; b.textContent = text;
      b.addEventListener("click", act);
      cell.append(b, " ");
    });
    $("line-count").textContent = String(lineRows.rows.length);
    $("no-lines")?.remove();
  }
  const rows = $("taken-rows");
  if (rows) {
    const tr = rows.insertRow();
    tr.dataset.item = data.item_id;
    [data.item_id, data.tool, data.package, data.tag, data.description, q].forEach((t) => { tr.insertCell().textContent = t; });
    $("taken-count").textContent = String(rows.rows.length);
    $("empty")?.remove();
  }
  return q;
}

async function finish() {
  if (!state.tool) { say("Choose a tool first."); return; }
  if (state.tool === "Scale") { saveScale(); return; }
  if (state.tool === "Space") { saveSpace(); return; }
  if (!["Count", ...SCALED].includes(state.tool)) { say(`${HINTS[state.tool]} There is nothing to save as a takeoff line.`); return; }
  if (state.tool === "Wall" && !$("wall-height").value.trim() && document.body.classList.contains("details-hidden")) fullView(true, true);
  if (state.tool === "Wall" && !$("wall-height").value.trim()) { say("Enter the wall Height in the side panel first."); $("wall-height").focus(); return; }
  const common = { package: $("package").value, tag: $("tag").value.trim(), confidence: $("confidence").value, fields: fields() };
  const body = { tool: state.tool === "Wall" ? "Area" : state.tool, geometry: geometry(), description: $("description").value, ...common };
  if (state.tool === "Volume" && $("depth").value.trim()) body.depth = $("depth").value.trim();
  body.layer = $("layer").value.trim();
  const [a, b] = $("saved-tool").value.split("/");
  if (b) body.saved_tool = { set: cfg.tool_sets[a].name, name: cfg.tool_sets[a].tools[b].name };
  if (state.replaces) body.replaces = state.replaces;
  const counted = state.tool === "Count" && !state.replaces ? state.symbols : null;
  if (counted) body.symbol_search = counted.id;
  if (state.tool === "Area" && alsoEntered()) body.also = alsoEntered();
  const corners = state.tool === "Length" && $("bends").checked ? state.current.slice(1, -1).filter((p) => !p.soft).map((p) => [p[0].toFixed(3), p[1].toFixed(3)]) : [];
  const [status, data] = await post(cfg.measurements_url, body);
  if (status !== 201) { say(`Not saved: ${data.error}`); return; }
  if (counted) { cfg.symbol_searches = cfg.symbol_searches.filter((s) => s.id !== counted.id); symbolRows(); }
  if (!state.replaces) remember();  // the panel stays filled (8.3a); not with a re-measured line's values (BS-117)
  if (hidden.has(data.layer)) { hidden.delete(data.layer); keepLayers(); }  // never saved out of sight
  let said = `Saved ${data.item_id}: ${listed(data, common.confidence)}`;
  (data.also || []).forEach((m) => { said += `, and ${m.item_id}: ${listed(m, common.confidence)}`; });
  if (corners.length) {  // B167: one count line with a mark at every bend of the run
    const name = $("bend-name").value.trim() || "Fitting";
    delete common.fields.waste;  // the run's waste is not the fittings'
    const [s2, d2] = await post(cfg.measurements_url, { tool: "Count", geometry: { marks: corners }, description: `${name} on ${data.item_id}`, ...common });
    said += s2 === 201 ? `, and ${d2.item_id}: ${listed(d2, common.confidence)} (${name}, one at each bend)` : `. The bends were not counted: ${d2.error}`;
  }
  if (data.location) said += `. Location: ${data.location}`;
  if (state.replaces) { say(`${said}. ${state.replaces} is kept as superseded. Reloading the sheet…`); window.location.reload(); return; }
  say(said);
  state.edges = []; state.edge = null;
  clear();
  refreshTables();
}

function light(itemId) {
  // Highlight one line's shape in red on the sheet; press again to put it back.
  lit = lit === itemId ? "" : itemId;
  document.querySelectorAll(".highlight").forEach((b) => b.setAttribute("aria-pressed", String(lit === b.dataset.item)));
  if (lit) { fullView(kept(FULL) !== "off" && window.innerWidth >= 900); if (page) zoomTo(fitWidth()); }
  redraw();
  if (lit) stage.scrollIntoView({ block: "nearest" });
}

function measureAgain(itemId, cutout = false) {
  // B167: a saved measurement is never changed. Its points are loaded to adjust or redraw;
  // saving makes a new line with a new Item ID and marks the old one superseded.
  const m = cfg.measurements.find((x) => x.item_id === itemId);
  const line = m?.columns ? m : cfg.lines.find((x) => x.item_id === itemId);  // a line just saved brings its own
  if (!m || !line) { say(`${itemId} has no measurement on this sheet to draw again.`); return; }
  fillOff();
  const geo = m.geometry, pts = (list) => list.map((p) => [Number(p[0]), Number(p[1])]);
  const keep = (d) => (roundKind(d) ? { [roundKind(d)]: pts(d[roundKind(d)]) } : pts(d));
  fullView(kept(FULL) !== "off" && window.innerWidth >= 900);  // back from the lists
  choose(geo.wall ? "Wall" : m.tool);
  if (state.tool !== (geo.wall ? "Wall" : m.tool)) return;  // locked
  state.panel = panelNow(); state.replaces = itemId;
  if (m.tool === "Count") state.current = pts(geo.marks);
  else if (geo.points) state.current = pts(geo.points);
  else if (cutout || (geo.deductions.length && roundKind(geo.deductions.at(-1)))) { state.outline = pts(geo.outline); state.deductions = geo.deductions.map(keep); }
  else if (geo.deductions.length) { state.outline = pts(geo.outline); state.deductions = geo.deductions.slice(0, -1).map(keep); state.current = pts(geo.deductions.at(-1)); }
  else state.current = pts(geo.outline);
  if (geo.typed) {
    state.typed = { ...geo.typed, start: geo.typed.start.map(Number) };
    if (state.outline) state.outline = drawnTyped(state.outline, geo.typed.shape); else state.current = drawnTyped(state.current, geo.typed.shape);
    $("typed-shape").value = geo.typed.shape; typedForm(); typedList();
  }
  // BS-117: every setting is the line's own, never what the panel was left at. The person may
  // change any of them before saving.
  fillPanel({ description: line.description, tag: m.tag || "", confidence: line.confidence, fields: { ...line.columns, waste: line.waste } });
  ["bends", "also-perimeter", "also-wall", "also-volume"].forEach((id) => { $(id).checked = false; });
  ["also-height", "also-depth"].forEach((id) => { $(id).value = ""; });
  $("layer").value = m.layer === m.package ? "" : m.layer; $("hatch").value = geo.hatch || "";
  $("mark-shape").value = geo.mark?.shape || "circle"; $("mark-colour").value = geo.mark?.colour || ""; $("mark-size").value = geo.mark?.size || "";
  $("remove-mark").checked = false; $("deduction-shape").value = "";
  if (m.tool === "Volume") $("depth").value = m.depth?.value ? String(Number(m.depth.value)) : "";
  if ([...$("package").options].some((o) => o.value === m.package)) $("package").value = m.package;
  $("vertical-count").value = geo.vertical?.count ?? ""; $("vertical-each").value = geo.vertical?.each ?? "";
  slopeKind(geo.slope?.degrees ? "degrees" : geo.slope?.percent ? "percent" : "ratio");
  $("slope-rise").value = geo.slope?.degrees ?? geo.slope?.percent ?? geo.slope?.rise ?? ""; $("slope-run").value = geo.slope?.run ?? "";
  $("wall-height").value = geo.wall?.height ?? "";
  if ($("scale-used")) $("scale-used").value = [...$("scale-used").options].some((o) => o.value === geo.scale_view) ? geo.scale_view : "";
  if (page) zoomTo(fitWidth());
  if (cutout) say(`Adding a cutout to ${itemId}: trace the opening (or choose Ellipse or Circle), then press Save the measurement. ${itemId} is kept as superseded and the new line gets a new Item ID.${m.tool === "Volume" ? " Check the Depth." : ""}`);
  else if (m.tool === "Count") say(`Changing the count ${itemId}: click to add marks, or tick "Remove a mark" and click one. Then press Save the measurement. ${itemId} is kept as superseded and the new line gets a new Item ID.`);
  else say(`Measuring ${itemId} again: drag a point, press Undo point and click new ones, or Clear and redraw. Then press Save the measurement. ${itemId} is kept as superseded and the new line gets a new Item ID.${m.tool === "Volume" ? " Check the Depth." : ""}`);
  redraw();
  stage.scrollIntoView({ block: "nearest" });
}

// 8.9.3 Saved tools: choosing one fills the panel. What the tool leaves blank is emptied, not
// left over from the line before, so a blank depth is saved as Unknown and never as an old one.
function toolList() {
  const groups = cfg.tool_sets.map((s, a) => {
    const g = document.createElement("optgroup");
    g.label = s.name;
    s.tools.forEach((t, b) => g.append(new Option(`${t.name} (${t.tool === "Wall" ? "Wall area" : t.tool})`, `${a}/${b}`)));
    return g;
  });
  $("saved-tool").replaceChildren(new Option("Choose a tool", ""), ...groups);
  $("saved-tool-box").hidden = !groups.length;
}
function useTool(t) {
  const picked = $("saved-tool").value;
  $("saved-tool").value = "";
  choose(t.tool);
  if (state.tool !== t.tool) return;  // locked: choose() said why
  $("saved-tool").value = picked;
  const put = (id, v) => { $(id).value = v ?? ""; };
  ["description", "tag", "layer", "hatch", "depth"].forEach((id) => put(id, t[id]));
  put("mark-shape", t.shape || "circle"); put("mark-colour", t.colour); put("mark-size", t.mark_size); put("wall-height", t.height);
  const kind = t.slope?.degrees ? "degrees" : t.slope?.percent ? "percent" : "ratio";
  slopeKind(kind); put("slope-rise", t.slope?.[kind === "ratio" ? "rise" : kind]); put("slope-run", t.slope?.run);
  ["vertical-count", "vertical-each", "also-height", "also-depth"].forEach((id) => put(id, ""));
  ["bends", "also-perimeter", "also-wall", "also-volume", "remove-mark"].forEach((id) => { $(id).checked = false; });
  document.querySelectorAll("[data-field]").forEach((i) => { i.value = t.columns?.[i.dataset.field] ?? ""; });
  put("waste", t.waste); put("confidence", t.confidence || "Medium");
  const has = [...$("package").options].some((o) => o.value && o.value === t.package);
  put("package", has ? t.package : "");
  const blank = t.tool === "Volume" && !t.depth ? " Its depth is blank: enter it, or it is saved as Unknown." : t.tool === "Wall" && !t.height ? " Enter the Height." : "";
  if (has) say(`${t.name} is ready. ${HINTS[t.tool]}${blank}`);
  else {
    if (document.body.classList.contains("details-hidden")) fullView(true, true);
    say(`${t.name}: ${t.package ? `${t.package} is not a quote package of this bid.` : "it names no package."} Choose the package, then measure.${blank}`);
    $("package").focus();
  }
  redraw();
}
let keeping = "";
function openKeepTool(itemId) {
  const m = cfg.measurements.find((x) => x.item_id === itemId);
  keeping = itemId;
  $("keep-tool-item").textContent = itemId; $("keep-tool-error").textContent = "";
  $("keep-tool-name").value = (m?.description || "").slice(0, 60);
  $("keep-tool").showModal(); $("keep-tool-name").select();
}
async function keepTool() {
  const csrf = document.querySelector("[name=csrfmiddlewaretoken]").value;
  $("keep-tool-save").disabled = true;
  const answer = await fetch(cfg.tools_url, {
    method: "POST", credentials: "same-origin", headers: { "X-CSRFToken": csrf },
    body: new URLSearchParams({ item: keeping, name: $("keep-tool-name").value }),
  });
  const data = await answer.json();
  $("keep-tool-save").disabled = false;
  if (answer.status !== 201) { $("keep-tool-error").textContent = `Not saved: ${data.error}`; return; }
  cfg.tool_sets = data.sets; toolList();
  $("keep-tool").close();
  say(`${data.tool.name} is saved as a tool of this bid. Choose it under "Use a saved tool" in the side panel.`);
}

async function splitLine(itemId) {
  // 8.9.2 Split a run: two new lines; the old one is kept as superseded (never changed).
  const where = document.querySelector(`.split-at[data-item="${itemId}"]`);
  const [status, data] = await post(cfg.measurements_url, { split: itemId, at: where.value });
  if (status !== 201) { say(`Not split: ${data.error}`); return; }
  say(`${itemId} split into ${data.split.map((m) => m.item_id).join(" and ")}. Reloading the sheet…`);
  window.location.reload();
}

// 8.9.2 Copy as, Change to, Offset: a new line from a saved line's points. The server works
// out everything again; this box only asks.
const KINDS = { same: "The same kind", area: "Area", perimeter: "Perimeter length", wall: "Wall area", volume: "Volume" };
let reusing = null;
const closedRun = (m) => m.tool === "Length" && m.geometry.points.length > 3 && String(m.geometry.points[0]) === String(m.geometry.points.at(-1));
const kindsOf = (m) => (m.tool === "Area" && m.geometry.outline ? ["same", "perimeter", "wall", "volume"] : closedRun(m) ? ["same", "area"] : ["same"]);
const options = (select, pairs) => select.replaceChildren(...pairs.map(([v, t]) => new Option(t, v)));
const reuseAction = () => document.querySelector('[name="reuse-action"]:checked').value;
function reuseForm() {
  const act = reuseAction(), kind = $("reuse-kind").value, off = act === "offset", g = reusing.geometry;
  const show = (id, on) => { $(id).hidden = !on; };
  show("reuse-kind-box", !off); show("reuse-height-box", !off && kind === "wall"); show("reuse-depth-box", !off && kind === "volume");
  show("reuse-distance-box", off); show("reuse-side-box", off);
  const left = off ? (g.vertical ? "Drops and risers are not copied." : "")
    : kind === "same" ? "Choose another package or description, so the same thing is not counted twice."
      : [g.slope && "the slope", g.vertical && "drops and risers", g.deductions?.length && kind !== "volume" && "the openings"].filter(Boolean).join(", ").replace(/^(.)(.*)$/, (_, a, b) => `Not carried over: ${a}${b}.`);
  $("reuse-note").firstElementChild.textContent = left || "";
}
function openReuse(itemId) {
  const m = reusing = cfg.measurements.find((x) => x.item_id === itemId);
  if (!m) { say(`${itemId} has no measurement on this sheet.`); return; }
  $("reuse-item").textContent = itemId; $("reuse-error").textContent = "";
  document.querySelector('[name="reuse-action"][value="copy_as"]').checked = true;
  options($("reuse-kind"), kindsOf(m).map((k) => [k, KINDS[k]]).reverse());
  $("reuse-can-offset").hidden = !(m.tool === "Length" || (m.tool === "Area" && m.geometry.outline));
  const ring = m.tool === "Area" || closedRun(m);
  options($("reuse-side"), ring ? [["outward", "Outward"], ["inward", "Inward"]] : [["left", "Left of the way it was drawn"], ["right", "Right of the way it was drawn"]]);
  $("reuse-package").replaceChildren(...[...$("package").options].filter((o) => o.value).map((o) => o.cloneNode(true)));
  $("reuse-package").value = m.package; $("reuse-description").value = "";
  $("reuse-description").placeholder = `blank = from "${m.description}"`;
  $("reuse-unit").textContent = ["M", "M2"].includes(m.unit) ? "m" : "feet";
  ["reuse-height", "reuse-depth", "reuse-distance"].forEach((id) => { $(id).value = ""; });
  reuseForm();
  $("reuse").showModal();
}
async function saveReuse() {
  const act = reuseAction(), v = (id) => $(id).value.trim();
  const body = { [act]: reusing.item_id, package: v("reuse-package"), description: v("reuse-description") };
  if (act === "offset") Object.assign(body, { distance: v("reuse-distance"), side: v("reuse-side") });
  else Object.assign(body, { kind: v("reuse-kind"), height: v("reuse-kind") === "wall" ? v("reuse-height") : "", depth: v("reuse-kind") === "volume" ? v("reuse-depth") : "" });
  $("reuse-save").disabled = true;
  const [status, data] = await post(cfg.measurements_url, body);
  $("reuse-save").disabled = false;
  if (status !== 201) { $("reuse-error").textContent = `Not saved: ${data.error}`; return; }
  $("reuse").close();
  const from = reusing.item_id;
  if (act === "change_to") {  // the old line leaves the page's lists, as after Measure again
    say(`${from} changed to ${data.item_id}: ${data.quantity.value ?? data.quantity.marker} ${data.unit}. Reloading the sheet…`);
    window.location.reload();
    return;
  }
  if (hidden.has(data.layer)) { hidden.delete(data.layer); keepLayers(); }
  say(`Saved ${data.item_id} from ${from}: ${listed(data, data.confidence)}`);
  redraw();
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

let drag = null, grip = null, skipClick = false;
const at = (e) => { const box = svg.getBoundingClientRect(); return [e.clientX - box.left, e.clientY - box.top]; };
svg.addEventListener("pointerdown", (e) => {
  // Move the sheet: drag with the Move tool, or with the middle button under any tool.
  if (state.tool === "Move" || e.button === 1) {
    e.preventDefault();
    drag = { x: e.clientX, y: e.clientY, left: stage.scrollLeft, top: stage.scrollTop };
    svg.setPointerCapture(e.pointerId);
    return;
  }
  // B167: drag a point of the shape being drawn to adjust it before saving.
  if (e.button !== 0 || !state.viewport || !["Count", ...SCALED].includes(state.tool)) return;
  const [vx, vy] = at(e);
  const i = state.current.findIndex((p) => { const [x, y] = toView(p); return !p.soft && Math.hypot(x - vx, y - vy) <= 7; });
  if (i >= 0) { grip = { i, moved: false }; svg.setPointerCapture(e.pointerId); }
});
svg.addEventListener("pointerleave", () => showTarget(null));
svg.addEventListener("pointermove", (e) => {
  showTarget(e);
  if (drag) {
    stage.scrollLeft = drag.left - (e.clientX - drag.x);
    stage.scrollTop = drag.top - (e.clientY - drag.y);
  } else if (grip) {
    const [vx, vy] = at(e), [ox, oy] = toView(state.current[grip.i]);
    if (!grip.moved && Math.hypot(ox - vx, oy - vy) < 3) return;
    grip.moved = true;
    const to = toPdf(vx, vy), from = state.current[grip.i];
    if (state.typed && !state.outline) {  // a typed size keeps its size: the whole shape moves
      const by = [to[0] - from[0], to[1] - from[1]];
      state.current.forEach((p) => { p[0] += by[0]; p[1] += by[1]; });
      state.typed.start = [Number(state.typed.start[0]) + by[0], Number(state.typed.start[1]) + by[1]];
    } else state.current[grip.i] = to;
    redraw();
  }
});
svg.addEventListener("pointerup", () => { drag = null; if (grip?.moved) { skipClick = true; setTimeout(() => { skipClick = false; }, 0); } grip = null; });
svg.addEventListener("pointercancel", () => { drag = null; grip = null; });

svg.addEventListener("click", (e) => {
  if (skipClick) { skipClick = false; return; }
  if (!state.viewport) return;
  if (!state.tool) { say("Choose a tool at the left of the drawing first."); return; }
  if (state.tool === "Move") return;
  if (state.tool === "Note" && !$("markup-text").value.trim()) { say("Type the note's text in the bar above first, then click where it goes."); $("markup-text").focus(); return; }
  if (state.typed && !state.outline) { say("This size is typed. Drag a point to move it, press Undo point or Clear to start again, or Add deduction to take an opening out."); return; }
  const [vx, vy] = at(e);
  const [x, y] = state.tool === "Symbol" ? toPdf(vx, vy) : target(vx, vy, e.shiftKey).p, prev = state.current.at(-1);
  if (state.tool === "Count" && $("remove-mark").checked) {  // 8.9.2 Remove one mark
    const near = state.current.map((p, i) => [dist(toView(p), [vx, vy]), i]).sort((a, b) => a[0] - b[0])[0];
    if (!near || near[0] > 14) { say("Click on one of the marks of this count to remove it."); return; }
    state.current.splice(near[1], 1); state.steps = [];
    say(`Mark removed: ${state.current.length} left. Untick "Remove a mark" to add marks again.`);
    redraw();
    return;
  }
  if (filling()) { fillClick(edging() ? [x, y] : toPdf(vx, vy)); return; }  // a fill never starts on a snapped line
  if (isArea() && ROUND_HINT[$("deduction-shape").value]) {
    if (!state.outline && state.current.length > 2) addDeduction();
    if (state.outline) { roundClick(x, y); return; }
    $("deduction-shape").value = "";  // BS-111: this click belongs to the outline
    say("The outline comes first: this click is part of it. Choose the ellipse or circle again once the outline is drawn.");
  }
  if (TWO_CLICKS.includes(state.tool) && state.current.length >= 2) state.current = [];  // start again
  if (CHECKS[state.tool] && state.current.length >= CHECKS[state.tool][1]) state.current = [];
  if (state.curve && prev && (isLine() || isArea())) {  // Curve: a point on the curve, then its end
    if (!state.arc) { state.arc = [x, y]; say("Curve: now click where the curve ends."); redraw(); return; }
    const added = arc(prev, state.arc, [x, y]);
    state.arc = null;
    state.current.push(...added); state.steps.push(added.length);
    say("Curve added. Click on for a straight piece, or a point on the next curve.");
    redraw();
    return;
  }
  state.current.push([x, y]); state.steps.push(1);
  if (isArea() && $("rect").checked && state.current.length === 2) {  // Rectangle: two opposite corners
    const [a, b] = state.current;
    state.current = [a, [b[0], a[1]], b, [a[0], b[1]]]; state.steps = [4];
    say("Rectangle drawn. Press Save the measurement, or Add deduction to take an opening out.");
  }
  if (state.tool === "Region" && state.current.length === 2) {  // 8.9.1: kept until the check is recorded
    state.region = state.current;
    choose("Scale");
    say("Rectangle drawn. Now click the two ends of a written dimension inside the detail, enter its scale, the written value and its name, then Record the scale check.");
    return;
  }
  if (state.tool === "Table") { placeTable(state.current[0]); return; }
  if (state.tool === "LineUp") {
    if (state.current.length === 4) lineUp(state.current.map((q) => q.map(Number))); else say(LINE_UP[state.current.length]);
    return;
  }
  if (state.tool === "Symbol" && state.current.length === 2) { askSymbols(state.current); return; }
  if (state.tool === "Note" || (MARKUPS.includes(state.tool) && state.current.length === 2)) { saveMarkup(state.tool); return; }
  redraw();
});

document.addEventListener("keydown", (e) => {
  if (e.target.closest("input, select, textarea") || $("reuse").open || $("keep-tool").open) return;
  if (e.key === "Enter") { e.preventDefault(); finish(); }
  else if (e.key === "Escape") clear();
  else if (e.key === "Backspace") { e.preventDefault(); undo(); }
});

stage.addEventListener("wheel", (e) => {
  if (!e.ctrlKey) return;  // Ctrl + wheel zooms
  e.preventDefault();
  zoomTo(state.zoom * (e.deltaY < 0 ? 1.1 : 1 / 1.1));
}, { passive: false });

document.querySelectorAll("[data-tool]").forEach((b) => b.addEventListener("click", () => choose(b.dataset.tool)));
$("deduct").addEventListener("click", addDeduction);
$("close-loop").addEventListener("click", () => {
  // Perimeter: the length returns to its first point.
  if (!isLine() || state.current.length < 3) return;
  state.current.push([...state.current[0]]); state.steps.push(1);
  say("Loop closed: this is the whole way round. Press Save the measurement.");
  redraw();
});
$("show-markups").addEventListener("change", redraw);
$("print").addEventListener("click", () => window.print());
["vertical-count", "vertical-each", "slope-rise", "slope-run", "wall-height"].forEach((id) => $(id).addEventListener("input", readout));
$("scale-used")?.addEventListener("change", redraw);
$("curve").addEventListener("click", () => {
  state.curve = !state.curve; state.arc = null;
  $("curve").setAttribute("aria-pressed", String(state.curve));
  say(state.curve ? "Curve is on: click the start, then a point on the curve, then its end. Press Curve again for straight pieces." : "Curve is off: clicks draw straight pieces.");
  redraw();
});
$("fill").addEventListener("change", () => {
  if (!$("fill").checked) {  // the filled outline stays, to go on by hand
    fillOff(); redraw();
    say(state.outline ? "Fill is off. Trace another opening, or press Save the measurement." : HINTS[state.tool]);
    return;
  }
  $("rect").checked = false; if (state.curve) $("curve").click();
  $("fill-options").hidden = false; clear(); say(FILL_HINT);
});
$("rect").addEventListener("change", () => { if ($("rect").checked && $("fill").checked) { fillOff(); clear(); say(HINTS[state.tool]); } });
$("fill-edge").addEventListener("click", () => {
  const on = !edging();
  $("fill-edge").setAttribute("aria-pressed", String(on)); state.edge = null;
  say(on ? "Boundary line: click one side of the opening, then the other." : FILL_HINT);
  redraw();
});
$("rotate").addEventListener("click", async () => {
  state.turn = (state.turn + 90) % 360;
  try { localStorage.setItem(TURN, String(state.turn)); } catch { /* storage off */ }
  await zoomTo(fitWidth());
});
$("full-view").addEventListener("click", async () => {
  const on = !document.body.classList.contains("takeoff-full");
  keep(FULL, on ? "on" : "off");
  cfg.choices.full_view = on; prefer({ full_view: on });
  if (on && window.innerWidth < 900) fullView(true, false);  // BS-107: no room for the side panel beside it
  else fullView(on);
  if (page) await zoomTo(fitWidth());
});
$("details-toggle").addEventListener("click", async () => {
  const show = document.body.classList.contains("details-hidden");
  keep(DETAILS, show ? "shown" : "hidden");
  cfg.choices.details = show; prefer({ details: show });
  fullView(true, show);
  if (page) await zoomTo(fitWidth());
});
$("lists-link").addEventListener("click", async () => {
  fullView(false);  // this once; the choice of Full view is kept
  if (page) await zoomTo(fitWidth());
  $("sheet-lines").scrollIntoView();
});
$("overlay-earlier")?.addEventListener("change", () => {
  const on = $("overlay-earlier").checked;
  $("compare-tools").hidden = !on;
  zoomTo(state.zoom);
  if (on && cfg.earlier.compared.status === "Waiting") comparisonNow(true);
});
$("show-changes")?.addEventListener("change", redraw);
$("line-up")?.addEventListener("click", () => choose("LineUp"));
$("keep-check").addEventListener("click", keepCheck);
$("typed-shape").addEventListener("change", () => { if (state.typed && !state.outline) { state.current = [state.typed.start]; state.typed = null; typedList(); redraw(); } typedForm(); });
$("typed-draw").addEventListener("click", typeSize);
$("typed").addEventListener("keydown", (e) => { if (e.key === "Enter" && e.target.matches("input")) { e.preventDefault(); e.stopPropagation(); typeSize(); } });
typedForm();
const ROW_BUTTONS = {
  ".cutout": (b) => measureAgain(b.dataset.item, true),
  ".save-tool": (b) => openKeepTool(b.dataset.item),
  ".split-spaces": (b) => splitBySpace(b.dataset.item),
  ".reuse": (b) => openReuse(b.dataset.item),
  ".split": (b) => splitLine(b.dataset.item),
  ".redo": (b) => measureAgain(b.dataset.item),
  ".remove-markup": (b) => removeMarkup(b.dataset.markup),
  ".highlight": (b) => light(b.dataset.item),
};
function rowButtons(root) {
  Object.entries(ROW_BUTTONS).forEach(([name, act]) => root.querySelectorAll(name).forEach((b) => b.addEventListener("click", () => act(b))));
}
rowButtons(document);
$("apply-scale-save")?.addEventListener("click", applyScale);
["mark-shape", "mark-colour", "mark-size"].forEach((id) => $(id).addEventListener("input", redraw));
$("saved-tool").addEventListener("change", () => { const [a, b] = $("saved-tool").value.split("/"); if (b) useTool(cfg.tool_sets[a].tools[b]); });
$("keep-tool-save").addEventListener("click", keepTool);
$("keep-tool-form").addEventListener("submit", (e) => { e.preventDefault(); keepTool(); });
$("keep-tool-cancel").addEventListener("click", () => $("keep-tool").close());
toolList();
$("space-pick").addEventListener("click", () => choose("Space"));
$("space-save").addEventListener("click", saveSpace);
$("space-name").addEventListener("input", redraw);
$("space-name").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); saveSpace(); } });
$("fill-locations").addEventListener("click", fillLocations);
spacesChanged();
$("table-pick").addEventListener("click", () => choose("Table"));
$("symbol-pick").addEventListener("click", () => choose("Symbol"));
$("symbol-sheets").append(...cfg.table_options.sheets.map(([id, name]) => new Option(name, id, id === cfg.sheet_id, id === cfg.sheet_id)));
$("symbol-alike").addEventListener("input", () => markSymbols());
symbolRows();
cfg.symbol_searches.filter((s) => s.status === "Waiting").forEach((s) => waitFor(s, false));
$("table-scope").addEventListener("change", () => { $("table-sheets-box").hidden = $("table-scope").value !== "Chosen sheets"; });
$("table-sheets").append(...cfg.table_options.sheets.map(([id, name]) => new Option(name, id)));
[["table-layers", "layers"], ["table-packages", "packages"], ["table-tool-set", "tool_sets"]].forEach(([id, k]) => $(id).append(...cfg.table_options[k].map((n) => new Option(n, n))));
tablesChanged();
$("deduction-shape").addEventListener("change", () => {
  const hint = ROUND_HINT[$("deduction-shape").value];
  if (hint && !state.outline && state.current.length > 2) addDeduction();
  else if (hint) say(state.outline ? hint : "Draw the outline first; then the ellipse or circle is taken out of it.");
});
document.querySelectorAll('[name="reuse-action"], #reuse-kind').forEach((n) => n.addEventListener("change", reuseForm));
$("reuse-save").addEventListener("click", saveReuse);
$("reuse-form").addEventListener("input", () => { $("reuse-error").textContent = ""; });
$("reuse-form").addEventListener("submit", (e) => { e.preventDefault(); saveReuse(); });
$("reuse-cancel").addEventListener("click", () => $("reuse").close());
$("slope-kind").addEventListener("change", () => { slopeKind($("slope-kind").value); readout(); });
[["show-spaces", "spaces"], ["show-segments", "segments"], ["show-captions", "captions"], ["snap", "snap"], ["lock-45", "lock45"]].forEach(([id, name]) => {
  if (cfg.choices[name] !== undefined) $(id).checked = cfg.choices[name];
  $(id).addEventListener("change", () => { redraw(); prefer({ [name]: $(id).checked }); });
});
$("snap").addEventListener("change", () => { if ($("snap").checked) readLines(true); });
$("layers-hidden").addEventListener("click", () => { hidden.clear(); keepLayers(); });
layersChanged();
$("undo").addEventListener("click", undo);
$("clear").addEventListener("click", clear);
$("zoom-in").addEventListener("click", () => zoomTo(state.zoom * 1.25));
$("zoom-out").addEventListener("click", () => zoomTo(state.zoom / 1.25));
$("zoom-fit").addEventListener("click", () => zoomTo(fitWidth()));
// The hold reason's link opens the scale check in the side panel.
document.querySelector('a[href="#scale-check"]')?.addEventListener("click", () => { const d = $("scale-check"); if (d) d.open = true; });
$("finish").addEventListener("click", finish);
$("scale-pick")?.addEventListener("click", () => choose("Scale"));
$("region-pick")?.addEventListener("click", () => { state.region = null; choose("Region"); });
$("show-regions")?.addEventListener("change", redraw);
$("scale-save")?.addEventListener("click", saveScale);
$("show-taken").addEventListener("change", redraw);  // 8.3a "Show taken off"
$("tag").addEventListener("input", redraw);
document.querySelectorAll(".make-line").forEach((b) => b.addEventListener("click", () => makeLine(b.dataset.item)));
restore();
// Full view is how the page opens on a screen wide enough for it, unless it was turned off.
fullView(kept(FULL) !== "off" && window.innerWidth >= 900);

vectors = await import(cfg.vectors);
pdfjs = await import(cfg.pdfjs);
pdfjs.GlobalWorkerOptions.workerSrc = cfg.worker;
try {
  const doc = await pdfjs.getDocument({ url: cfg.pdf, withCredentials: true }).promise;
  page = await doc.getPage(cfg.page);
  state.zoom = fitWidth();  // the whole width first; zoom in for detail
  await render();
  if ($("snap").checked) readLines(false);
  // T16d: the change list opens the sheet in two colours, at one change (?compare=).
  const compare = new URLSearchParams(window.location.search).get("compare");
  if (compare && cfg.earlier) {
    shownChange = Number(compare) || 0;
    $("overlay-earlier").checked = true; $("overlay-earlier").dispatchEvent(new Event("change"));
    const r = cfg.earlier.compared.changes.find((c) => c.id === shownChange);
    if (r) {
      const [a, b] = [toView([r.box[0], r.box[1]]), toView([r.box[2], r.box[3]])];
      stage.scrollLeft = (a[0] + b[0]) / 2 - stage.clientWidth / 2; stage.scrollTop = (a[1] + b[1]) / 2 - stage.clientHeight / 2;
      say(`Change ${r.row}: ${r.kind.toLowerCase()}. Red is only on the earlier sheet, blue only on this one, dark on both.`);
    }
  }
  // 8.9.4: a row of the takeoff list opens its sheet with the line highlighted (?line=).
  const asked = new URLSearchParams(window.location.search).get("line");
  if (asked && cfg.measurements.some((m) => m.item_id === asked)) { light(asked); say(`${asked} is shown in red.`); }
} catch (err) {
  say(`The sheet could not be shown: ${err.message}`);
}
askLive();
