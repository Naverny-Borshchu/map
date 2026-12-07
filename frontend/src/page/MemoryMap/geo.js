/**
 * Maths of the memory map, with no React in it so it is easy to test.
 *
 * Two views over one set of points:
 *  - «Україна»: a flat equirectangular map (geo.ua: paths already projected to a
 *    1000-wide board, lon0/lat1/k/s say how). Pan and zoom move the viewBox.
 *  - «Світ»: an orthographic globe drawn from lon/lat rings (geo.world, ×10
 *    integers). Dragging turns it.
 *
 * The data is Natural Earth from Ukraine's point of view: Crimea and Donbas are
 * Ukraine. The shapes of russia are not drawn as land at all: the map shows the
 * Borshch Ocean there (RUSSIA_ID).
 */

export const RUSSIA_ID = 'RUS';
const R_EARTH = 6371;
const rad = (d) => (d * Math.PI) / 180;
const deg = (r) => (r * 180) / Math.PI;

/** Flat view: [lat, lng] -> [x, y] on the board. */
export const projFlat = (g, [lat, lng]) => [(lng - g.lon0) * g.k * g.s, (g.lat1 - lat) * g.s];

/** Flat view: [x, y] on the board -> [lat, lng]. */
export const unprojFlat = (g, [x, y]) => [g.lat1 - y / g.s, x / (g.k * g.s) + g.lon0];

/**
 * Globe: [lat, lng] -> [x, y, visible]. rot = [lng0, lat0] is the point at the
 * centre. A point behind the globe is pulled to the rim (visible = cos c < 0),
 * which is how a country that crosses the horizon keeps a closed outline.
 */
export const projGlobe = (rot, R, cx, cy, [lat, lng]) => {
  const l0 = rad(rot[0]);
  const p0 = rad(rot[1]);
  const la = rad(lat);
  const lo = rad(lng);
  const cosc = Math.sin(p0) * Math.sin(la) + Math.cos(p0) * Math.cos(la) * Math.cos(lo - l0);
  let x = Math.cos(la) * Math.sin(lo - l0);
  let y = Math.cos(p0) * Math.sin(la) - Math.sin(p0) * Math.cos(la) * Math.cos(lo - l0);
  if (cosc < 0) {
    const n = Math.hypot(x, y) || 1;
    x /= n;
    y /= n;
  }
  return [cx + R * x, cy - R * y, cosc];
};

/** Globe: [x, y] on screen -> [lat, lng], or null off the globe. */
export const unprojGlobe = (rot, R, cx, cy, [sx, sy]) => {
  const x = (sx - cx) / R;
  const y = (cy - sy) / R;
  const rho = Math.hypot(x, y);
  if (rho > 1) return null;
  const c = Math.asin(rho);
  const l0 = rad(rot[0]);
  const p0 = rad(rot[1]);
  if (rho === 0) return [rot[1], rot[0]];
  const lat = Math.asin(Math.cos(c) * Math.sin(p0) + (y * Math.sin(c) * Math.cos(p0)) / rho);
  const lng = l0 + Math.atan2(x * Math.sin(c), rho * Math.cos(c) * Math.cos(p0) - y * Math.sin(c) * Math.sin(p0));
  return [deg(lat), ((deg(lng) + 540) % 360) - 180];
};

/**
 * One ring of a country on the globe, cut by the horizon. Pulling the hidden
 * points to the rim (as projGlobe does) is fine for a point, but a filled shape
 * made that way smears over the visible side: a piece of Asia painted over the
 * Borshch Ocean. Here, where the ring goes behind the globe, its edge follows
 * the rim from where it left to where it came back (the shorter way round).
 * ll: [[lat, lng], ...] -> [[x, y], ...] on the screen, or [] when all of it is behind.
 */
