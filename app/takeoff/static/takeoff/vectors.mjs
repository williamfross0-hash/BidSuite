// The drawing's own lines, for Snap and the 45° lock in the takeoff viewer (design 8.9.5; T16a).
// Read from the PDF page in the browser with PDF.js: nothing is saved or sent, and a snapped
// point is a click like any other (8.9.0 rule 5: the server works out the quantity). Every
// point here is in PDF points. A scanned sheet has no drawn lines; the viewer then uses its
// dark pixels, as before.
export const MOST = 400000;  // pieces kept from one sheet
const CURVE = 8, CELL = 18, MOST_CELLS = 4000, MOST_NEAR = 80;

const mul = (m, t) => [
  m[0] * t[0] + m[2] * t[1], m[1] * t[0] + m[3] * t[1], m[0] * t[2] + m[2] * t[3],
  m[1] * t[2] + m[3] * t[3], m[0] * t[4] + m[2] * t[5] + m[4], m[1] * t[4] + m[3] * t[5] + m[5],
];
const put = (m, x, y) => [m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]];

export function lines(list, OPS) {
  // Each piece is [x1, y1, x2, y2, first end is a corner, second end is a corner]; picture is
  // the size of the largest picture on the page, in square PDF points.
  const out = [], kept = [];
  let m = [1, 0, 0, 1, 0, 0], white = false, blank = false, notes = 0, full = false, picture = 0;
  const pictures = new Set([OPS.paintImageXObject, OPS.paintInlineImageXObject, OPS.paintImageMaskXObject].filter(Boolean));
  const strokes = new Set([OPS.stroke, OPS.closeStroke, OPS.fillStroke, OPS.eoFillStroke, OPS.closeFillStroke, OPS.closeEOFillStroke]);
  const fills = new Set([OPS.fill, OPS.eoFill]);
  const add = (a, b, ca, cb) => {
    if (a[0] === b[0] && a[1] === b[1]) return;
    if (out.length >= MOST) { full = true; return; }
    const p = put(m, ...a), q = put(m, ...b);
    out.push([...p, ...q, ca, cb]);
  };
  const path = (d) => {
    let start = null, now = null;
    for (let i = 0; i < d.length;) {
      const op = d[i++];
      if (op === 0) { start = now = [d[i], d[i + 1]]; i += 2; }
      else if (op === 1) { const to = [d[i], d[i + 1]]; i += 2; add(now, to, true, true); now = to; }
      else if (op === 2 || op === 3) {
        const n = op === 2 ? 3 : 2, c = [now];
        for (let k = 0; k < n; k++) { c.push([d[i], d[i + 1]]); i += 2; }
        let was = now;
        for (let k = 1; k <= CURVE; k++) {
          const t = k / CURVE;
          let p = c;
          while (p.length > 1) p = p.slice(1).map((q, j) => [p[j][0] + (q[0] - p[j][0]) * t, p[j][1] + (q[1] - p[j][1]) * t]);
          add(was, p[0], k === 1, k === CURVE); was = p[0];
        }
        now = c[n];
      } else if (op === 4) { if (start && now) add(now, start, true, true); now = start; }
      else return;  // a path this reader does not know: leave the rest of it out
    }
  };
  list.fnArray.forEach((fn, i) => {
    const a = list.argsArray[i];
    if (fn === OPS.beginAnnotation) notes += 1;
    else if (fn === OPS.endAnnotation) notes = Math.max(0, notes - 1);
    else if (fn === OPS.save || fn === OPS.paintFormXObjectBegin) {
      kept.push([m, white, blank]);
      if (fn === OPS.paintFormXObjectBegin && a?.[0]) m = mul(m, a[0]);
    } else if (fn === OPS.restore || fn === OPS.paintFormXObjectEnd) { if (kept.length) [m, white, blank] = kept.pop(); }
    else if (fn === OPS.transform) m = mul(m, a);
    else if (pictures.has(fn)) picture = Math.max(picture, Math.abs(m[0] * m[3] - m[1] * m[2]));  // a scan (T16b)
    else if (fn === OPS.setFillRGBColor) white = /^#f{6}$/i.test(String(a[0]));
    else if (fn === OPS.setStrokeRGBColor) blank = /^#f{6}$/i.test(String(a[0]));
    else if (fn === OPS.constructPath && !notes && a?.[1]?.[0]) {
      // A shape or line drawn white hides what is under it; it is not a line of the drawing.
      if ((strokes.has(a[0]) && !blank) || (fills.has(a[0]) && !white)) path(a[1][0]);
    }
  });
  return { pieces: out, full, picture };
}

