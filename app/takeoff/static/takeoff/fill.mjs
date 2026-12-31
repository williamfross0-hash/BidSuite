// Fill: the outline of the closed-in area around a click (design 8.9.5; T16b). It works on a
// fine grid laid over the sheet, in PDF points, and gives back points on the drawing's own
// corners where it can. What it finds is only a proposal: nothing is saved until the person
// saves the measurement, and the server then works the quantity out from the points (8.9.0).
import { index, nearest } from "./vectors.mjs";

const MOST = 3000, FINEST = 0.5;  // squares along the longer side of a sheet; PDF points

export function grid(box) {
  const w = box[2] - box[0], h = box[3] - box[1], cell = Math.max(FINEST, Math.max(w, h) / MOST);
  return { cell, x0: box[0] - 2 * cell, y0: box[1] - 2 * cell, nx: Math.ceil(w / cell) + 4, ny: Math.ceil(h / cell) + 4 };
}

function draw(g, mask, x1, y1, x2, y2) {
  let i = Math.floor((x1 - g.x0) / g.cell), j = Math.floor((y1 - g.y0) / g.cell);
  const m = Math.floor((x2 - g.x0) / g.cell), n = Math.floor((y2 - g.y0) / g.cell);
  const dx = Math.abs(m - i), dy = -Math.abs(n - j), sx = i < m ? 1 : -1, sy = j < n ? 1 : -1;
  let err = dx + dy, left = 4 * (g.nx + g.ny);
  while (left-- > 0) {
    if (i >= 0 && j >= 0 && i < g.nx && j < g.ny) mask[j * g.nx + i] = 1;
    if (i === m && j === n) return;
    const e2 = 2 * err;
    if (e2 >= dy) { err += dy; i += sx; }
    if (e2 <= dx) { err += dx; j += sy; }
  }
}

function apart(on, nx, ny) {
  // The square of each square's distance to the nearest one that is on (Felzenszwalb).
  const far = 1e12, f = new Float64Array(nx * ny), most = Math.max(nx, ny);
  for (let k = 0; k < f.length; k++) f[k] = on[k] ? 0 : far;
  const v = new Int32Array(most), z = new Float64Array(most + 1), row = new Float64Array(most);
  const pass = (n, start, step) => {
    for (let q = 0; q < n; q++) row[q] = f[start + q * step];
    let k = 0; v[0] = 0; z[0] = -Infinity; z[1] = Infinity;
    for (let q = 1; q < n; q++) {
      let s;
      do { const p = v[k]; s = (row[q] + q * q - row[p] - p * p) / (2 * (q - p)); } while (s <= z[k] && --k >= 0);
      k += 1; v[k] = q; z[k] = s; z[k + 1] = Infinity;
    }
    k = 0;
    for (let q = 0; q < n; q++) { while (z[k + 1] < q) k += 1; f[start + q * step] = (q - v[k]) ** 2 + row[v[k]]; }
  };
  for (let i = 0; i < nx; i++) pass(ny, i, nx);
  for (let j = 0; j < ny; j++) pass(nx, j * nx, 1);
  return f;
}

const FOUR = [[1, 0], [-1, 0], [0, 1], [0, -1]], EIGHT = [...FOUR, [1, 1], [1, -1], [-1, 1], [-1, -1]];
function spread(g, start, free, ways, stamp, out) {
  // Every square reached from `start` through free ones; edge = it reached the sheet's edge.
  const { nx, ny } = g, reached = [start];
  let edge = false;
  out[start] = stamp;
  for (let h = 0; h < reached.length; h++) {
    const k = reached[h], i = k % nx, j = (k - i) / nx;
    if (i === 0 || j === 0 || i === nx - 1 || j === ny - 1) edge = true;
    for (const [a, b] of ways) {
      const m = i + a, n = j + b;
      if (m < 0 || n < 0 || m >= nx || n >= ny) continue;
      const o = n * nx + m;
      if (out[o] !== stamp && free(o)) { out[o] = stamp; reached.push(o); }
    }
  }
  return { reached, edge };
}

function around(g, at, first, tight) {
  // The outline of a patch, along the edges of its squares, starting under its lowest one.
  const { nx } = g, on = (i, j) => i >= 0 && j >= 0 && i < nx && j < g.ny && at(j * nx + i);
  const i0 = first % nx, j0 = (first - i0) / nx, pts = [];
  let x = i0, y = j0, dx = 1, dy = 0;  // the patch is on the left hand
  do {
    pts.push([x, y]);
    x += dx; y += dy;
    // the squares ahead, to the left and to the right of the next step
    const cx = (s, t) => [x + Math.min(0, dx * s + t * -dy < 0 ? -1 : 0), y + Math.min(0, dy * s + t * dx < 0 ? -1 : 0)];
    const l = on(...cx(1, 1)), r = on(...cx(1, -1)), left = () => { [dx, dy] = [-dy, dx]; }, right = () => { [dx, dy] = [dy, -dx]; };
    if (tight) { if (!l) left(); else if (r) right(); } else if (r) right(); else if (!l) left();
  } while (x !== i0 || y !== j0 || dx !== 1 || dy !== 0);
  return pts;
}