export const clipRingToGlobe = (ll, rot, R, cx, cy) => {
  const n = ll.length;
  if (!n) return [];
  const pr = ll.map((p) => projGlobe(rot, R, cx, cy, p));
  const start = pr.findIndex((p) => p[2] > 0);
  if (start < 0) return [];
  const angle = (x, y) => Math.atan2(y - cy, x - cx);
  const onRim = (a) => [cx + R * Math.cos(a), cy + R * Math.sin(a)];
  // where the segment a -> b crosses the horizon, on the rim
  const cross = (i, j) => {
    const c1 = pr[i][2];
    const c2 = pr[j][2];
    const t = c1 / (c1 - c2);
    const p = [ll[i][0] + (ll[j][0] - ll[i][0]) * t, ll[i][1] + (ll[j][1] - ll[i][1]) * t];
    const q = projGlobe(rot, R, cx, cy, p);
    return angle(q[0], q[1]);
  };
  const out = [];
  let exitAt = null;
  for (let k = 0; k < n; k += 1) {
    const i = (start + k) % n;
    const j = (start + k + 1) % n;
    const front = pr[i][2] > 0;
    if (front) out.push([pr[i][0], pr[i][1]]);
    const nextFront = pr[j][2] > 0;
    if (front && !nextFront) {
      exitAt = cross(i, j);
      out.push(onRim(exitAt));
    } else if (!front && nextFront) {
      const enterAt = cross(i, j);
      let d = enterAt - (exitAt == null ? enterAt : exitAt);
      while (d > Math.PI) d -= 2 * Math.PI;
      while (d < -Math.PI) d += 2 * Math.PI;
      const steps = Math.max(1, Math.ceil(Math.abs(d) / 0.08));
      for (let s = 1; s <= steps; s += 1) out.push(onRim((exitAt == null ? enterAt : exitAt) + (d * s) / steps));
      exitAt = null;
    }
  }
  return out;
};

/** Points along the great circle from a to b ([lat, lng] each), n steps. */
export const greatCircle = (a, b, n = 32) => {
  const v = ([lat, lng]) => [Math.cos(rad(lat)) * Math.cos(rad(lng)), Math.cos(rad(lat)) * Math.sin(rad(lng)), Math.sin(rad(lat))];
  const v1 = v(a);
  const v2 = v(b);
  const dot = Math.min(1, Math.max(-1, v1[0] * v2[0] + v1[1] * v2[1] + v1[2] * v2[2]));
  const om = Math.acos(dot);
  const out = [];
  for (let i = 0; i <= n; i += 1) {
    const t = i / n;
    const s1 = om ? Math.sin((1 - t) * om) / Math.sin(om) : 1 - t;
    const s2 = om ? Math.sin(t * om) / Math.sin(om) : t;
    const p = [s1 * v1[0] + s2 * v2[0], s1 * v1[1] + s2 * v2[1], s1 * v1[2] + s2 * v2[2]];
    out.push([deg(Math.atan2(p[2], Math.hypot(p[0], p[1]))), deg(Math.atan2(p[1], p[0]))]);
  }
  return out;
};

/** Kilometres between two [lat, lng] points along the Earth. */
export const kmBetween = (a, b) => {
  const h = Math.sin(rad(b[0] - a[0]) / 2) ** 2
    + Math.cos(rad(a[0])) * Math.cos(rad(b[0])) * Math.sin(rad(b[1] - a[1]) / 2) ** 2;
  return 2 * R_EARTH * Math.asin(Math.sqrt(h));
};

/** The way a family's borshch travelled, rounded to tens of km; 0 when it stayed. */
export const routeKm = (pin) => {
  if (!pin || pin.to == null) return 0;
  const km = kmBetween(pin.from, pin.to);
  return km < 5 ? 0 : Math.round(km / 10) * 10;
};

