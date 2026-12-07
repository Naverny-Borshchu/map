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