const off = (p, a, b) => {
  const dx = b[0] - a[0], dy = b[1] - a[1], l = Math.hypot(dx, dy);
  return l ? Math.abs((p[0] - a[0]) * dy - (p[1] - a[1]) * dx) / l : Math.hypot(p[0] - a[0], p[1] - a[1]);
};
function thin(pts, slack) {
  // Fewer points, none further than `slack` from the line they leave.
  const keep = new Uint8Array(pts.length + 1), ring = [...pts, pts[0]];
  let far = 0;
  pts.forEach((p, i) => { if (Math.hypot(p[0] - pts[0][0], p[1] - pts[0][1]) > Math.hypot(pts[far][0] - pts[0][0], pts[far][1] - pts[0][1])) far = i; });
  keep[0] = keep[far] = 1;
  const todo = [[0, far], [far, pts.length]];
  while (todo.length) {
    const [a, b] = todo.pop();
    let worst = 0, at = -1;
    for (let i = a + 1; i < b; i++) { const d = off(ring[i], ring[a], ring[b]); if (d > worst) { worst = d; at = i; } }
    if (worst > slack) { keep[at] = 1; todo.push([a, at], [at, b]); }
  }
  return pts.filter((_, i) => keep[i]);
}

function tidy(pts, eps) {
  // Leaves out repeats, points in a straight line and spikes along a line that ends inside.
  let out = pts, was;
  do {
    was = out.length;
    out = out.filter((p, i) => { const q = out[(i + 1) % out.length]; return Math.hypot(p[0] - q[0], p[1] - q[1]) > eps; });
    for (let i = 0; i < out.length && out.length > 3; i++) {
      const a = out[(i + out.length - 1) % out.length], b = out[(i + 1) % out.length];
      if (off(out[i], a, b) <= eps || Math.hypot(a[0] - b[0], a[1] - b[1]) <= eps) { out.splice(i, 1); i = Math.max(-1, i - 2); }
    }
  } while (out.length < was && out.length > 3);
  return out;
}

const turned = (pts) => pts.reduce((t, p, i) => { const q = pts[(i + 1) % pts.length]; return t + p[0] * q[1] - q[0] * p[1]; }, 0) / 2;
export const size = (pts) => Math.abs(turned(pts));

function loose(pts, eps) {
  // Something inside that a single line ties to the wall (a diffuser on its duct line) is an
  // island too: the outline goes in along the line, round it and back to the same point.
  let main = pts;
  const cut = [];
  for (let again = true; again;) {
    again = false;
    for (let step = 3; step < main.length - 2 && !again; step++) {
      for (let i = 0; i + step < main.length; i++) {
        const a = main[i], b = main[i + step];
        if (Math.hypot(a[0] - b[0], a[1] - b[1]) > eps) continue;
        const one = main.slice(i, i + step), two = [...main.slice(0, i), ...main.slice(i + step)];
        if (turned(one) * turned(two) >= 0) continue;  // the same way round: a part of the room
        const [part, rest] = size(one) < size(two) ? [one, two] : [two, one];
        const isle = tidy(part, eps);
        if (isle.length > 2 && size(isle) > 16 * eps * eps) cut.push(isle);
        main = tidy(rest, eps); again = true;
        break;
      }
    }
  }
  return { main, cut };
}