const key = (i, j) => i * 100003 + j;
export function index(pieces) {
  // A grid of small squares, so that a click looks only at the lines near it.
  const cells = new Map(), long = [];
  pieces.forEach((s, n) => {
    const len = Math.hypot(s[2] - s[0], s[3] - s[1]), steps = Math.ceil(len / (CELL / 2));
    if (steps > MOST_CELLS) { long.push(n); return; }
    let last = null;
    for (let k = 0; k <= steps; k++) {
      const t = steps ? k / steps : 0;
      const c = key(Math.floor((s[0] + (s[2] - s[0]) * t) / CELL), Math.floor((s[1] + (s[3] - s[1]) * t) / CELL));
      if (c === last) continue;
      last = c;
      if (cells.has(c)) cells.get(c).push(n); else cells.set(c, [n]);
    }
  });
  return { pieces, cells, long };
}

function foot(s, x, y) {
  const dx = s[2] - s[0], dy = s[3] - s[1], l2 = dx * dx + dy * dy;
  const t = l2 ? Math.max(0, Math.min(1, ((x - s[0]) * dx + (y - s[1]) * dy) / l2)) : 0;
  return [s[0] + dx * t, s[1] + dy * t];
}

function near(ix, x, y, r) {
  const found = new Set(ix.long), e = r + CELL / 2;  // a line may only clip the corner of a square
  for (let i = Math.floor((x - e) / CELL); i <= Math.floor((x + e) / CELL); i++) {
    for (let j = Math.floor((y - e) / CELL); j <= Math.floor((y + e) / CELL); j++) (ix.cells.get(key(i, j)) || []).forEach((n) => found.add(n));
  }
  return [...found].map((n) => { const s = ix.pieces[n], p = foot(s, x, y); return { s, p, d: Math.hypot(p[0] - x, p[1] - y) }; })
    .filter((c) => c.d <= r).sort((a, b) => a.d - b.d).slice(0, MOST_NEAR);
}

function cross(a, b) {
  const rx = a[2] - a[0], ry = a[3] - a[1], sx = b[2] - b[0], sy = b[3] - b[1], den = rx * sy - ry * sx;
  if (Math.abs(den) < 1e-9 * Math.hypot(rx, ry) * Math.hypot(sx, sy)) return null;  // side by side
  const t = ((b[0] - a[0]) * sy - (b[1] - a[1]) * sx) / den, u = ((b[0] - a[0]) * ry - (b[1] - a[1]) * rx) / den;
  const slack = 1e-6;
  return t < -slack || t > 1 + slack || u < -slack || u > 1 + slack ? null : [a[0] + rx * t, a[1] + ry * t];
}

export function nearest(ix, x, y, r) {
  // The nearest corner or crossing within r; with none, the nearest point on a line.
  const by = near(ix, x, y, r);
  let best = null, gap = r;
  const take = (p, kind) => { const d = Math.hypot(p[0] - x, p[1] - y); if (d <= gap && (!best || d < gap)) { gap = d; best = { p, kind }; } };
  by.forEach(({ s }) => { if (s[4]) take([s[0], s[1]], "end"); if (s[5]) take([s[2], s[3]], "end"); });
  by.forEach(({ s }, i) => by.slice(i + 1).forEach((o) => { const p = cross(s, o.s); if (p) take(p, "crossing"); }));
  return best || (by.length ? { p: by[0].p, kind: "line" } : null);
}

export function lock(from, x, y) {
  // The point straight across, up or at 45° from `from`, nearest to where the pointer is.
  const turn = Math.round(Math.atan2(y - from[1], x - from[0]) / (Math.PI / 4)), far = Math.SQRT1_2;
  const dir = [[1, 0], [far, far], [0, 1], [-far, far], [-1, 0], [-far, -far], [0, -1], [far, -far]][((turn % 8) + 8) % 8];
  const along = (x - from[0]) * dir[0] + (y - from[1]) * dir[1];
  return { p: [from[0] + dir[0] * along, from[1] + dir[1] * along], dir };
}

export function along(ix, from, held, r) {
  // On a locked direction: where it meets a line of the drawing within r, else level with a corner.
  const { p, dir } = held, a = [p[0] - dir[0] * r, p[1] - dir[1] * r, p[0] + dir[0] * r, p[1] + dir[1] * r];
  const by = near(ix, p[0], p[1], r);
  const pick = (list) => list.filter(Boolean).map((q) => [Math.hypot(q[0] - p[0], q[1] - p[1]), q]).filter(([d]) => d <= r).sort((m, n) => m[0] - n[0])[0]?.[1];
  const met = pick(by.map(({ s }) => cross(a, s)));
  if (met) return { p: met, kind: "crossing" };
  const level = pick(by.flatMap(({ s }) => [s[4] && [s[0], s[1]], s[5] && [s[2], s[3]]]).filter(Boolean).map((q) => {
    const t = (q[0] - from[0]) * dir[0] + (q[1] - from[1]) * dir[1];
    return [from[0] + dir[0] * t, from[1] + dir[1] * t];
  }));
  return level ? { p: level, kind: "level" } : null;
}
