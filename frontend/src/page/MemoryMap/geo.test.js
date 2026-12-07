import {
  projFlat, unprojFlat, projGlobe, unprojGlobe, greatCircle, kmBetween, routeKm,
  inCountry, inBorshchOcean, cluster, clipRingToGlobe,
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
});