export function fill({ box, pieces, seed, gap = 0, dark = null }) {
  // pieces: the drawing's lines and the person's boundary lines; dark: a scan's dark squares;
  // gap: openings up to this wide are closed. Gives { outline, islands } or { why }.
  const g = grid(box), { nx, ny, cell } = g, n = nx * ny, walls = dark ? Uint8Array.from(dark) : new Uint8Array(n);
  pieces.forEach((s) => draw(g, walls, s[0], s[1], s[2], s[3]));
  const lines = [...pieces];
  let start = Math.floor((seed[1] - g.y0) / cell) * nx + Math.floor((seed[0] - g.x0) / cell);
  if (seed[0] < box[0] || seed[1] < box[1] || seed[0] > box[2] || seed[1] > box[3]) return { why: "outside" };
  if (walls[start]) return { why: "line" };
  const seen = new Int32Array(n), r2 = (gap / 2 / cell) ** 2;
  let inside = null;
  if (gap > 0) {
    // A loose stroke shorter than the gap (a dash of a column line, a small symbol) is no wall.
    const firm = Uint8Array.from(walls);
    let stamp = 1;
    for (let k = 0; k < n; k++) {
      if (!walls[k] || seen[k]) continue;
      const { reached } = spread(g, k, (o) => walls[o] === 1, EIGHT, stamp, seen);
      stamp += 1;
      let a = nx, b = ny, c = 0, d = 0;
      reached.forEach((o) => { const i = o % nx, j = (o - i) / nx; a = Math.min(a, i); b = Math.min(b, j); c = Math.max(c, i); d = Math.max(d, j); });
      if (Math.hypot(c - a, d - b) * cell < gap) reached.forEach((o) => { firm[o] = 0; });
    }
    const room = apart(firm, nx, ny);
    // Start from the nearest place wide enough, then fill only where the opening's width fits.
    seen.fill(0);
    const near = spread(g, start, (o) => !firm[o], FOUR, 1, seen).reached.find((o) => room[o] > r2);
    if (near === undefined) return { why: "narrow" };
    const wide = new Int32Array(n), core = spread(g, near, (o) => room[o] > r2, FOUR, 1, wide);
    if (core.edge) return { why: "open" };
    const back = apart(wide, nx, ny);
    inside = new Uint8Array(n);
    for (let k = 0; k < n; k++) if (!firm[k] && back[k] <= r2) inside[k] = 1;
    // What is left over is a corner or recess (part of the room) unless the width fits in it
    // too: then it is the next room, and a straight line closes the opening between the two.
    seen.fill(0); stamp = 1;
    const doors = [];
    for (let k = 0; k < n; k++) {
      if (seen[k] || firm[k] || inside[k]) continue;
      const rest = spread(g, k, (o) => !firm[o] && !inside[o], FOUR, stamp, seen);
      stamp += 1;
      const touch = rest.reached.filter((o) => FOUR.some(([a, b]) => inside[o + a + b * nx] === 1));
      if (!touch.length) continue;
      if (!rest.edge && !rest.reached.some((o) => room[o] > r2)) { rest.reached.forEach((o) => { inside[o] = 2; }); continue; }
      const set = new Uint8Array(n), done = new Int32Array(n);
      touch.forEach((o) => { set[o] = 1; });
      touch.forEach((o) => { if (!done[o]) doors.push(spread(g, o, (q) => set[q] === 1, EIGHT, 1, done).reached); });
    }
    const middle = (o) => [g.x0 + (o % nx + 0.5) * cell, g.y0 + (Math.floor(o / nx) + 0.5) * cell], found = index(pieces);
    doors.forEach((door) => {
      const by = door.filter((o) => room[o] <= 4), ends = (by.length > 1 ? by : door).map(middle);
      let best = [ends[0], ends[0]], most = -1;
      const few = ends.length > 400 ? ends.filter((_, i) => i % Math.ceil(ends.length / 400) === 0) : ends;
      few.forEach((a) => few.forEach((b) => { const d = Math.hypot(a[0] - b[0], a[1] - b[1]); if (d > most) { most = d; best = [a, b]; } }));
      const [a, b] = best.map((p) => nearest(found, p[0], p[1], 6 * cell)?.p || p), l = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1;
      const past = [(b[0] - a[0]) / l * 2 * cell, (b[1] - a[1]) / l * 2 * cell];  // meets both sides
      draw(g, walls, a[0] - past[0], a[1] - past[1], b[0] + past[0], b[1] + past[1]);
      lines.push([...a, ...b, true, true]);
    });
    if (walls[start]) start = near;
  }
  seen.fill(0);
  const got = spread(g, start, (o) => !walls[o] && (!inside || inside[o] > 0), FOUR, 1, seen);
  if (got.edge) return { why: "open" };
  if (got.reached.length < 16) return { why: "small" };
  // Everything outside; what is then neither outside nor filled stands inside: an island.
  spread(g, 0, (o) => seen[o] === 0, EIGHT, 2, seen);
  const ix = index(lines), real = ([x, y]) => [g.x0 + x * cell, g.y0 + y * cell];
  const clean = (pts) => {
    const on = thin(pts, 1.2).map(real).map((p) => nearest(ix, p[0], p[1], 2.5 * cell)?.p || p);
    return on;
  };
  const islands = [];
  let stamp = 3;
  for (let k = 0; k < n; k++) {
    if (seen[k]) continue;
    const mine = stamp;
    const isle = spread(g, k, (o) => seen[o] === 0, EIGHT, mine, seen);
    stamp += 1;
    // A line that only pokes in, or a dash, encloses nothing and is not an island.
    if (!isle.reached.some((o) => EIGHT.every(([a, b]) => seen[o + a + b * nx] === mine))) continue;
    const pts = tidy(clean(around(g, (o) => seen[o] === mine, k, false)), cell / 4);
    if (pts.length > 2 && size(pts) > 4 * cell * cell) islands.push(pts);
  }
  const lowest = got.reached.reduce((a, b) => Math.min(a, b));
  const { main, cut } = loose(clean(around(g, (o) => seen[o] === 1, lowest, true)), cell / 4);
  const outline = tidy(main, cell / 4);
  islands.push(...cut.filter((pts) => size(pts) > 4 * cell * cell));
  if (outline.length < 3) return { why: "small" };
  return { outline, islands };
}
