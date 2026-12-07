# Builds frontend/public/memory/geo.json (the shapes of the memory map) from Natural Earth 10m admin 0, Ukraine point of view
# (public domain; Crimea is Ukraine: Simferopol, Sevastopol and Donetsk were checked to fall inside UKR).
#   ua:    flat paths (equirectangular at 48.5°N, 1000 units wide) of Ukraine and its neighbours, fine.
#   world: lon/lat rings (x10, integers) of the countries round the North Atlantic, coarse, for an orthographic globe.
# Usage: python3 frontend/scripts/memory-geo.py <path of ne_10m_admin_0_countries_ukr.geojson>
# (https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_10m_admin_0_countries_ukr.geojson;
#  the default NE file draws Crimea as russia: never use it here)
import json, math, sys, os
d = json.load(open(sys.argv[1]))
OUT = os.path.join(os.path.dirname(__file__), '..', 'public', 'memory', 'geo.json')

def clip(ring, box):
    x0, y0, x1, y1 = box
    def cl(pts, inside, inter):
        out = []
        for i in range(len(pts)):
            a, b = pts[i-1], pts[i]
            if inside(b):
                if not inside(a): out.append(inter(a, b))
                out.append(b)
            elif inside(a): out.append(inter(a, b))
        return out
    ix = lambda x: (lambda a, b: (x, a[1] + (b[1]-a[1])*(x-a[0])/(b[0]-a[0])))
    iy = lambda y: (lambda a, b: (a[0] + (b[0]-a[0])*(y-a[1])/(b[1]-a[1]), y))
    pts = [tuple(p) for p in ring]
    for ins, it in ((lambda p: p[0] >= x0, ix(x0)), (lambda p: p[0] <= x1, ix(x1)),
                    (lambda p: p[1] >= y0, iy(y0)), (lambda p: p[1] <= y1, iy(y1))):
        if not pts: break
        pts = cl(pts, ins, it)
    return pts

def dp(pts, tol):
    if len(pts) < 3: return pts
    keep = [False]*len(pts); keep[0] = keep[-1] = True
    st = [(0, len(pts)-1)]
    while st:
        a, b = st.pop(); ax, ay = pts[a]; bx, by = pts[b]
        dx, dy = bx-ax, by-ay; L = math.hypot(dx, dy)
        best, bi = -1, -1
        for i in range(a+1, b):
            px, py = pts[i]
            dist = abs(dy*px - dx*py + bx*ay - by*ax)/L if L else math.hypot(px-ax, py-ay)
            if dist > best: best, bi = dist, i
        if best > tol: keep[bi] = True; st += [(a, bi), (bi, b)]
    return [p for p, kk in zip(pts, keep) if kk]

def area(r): return abs(sum(r[i][0]*r[i-1][1]-r[i-1][0]*r[i][1] for i in range(len(r))))/2

def rings(f):
    g = f['geometry']; polys = g['coordinates'] if g['type'] == 'MultiPolygon' else [g['coordinates']]
    return [p[0] for p in polys]

# flat view of Ukraine
# wide enough that a tall phone screen still has land, not empty sea, above Ukraine
LON0, LON1, LAT0, LAT1 = 12.0, 50.0, 34.0, 60.0
k = math.cos(math.radians(48.5)); s = 1000.0/((LON1-LON0)*k); H = (LAT1-LAT0)*s
P = lambda lon, lat: ((lon-LON0)*k*s, (LAT1-lat)*s)
ua = []
for f in d['features']:
    a3 = f['properties']['ADM0_A3']; path = []
    for ring in rings(f):
        r = clip(ring, (LON0-1, LAT0-1, LON1+1, LAT1+1))
        if len(r) < 4 or area(r) < 0.01: continue
        r = dp(r + [r[0]], 0.02)[:-1]
        if len(r) >= 3: path.append('M' + 'L'.join('%.1f %.1f' % P(x, y) for x, y in r) + 'Z')
    if path: ua.append({'id': a3, 'd': ''.join(path)})

# globe rings
world = []
for f in d['features']:
    a3 = f['properties']['ADM0_A3']; rr = []
    for ring in rings(f):
        r = clip(ring, (-170, -45, 180, 84))  # the whole of the globe a person can turn to
        if len(r) < 4 or area(r) < (0.05 if a3 == 'UKR' else 1.5): continue
        r = dp(r + [r[0]], 0.12 if a3 == 'UKR' else 0.4)[:-1]
        if len(r) < 3: continue
        flat = []
        for x, y in r: flat += [round(x*10), round(y*10)]
        rr.append(flat)
    if rr: world.append({'id': a3, 'r': rr})

geo = {'source': 'Natural Earth 10m admin 0, Ukraine point of view (public domain), simplified by frontend/scripts/memory-geo.py',
       'ua': {'lon0': LON0, 'lat1': LAT1, 'k': round(k, 6), 's': round(s, 6), 'w': 1000, 'h': round(H, 1), 'countries': ua},
       'world': world}
json.dump(geo, open(OUT, 'w'), ensure_ascii=False, separators=(',', ':'))
print('ua', round(H, 1), len(ua), 'world', len(world), sum(len(x) for c in world for x in c['r'])//2, 'points', os.path.getsize(OUT), 'bytes')
