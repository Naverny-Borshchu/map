import {
  projFlat, unprojFlat, projGlobe, unprojGlobe, greatCircle, kmBetween, routeKm,
  inCountry, inBorshchOcean, cluster, clipRingToGlobe, oceanParallels, globeLabelPath, globeLabelTwoLines, flatLabelSpot, underControls,
} from './geo';

const FLAT = { lon0: 20, lat1: 54, k: Math.cos((48.5 * Math.PI) / 180), s: 60.6 };

describe('memory map geometry', () => {
  it('flat projection goes there and back', () => {
    const kyiv = [50.45, 30.52];
    const [lat, lng] = unprojFlat(FLAT, projFlat(FLAT, kyiv));
    expect(lat).toBeCloseTo(50.45, 6);
    expect(lng).toBeCloseTo(30.52, 6);
  });

  it('globe projection goes there and back for a point in front', () => {
    const rot = [-34, 58];
    const p = projGlobe(rot, 100, 200, 200, [49.9, -97.1]);
    expect(p[2]).toBeGreaterThan(0);
    const back = unprojGlobe(rot, 100, 200, 200, [p[0], p[1]]);
    expect(back[0]).toBeCloseTo(49.9, 4);
    expect(back[1]).toBeCloseTo(-97.1, 4);
  });

  it('a tap off the globe is nowhere', () => {
    expect(unprojGlobe([0, 0], 100, 200, 200, [399, 399])).toBeNull();
  });

  it('kilometres: Kyiv to Lviv is about 470 km', () => {
    expect(kmBetween([50.45, 30.52], [49.84, 24.03])).toBeGreaterThan(460);
    expect(kmBetween([50.45, 30.52], [49.84, 24.03])).toBeLessThan(480);
  });

  it('a borshch that stayed home travelled 0 km', () => {
    expect(routeKm({ from: [49.56, 34.08], to: null })).toBe(0);
    expect(routeKm({ from: [49.56, 34.08], to: [49.56, 34.08] })).toBe(0);
    expect(routeKm({ from: [49.56, 34.08], to: [43.65, -79.38] })).toBeGreaterThan(7000);
  });

  it('a great circle starts and ends at its points', () => {
    const line = greatCircle([48.81, 24.22], [49.9, -97.14], 10);
    expect(line).toHaveLength(11);
    expect(line[0][0]).toBeCloseTo(48.81, 6);
    expect(line[10][1]).toBeCloseTo(-97.14, 6);
  });

  it('the Borshch Ocean is where the russia shape is, Crimea stays land', () => {
    // a square «russia» from 40 to 60 east, 50 to 60 north
    const world = [{ id: 'RUS', r: [[400, 500, 600, 500, 600, 600, 400, 600]] }, { id: 'UKR', r: [[220, 440, 400, 440, 400, 520, 220, 520]] }];
    expect(inBorshchOcean(world, [55, 50])).toBe(true);
    expect(inBorshchOcean(world, [45, 34])).toBe(false);
    expect(inCountry(world, 'UKR', [45, 34])).toBe(true);
  });

  it('pins close together become one cluster', () => {
    const out = cluster([{ id: 1, x: 10, y: 10 }, { id: 2, x: 12, y: 14 }, { id: 3, x: 200, y: 200 }], 34);
    expect(out).toHaveLength(2);
    expect(out.find((c) => c.items.length === 2)).toBeTruthy();
  });

  it('a shape cut by the horizon follows the rim, never leaves the globe', () => {
    // a band of latitude 50..60 all round the world: half of it is behind
    const ring = [];
    for (let lng = -180; lng < 180; lng += 10) ring.push([50, lng]);
    for (let lng = 170; lng >= -180; lng -= 10) ring.push([60, lng]);
    const pts = clipRingToGlobe(ring, [0, 0], 100, 200, 200);
    expect(pts.length).toBeGreaterThan(10);
    pts.forEach(([x, y]) => expect(Math.hypot(x - 200, y - 200)).toBeLessThanOrEqual(100.001));
  });

  it('a shape wholly behind the globe is not drawn', () => {
    expect(clipRingToGlobe([[0, 170], [10, 175], [0, 179]], [0, 0], 100, 200, 200)).toEqual([]);
  });

  // how near a line through these points comes to a box [x0, y0, x1, y1] (0 inside it)
  const minToBox = (pts, [x0, y0, x1, y1]) => {
    let best = Infinity;
    pts.forEach((q, k) => {
      const p = k ? pts[k - 1] : q;
      for (let t = 0; t <= 1; t += 0.05) {
        const x = p[0] + (q[0] - p[0]) * t;
        const y = p[1] + (q[1] - p[1]) * t;
        best = Math.min(best, Math.hypot(Math.max(x0 - x, 0, x - x1), Math.max(y0 - y, 0, y - y1)));
      }
    });
    return best;
  };

  // a «russia» band from 30 to 120 east, 50 to 70 north, for the words of the ocean
  const OCEAN_WORLD = [{ id: 'RUS', r: [[300, 500, 1200, 500, 1200, 700, 300, 700]] }];

  it('on the globe the ocean words run along a parallel, left to right, inside the ocean', () => {
    const path = globeLabelPath(oceanParallels(OCEAN_WORLD), [60, 45], 200, 300, 300, 120);
    expect(path).not.toBeNull();
    expect(path.length).toBeGreaterThanOrEqual(120);
    const xs = path.points.map((q) => q[0]);
    expect(xs[0]).toBeLessThan(xs[xs.length - 1]);
  });

  it('on the globe a pin on the parallel moves the words to another one or away', () => {
    const parallels = oceanParallels(OCEAN_WORLD);
    const free = globeLabelPath(parallels, [60, 45], 200, 300, 300, 110);
    const mid = free.points[Math.floor(free.points.length / 2)];
    const pin = { x: mid[0], y: mid[1] };
    const moved = globeLabelPath(parallels, [60, 45], 200, 300, 300, 110, { marks: [pin] });
    expect(moved).not.toBeNull();
    // the words keep off the drawn pin (16 px wide, 21.5 px tall above its
    // point) all along, between the points of the parallel too
    expect(minToBox(moved.points, [pin.x - 8, pin.y - 21.5, pin.x + 8, pin.y])).toBeGreaterThanOrEqual(3);
  });

  it('on the globe a pin between two points of a parallel still moves the words', () => {
    const parallels = oceanParallels(OCEAN_WORLD);
    // a globe zoomed far in: the points of a parallel lie far apart
    const free = globeLabelPath(parallels, [60, 45], 3000, 500, 500, 200);
    expect(free).not.toBeNull();
    const k = Math.floor(free.points.length / 2);
    const [a, b] = [free.points[k], free.points[k + 1]];
    // a small bubble right between them, its middle on the line: both points
    // are farther from it than the bubble and the gap, only the segment meets it
    const bubble = { x: (a[0] + b[0]) / 2, y: (a[1] + b[1]) / 2, r: 6 };
    expect(Math.hypot(b[0] - a[0], b[1] - a[1]) / 2).toBeGreaterThan(bubble.r + 8 + 2);
    const moved = globeLabelPath(parallels, [60, 45], 3000, 500, 500, 200, { marks: [bubble] });
    expect(moved).not.toBeNull();
    expect(minToBox(moved.points, [bubble.x - 6, bubble.y - 6, bubble.x + 6, bubble.y + 6])).toBeGreaterThan(0);
  });

  it('on the globe no letter sticks out over the coast: the ocean must reach half a letter above and below', () => {
    // a strip of ocean 3 degrees tall, about 10 px on this globe
    const strip = [{ id: 'RUS', r: [[300, 600, 1200, 600, 1200, 630, 300, 630]] }];
    const parallels = oceanParallels(strip);
    // the middle line of the words alone fits in the strip
    expect(globeLabelPath(parallels, [60, 45], 200, 300, 300, 100)).not.toBeNull();
    // letters 12 px tall do not: no words rather than words over the land
    expect(globeLabelPath(parallels, [60, 45], 200, 300, 300, 100, { fs: 12 })).toBeNull();
    // letters 12 px tall in a band wide enough: every letter's top and bottom in the ocean
    const wide = oceanParallels(OCEAN_WORLD);
    const path = globeLabelPath(wide, [60, 45], 200, 300, 300, 100, { fs: 12 });
    expect(path).not.toBeNull();
    path.points.forEach(([x, y]) => {
      [-5.4, 5.4].forEach((d) => expect(inBorshchOcean(OCEAN_WORLD, unprojGlobe([60, 45], 200, 300, 300, [x, y + d]))).toBe(true));
    });
  });

  it('on the globe the words never go under the controls over the map', () => {
    const parallels = oceanParallels(OCEAN_WORLD);
    const size = { w: 600, h: 600 };
    [[60, 45], [80, 40], [40, 60], [100, 55]].forEach((rot) => {
      const path = globeLabelPath(parallels, rot, 290, 300, 300, 100, { size, pad: 8 });
      if (!path) return;
      path.points.forEach(([x, y]) => expect(underControls(x - 8, y - 8, x + 8, y + 8, size)).toBe(false));
    });
    // the view switch, the zoom buttons, the legend, the big button and the edges
    expect(underControls(20, 20, 40, 40, size)).toBe(true);
    expect(underControls(560, 60, 580, 80, size)).toBe(true);
    expect(underControls(20, 480, 60, 500, size)).toBe(true);
    expect(underControls(290, 560, 310, 580, size)).toBe(true);
    expect(underControls(300, 2, 320, 20, size)).toBe(true);
    expect(underControls(280, 280, 320, 300, size)).toBe(false);
  });

  it('on the flat map the words never stand over a pin', () => {
    const toScreen = ([lat, lng]) => [(lng - 20) * 10, (80 - lat) * 10];
    const fromScreen = (x, y) => [80 - y / 10, x / 10 + 20];
    const size = { w: 1200, h: 800 };
    const wholeInOcean = ([x, y]) => [[x - 65, y - 15], [x + 65, y - 15], [x - 65, y + 5], [x + 65, y + 5]]
      .every(([sx, sy]) => inBorshchOcean(OCEAN_WORLD, fromScreen(sx, sy)));
    const spot = flatLabelSpot([[60, 70]], toScreen, fromScreen, OCEAN_WORLD, size, 130, 15);
    expect(spot).toEqual([500, 200]);
    // a pin there: the words go elsewhere in the ocean, never over it
    const pin = { x: 500, y: 205 };
    const moved = flatLabelSpot([[60, 70]], toScreen, fromScreen, OCEAN_WORLD, size, 130, 15, [pin]);
    expect(moved).not.toEqual([500, 200]);
    expect(Math.abs(moved[0] - pin.x) > 75 || Math.abs(moved[1] - pin.y) > 30).toBe(true);
    expect(wholeInOcean(moved)).toBe(true);
    // a place on land is skipped: the words end up wholly in the ocean
    expect(wholeInOcean(flatLabelSpot([[51, 31]], toScreen, fromScreen, OCEAN_WORLD, size, 130, 15))).toBe(true);
    // no ocean on the screen: no words
    const land = [{ id: 'RUS', r: [[1700, 100, 1790, 100, 1790, 200, 1700, 200]] }];
    expect(flatLabelSpot([[60, 70]], toScreen, fromScreen, land, size, 130, 15)).toBeNull();
  });

  it('on the globe the words never climb the rim: every stretch stays near level', () => {
    const parallels = oceanParallels(OCEAN_WORLD);
    // the band seen from the side, near the rim: the parallels run steep there
    [[60, 45], [-20, 50], [-60, 30], [-100, 20]].forEach((rot) => {
      const path = globeLabelPath(parallels, rot, 200, 300, 300, 80);
      if (!path) return;
      expect(path.tilt).toBeLessThanOrEqual(35);
      path.points.forEach((q, k) => {
        if (!k) return;
        const [x0, y0] = path.points[k - 1];
        expect(q[0]).toBeGreaterThan(x0); // left to right all the way, never back
        expect(Math.abs(q[1] - y0)).toBeLessThanOrEqual((q[0] - x0) * Math.tan((35 * Math.PI) / 180) + 1e-9);
      });
    });
    // with no level stretch allowed at all there are no words rather than climbing ones
    expect(globeLabelPath(parallels, [-100, 20], 200, 300, 300, 80, { maxTilt: 0 })).toBeNull();
  });

  it('where the band is too narrow for one line the words stack in two, the second under the first', () => {
    // a band 30 degrees wide, from 50 to 80 east
    const narrow = [{ id: 'RUS', r: [[500, 500, 800, 500, 800, 700, 500, 700]] }];
    const parallels = oceanParallels(narrow);
    const rot = [65, 55];
    const R = 400;
    const fs = 12;
    // one line of 150 px does not fit here; two of 90 and 55 do
    expect(globeLabelPath(parallels, rot, R, 450, 450, 150, { maxTilt: 45 })).toBeNull();
    const two = globeLabelTwoLines(parallels, rot, R, 450, 450, [90, 55], fs, { maxTilt: 45 });
    expect(two).not.toBeNull();
    const [first, second] = two.lines;
    const length = (pts) => pts.reduce((sum, q, k) => (k ? sum + Math.hypot(q[0] - pts[k - 1][0], q[1] - pts[k - 1][1]) : 0), 0);
    expect(length(first)).toBeGreaterThanOrEqual(90);
    expect(length(second)).toBeGreaterThanOrEqual(55);
    [first, second].forEach((pts) => pts.forEach((q, k) => { if (k) expect(q[0]).toBeGreaterThan(pts[k - 1][0]); }));
    // the second line lies under the first, a line of letters apart, not on top of it
    const middle = (pts) => pts[Math.floor(pts.length / 2)];
    const [m1, m2] = [middle(first), middle(second)];
    expect(m2[1]).toBeGreaterThan(m1[1]);
    expect(Math.hypot(m2[0] - m1[0], m2[1] - m1[1])).toBeGreaterThanOrEqual(1.2 * fs);
    // and both in the ocean
    [first, second].forEach((pts) => pts.forEach(([x, y]) => {
      expect(inBorshchOcean(narrow, unprojGlobe(rot, R, 450, 450, [x, y]))).toBe(true);
    }));
  });
});