/** Ray casting over a ring of [lng, lat] pairs. */
const inRing = (lng, lat, ring) => {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i, i += 1) {
    const [xi, yi] = ring[i];
    const [xj, yj] = ring[j];
    if ((yi > lat) !== (yj > lat) && lng < ((xj - xi) * (lat - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
};

/** geo.world keeps rings as flat ×10 integers: [lng*10, lat*10, ...]. */
export const ringPairs = (flat) => {
  const out = [];
  for (let i = 0; i + 1 < flat.length; i += 2) out.push([flat[i] / 10, flat[i + 1] / 10]);
  return out;
};

/** Is [lat, lng] inside the shapes of one country of geo.world (by its ISO id)? */
export const inCountry = (world, id, [lat, lng]) => {
  const c = (world || []).find((x) => x.id === id);
  if (!c) return false;
  return c.r.some((flat) => inRing(lng, lat, ringPairs(flat)));
};

/** Where the Borshch Ocean is: a tap there places no pin. */
export const inBorshchOcean = (world, ll) => inCountry(world, RUSSIA_ID, ll);

// --- the words «Борщевий океан»

/** Parallels the globe words may run along: every degree across the old russian shapes, south to north. */
export const OCEAN_PARALLELS = Array.from({ length: 23 }, (_, k) => 48 + k);
const OCEAN_LNG = { from: 20, to: 190, step: 2 };

/**
 * Which points of each parallel lie in the ocean. This does not depend on the
 * turn of the globe, so it is worked out once per map.
 * -> [{ lat, points: [{ ll, wet }, ...] }, ...] (the same longitudes on every line)
 */
export const oceanParallels = (world, lats = OCEAN_PARALLELS) => lats.map((lat) => {
  const points = [];
  for (let lng = OCEAN_LNG.from; lng <= OCEAN_LNG.to; lng += OCEAN_LNG.step) {
    const ll = [lat, lng > 180 ? lng - 360 : lng];
    points.push({ ll, wet: inBorshchOcean(world, ll) });
  }
  return { lat, points };
});

/**
 * What lies over the map: the view switch (top left), the zoom buttons (top
 * right), the legend of four lines (bottom left) and the big button (bottom middle). Words of
 * the ocean never go under them. (x0, y0)-(x1, y1) is a box on the screen.
 */
export const underControls = (x0, y0, x1, y1, size) => {
  const hits = ([a0, b0, a1, b1]) => x1 > a0 && x0 < a1 && y1 > b0 && y0 < b1;
  return [
    [0, 0, 168, 60],
    [size.w - 60, 0, size.w, 104],
    [0, size.h - 176, 184, size.h - 78],
    [size.w / 2 - 140, size.h - 84, size.w / 2 + 140, size.h],
  ].some(hits) || x0 < 8 || y0 < 8 || x1 > size.w - 8 || y1 > size.h - 8;
};

/**
 * The marks on the map as circles: a group is its bubble ({ x, y, r }); a pin
 * ({ x, y, pin: its scale, 1 by default }) is drawn up from its point, a head
 * 16 px wide over a narrow tip 21.5 px tall, so two circles cover it.
 */
export const markCircles = (marks) => marks.flatMap((m) => {
  if (m.r) return [{ x: m.x, y: m.y, r: m.r }];
  const s = m.pin || 1;
  return [{ x: m.x, y: m.y - 13.5 * s, r: 8 * s }, { x: m.x, y: m.y - 5 * s, r: 5 * s }];
});

/** How near a segment (a)-(b) comes to the point (q). */
const segmentDistance = (a, b, q) => {
  const dx = b[0] - a[0];
  const dy = b[1] - a[1];
  const len2 = dx * dx + dy * dy;
  const t = len2 ? Math.max(0, Math.min(1, ((q[0] - a[0]) * dx + (q[1] - a[1]) * dy) / len2)) : 0;
  return Math.hypot(a[0] + t * dx - q[0], a[1] + t * dy - q[1]);
};

/** Does a line of words along these points keep `clear` px off every mark? Checked along the segments, not only at the points. */
const clearOfMarks = (pts, circles, clear) => circles.every((c) => pts.every((q, k) => (
  k ? segmentDistance(pts[k - 1], q, [c.x, c.y]) >= c.r + clear : Math.hypot(q[0] - c.x, q[1] - c.y) >= c.r + clear
)));

/**
 * A point of a parallel where words may go: in the ocean, facing the reader
 * enough, off the controls and the marks, and with the ocean above and below
 * it for half a letter (fs), so no letter sticks out over a ragged coast: the
 * parallels a degree apart on either side stand in for «above» and «below».
 * -> (line index, point index) -> [x, y, cos c] or null
 */
const usablePoint = (lines, rot, R, cx, cy, { size = null, pad = 8, fs = 0, cache = null }, circles, clear) => {
  // one turn of the globe, many sizes and slopes tried: each point is projected once
  const proj = cache ? (cache.proj = cache.proj || new Map()) : null;
  const project = (li, i) => {
    if (!proj) return projGlobe(rot, R, cx, cy, lines[li].points[i].ll);
    const key = li * 4096 + i;
    let p = proj.get(key);
    if (!p) { p = projGlobe(rot, R, cx, cy, lines[li].points[i].ll); proj.set(key, p); }
    return p;
  };
  return (li, i) => usableAt(lines, li, i, project, size, pad, fs, circles, clear);
};

const usableAt = (lines, li, i, project, size, pad, fs, circles, clear) => {
  const { wet } = lines[li].points[i];
  if (!wet) return null;
  const p = project(li, i);
  if (p[2] <= 0.25) return null;
  if (size && underControls(p[0] - pad, p[1] - pad, p[0] + pad, p[1] + pad, size)) return null;
  if (circles.some((c) => Math.hypot(p[0] - c.x, p[1] - c.y) < c.r + clear)) return null;
  if (fs > 0) {
    const q = project(lines[li + 1] ? li + 1 : li - 1, i);
    const perDegree = Math.max(0.5, Math.hypot(q[0] - p[0], q[1] - p[1]));
    const k = Math.min(4, Math.ceil((0.45 * fs) / perDegree));
    for (let d = 1; d <= k; d += 1) {
      const up = lines[li + d];
      const down = lines[li - d];
      if (!up || !down || !up.points[i].wet || !down.points[i].wet) return null;
    }
  }
  return p;
};

/** Points left to right, how steep their steepest step is (a step back to the left is over 90), how much they bend. */
const shapeOf = (raw) => {
  const pts = raw[0][0] > raw[raw.length - 1][0] ? raw.slice().reverse() : raw;
  let tilt = 0;
  let turn = 0;
  let facing = 0;
  let prev = null;
  pts.forEach((q, k) => {
    facing += q[2] / pts.length;
    if (!k) return;
    const angle = (Math.atan2(q[1] - pts[k - 1][1], q[0] - pts[k - 1][0]) * 180) / Math.PI;
    tilt = Math.max(tilt, Math.abs(angle));
    if (prev !== null) turn += Math.abs(angle - prev);
    prev = angle;
  });
  return { points: pts.map((q) => [q[0], q[1]]), tilt, score: tilt + 0.3 * turn + 20 * (1 - facing) };
};

const lengthOf = (pts) => pts.reduce((sum, q, k) => (k ? sum + Math.hypot(q[0] - pts[k - 1][0], q[1] - pts[k - 1][1]) : 0), 0);

/**
 * Every stretch of a parallel in sight that is long enough for the words,
 * reads left to right all the way, stays clear of pins and controls and is
 * never steeper than maxTilt. -> [{ line, mid, midPoint, points, length, tilt, score }]
 */
const labelStretches = (lines, rot, R, cx, cy, need, opts) => {
  const { maxTilt = 35, clear = 8, cache = null } = opts;
  // the same words tried at a gentler slope first and a steeper one next: the
  // stretches are found once for all slopes and only filtered by it
  const key = cache && `${need}|${clear}|${opts.pad}|${opts.fs}`;
  if (cache) {
    cache.stretches = cache.stretches || new Map();
    if (!cache.stretches.has(key)) cache.stretches.set(key, findStretches(lines, rot, R, cx, cy, need, { ...opts, maxTilt: 89 }));
    return cache.stretches.get(key).filter((st) => st.tilt <= maxTilt);
  }
  return findStretches(lines, rot, R, cx, cy, need, opts);
};

const findStretches = (lines, rot, R, cx, cy, need, opts) => {
  const { maxTilt = 35, marks = [], clear = 8 } = opts;
  const circles = markCircles(marks);
  const usable = usablePoint(lines, rot, R, cx, cy, opts, circles, clear);
  const out = [];
  lines.forEach((line, li) => {
    const consider = (run) => {
      let hi = 0;
      let len = 0;
      for (let lo = 0; lo < run.length - 1; lo += 1) {
        if (hi < lo) { hi = lo; len = 0; }
        while (len < need && hi < run.length - 1) {
          len += Math.hypot(run[hi + 1].p[0] - run[hi].p[0], run[hi + 1].p[1] - run[hi].p[1]);
          hi += 1;
        }
        if (len < need) return;
        const shape = shapeOf(run.slice(lo, hi + 1).map((r) => r.p));
        // between two points of a parallel a pin can still sit: the segments are checked too
        if (shape.tilt <= maxTilt && clearOfMarks(shape.points, circles, clear)) {
          const m = run[Math.round((lo + hi) / 2)];
          out.push({ line: li, mid: m.i, midPoint: m.p, length: len, ...shape });
        }
        len -= Math.hypot(run[lo + 1].p[0] - run[lo].p[0], run[lo + 1].p[1] - run[lo].p[1]);
      }
    };
    let run = [];
    line.points.forEach((pt, i) => {
      const p = usable(li, i);
      if (p) run.push({ p, i });
      else {
        if (run.length >= 3) consider(run);
        run = [];
      }
    });
    if (run.length >= 3) consider(run);
  });
  return out;
};

/**
 * On the globe the words run along a parallel through the ocean, so they bend
 * with the sphere and lie on the shape instead of facing the reader. Near the
 * rim a parallel turns steep: the words would climb it, so of all the stretches
 * labelStretches allows the most level one wins (a little help to the part
 * facing the reader and to a gentle bend).
 * opts: { marks (see markCircles), clear: px between the words' middle line and
 * a mark, maxTilt, size: of the map, for the controls, pad: px around a point,
 * fs: the size of the letters, for the ocean above and below them, cache: an
 * object kept for one turn of the globe, to try many sizes and slopes cheaply }
 * -> { points: [[x, y], ...] left to right, length, tilt (degrees) } or null.
 */
export const globeLabelPath = (lines, rot, R, cx, cy, need, opts = {}) => {
  const all = labelStretches(lines, rot, R, cx, cy, need, opts);
  if (!all.length) return null;
  const best = all.reduce((a, b) => (b.score < a.score ? b : a));
  return { points: best.points, length: best.length, tilt: best.tilt };
};

/**
 * The same words in two lines, the way an atlas names a sea that is too narrow
 * for them: the first line along one parallel, the second along a parallel
 * just below it on the screen, centred under the first. For a phone's small
 * globe, where russia shows as a narrow band. needs: [first, second] in px,
 * fs: the size of the letters (the gap between the lines follows it).
 * -> { lines: [points, points], tilt } or null.
 */
export const globeLabelTwoLines = (lines, rot, R, cx, cy, needs, fs, opts = {}) => {
  const { maxTilt = 35, marks = [], clear = 8 } = opts;
  const circles = markCircles(marks);
  const usable = usablePoint(lines, rot, R, cx, cy, opts, circles, clear);
  const firsts = labelStretches(lines, rot, R, cx, cy, needs[0], opts).sort((a, b) => a.score - b.score).slice(0, 40);
  for (const first of firsts) {
    // the way the first line runs at its middle, and the way «under it» is
    const fp = first.points;
    let near = 0;
    fp.forEach((q, k) => {
      if (Math.hypot(q[0] - first.midPoint[0], q[1] - first.midPoint[1]) < Math.hypot(fp[near][0] - first.midPoint[0], fp[near][1] - first.midPoint[1])) near = k;
    });
    const a0 = fp[Math.max(0, near - 1)];
    const a1 = fp[Math.min(fp.length - 1, near + 1)];
    const dl = Math.hypot(a1[0] - a0[0], a1[1] - a0[1]) || 1;
    const along = [(a1[0] - a0[0]) / dl, (a1[1] - a0[1]) / dl];
    const under = [-along[1], along[0]];
    for (const dir of [-1, 1]) {
      for (let k = 1; k <= 8; k += 1) {
        const li = first.line + dir * k;
        const line = lines[li];
        if (!line) break;
        const centre = usable(li, first.mid);
        if (!centre) break;
        const dx = centre[0] - first.midPoint[0];
        const dy = centre[1] - first.midPoint[1];
        const gap = dx * under[0] + dy * under[1];
        // the second line goes under the first: on this side the parallels lie above it
        if (gap <= 0) break;
        if (gap < 1.2 * fs) continue; // too close yet: one more degree
        // too far apart, or slid along so far that the lines no longer stack
        if (gap > 1.9 * fs || Math.abs(dx * along[0] + dy * along[1]) > needs[0] * 0.3) break;
        // grow the second line evenly around the same longitude
        let lo = first.mid;
        let hi = first.mid;
        let pts = [centre];
        let ok = true;
        while (ok && lengthOf(pts) < needs[1]) {
          const left = lo > 0 ? usable(li, lo - 1) : null;
          const right = hi < line.points.length - 1 ? usable(li, hi + 1) : null;
          if (!left || !right) ok = false;
          else { lo -= 1; hi += 1; pts = [left, ...pts, right]; }
        }
        if (ok) {
          const second = shapeOf(pts);
          if (second.tilt <= maxTilt && clearOfMarks(second.points, circles, clear)) return { lines: [first.points, second.points], tilt: Math.max(first.tilt, second.tilt) };
        }
        break;
      }
    }
  }
  return null;
};

/**
 * On the flat map the words stand where the whole of them is in the ocean,
 * clear of the controls and of every pin. -> [x, y] of the middle of the
 * baseline, or null (no room: better no words than words over a pin).
 */
export const flatLabelSpot = (candidates, toScreen, fromScreen, world, size, w, h, marks = [], clear = 10) => {
  // the chosen places first, then a coarse grid of the screen, so the words find
  // the ocean on a zoomed or panned map too
  const tries = candidates.map(toScreen).filter(Boolean);
  for (let gy = 90; gy < size.h - 100; gy += 18) {
    for (let gx = w / 2 + 10; gx < size.w - w / 2 - 10; gx += 20) tries.push([gx, gy]);
  }
  for (const q of tries) {
    const centre = fromScreen(q[0], q[1] - h / 3);
    if (centre && inBorshchOcean(world, centre)) {
      const [x, y] = q;
      const x0 = x - w / 2;
      const x1 = x + w / 2;
      const y0 = y - h;
      const y1 = y + h * 0.3;
      // on the screen, below the view switch, above the legend and the button, and not under the zoom buttons
      const inside = y0 > 60 && y1 < size.h - 96 && !underControls(x0, y0, x1, y1, size);
      const wet = inside && [[x0, y0], [x1, y0], [x0, y1], [x1, y1], [x, y0], [x, y1], [x0, (y0 + y1) / 2], [x1, (y0 + y1) / 2]]
        .every(([sx, sy]) => { const l = fromScreen(sx, sy); return l && inBorshchOcean(world, l); });
      // a pin is drawn up from its point, about 22 px
      const free = wet && !marks.some((m) => m.x > x0 - clear && m.x < x1 + clear && m.y > y0 - clear && m.y - 22 < y1 + clear);
      if (free) return [x, y];
    }
  }
  return null;
};

/**
 * Pins close on the screen become one round mark with a number. Grid
 * clustering: cheap, stable while panning, good enough for a few thousand pins.
 * points: [{ id, x, y, ... }] in screen pixels -> [{ x, y, items }].
 */
export const cluster = (points, cell = 34) => {
  const cells = new Map();
  points.forEach((p) => {
    const key = `${Math.floor(p.x / cell)}:${Math.floor(p.y / cell)}`;
    if (!cells.has(key)) cells.set(key, []);
    cells.get(key).push(p);
  });
  return [...cells.values()].map((items) => ({
    x: items.reduce((s, p) => s + p.x, 0) / items.length,
    y: items.reduce((s, p) => s + p.y, 0) / items.length,
    items,
  }));
};
