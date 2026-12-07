import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  RUSSIA_ID, projFlat, unprojFlat, projGlobe, unprojGlobe, greatCircle, cluster, inBorshchOcean, clipRingToGlobe,
} from './geo';
import style from './MemoryMap.module.scss';

/**
 * The map of the memory page, drawn as SVG from our own shapes (no Google Maps:
 * a map of family stories needs no streets, and only our own drawing can put
 * the Borshch Ocean where russia is).
 *
 * view 'ua': flat Ukraine, pan by dragging, zoom with the buttons or the wheel.
 * view 'world': a globe that turns when dragged.
 * A short tap (not a drag) on a pin selects it; in picking mode a tap anywhere
 * on land reports its [lat, lng] through onPick.
 */

const KIND_COLOR = {
  memory: '#FC7536',
  mine: '#DC143C',
  history: '#860130',
  legend: '#B8860B',
  news: '#5A3D86',
};
const TOWNS = [
  ['Київ', 'Kyiv', 50.45, 30.52], ['Львів', 'Lviv', 49.84, 24.03], ['Одеса', 'Odesa', 46.48, 30.72],
  ['Харків', 'Kharkiv', 49.99, 36.23], ['Дніпро', 'Dnipro', 48.46, 35.04], ['Полтава', 'Poltava', 49.59, 34.55],
  ['Донецьк', 'Donetsk', 48.0, 37.8], ['Луганськ', 'Luhansk', 48.57, 39.31], ['Сімферополь', 'Simferopol', 44.95, 34.1],
  ['Севастополь', 'Sevastopol', 44.6, 33.52], ['Маріуполь', 'Mariupol', 47.1, 37.55], ['Чернігів', 'Chernihiv', 51.5, 31.29],
  ['Ужгород', 'Uzhhorod', 48.62, 22.29], ['Запоріжжя', 'Zaporizhzhia', 47.84, 35.14],
];
// where the words «Борщевий океан» may sit: inside the old russian shapes, the
// nearest to Ukraine first; the first one wholly on the screen wins
const OCEAN_LABELS = {
  ua: [[51.9, 39.2], [53.6, 36.2], [50.6, 42.6], [55.4, 33.6], [55.5, 40.5]],
  // on the globe the pins of Ukraine sit right under the first ones: go north
  world: [[59.0, 44.0], [61.0, 50.0], [57.5, 52.0], [56.0, 40.0]],
};
const TAP_PX = 6;

// the whole of Ukraine, Crimea included, with a margin: fitted by width on a
// tall phone and by height on a wide screen
const flatBox = (geo, w, h) => {
  const g = geo.ua;
  const a = projFlat(g, [52.6, 21.6]);
  const b = projFlat(g, [44.2, 40.6]);
  const bw = (b[0] - a[0]) * 1.1;
  const bh = (b[1] - a[1]) * 1.16;
  const width = bw / bh > w / h ? bw : (bh * w) / h;
  const height = (width * h) / w;
  const cx = (a[0] + b[0]) / 2;
  const cy = (a[1] + b[1]) / 2;
  return [cx - width / 2, cy - height / 2, width, height];
};

const pinPath = (s) => `M0 0C${-2 * s} ${-5 * s} ${-8 * s} ${-8 * s} ${-8 * s} ${-13.5 * s}a${8 * s} ${8 * s} 0 0 1 ${16 * s} 0C${8 * s} ${-8 * s} ${2 * s} ${-5 * s} 0 0z`;

export const MapView = ({
  geo, view, pins, selectedId, onSelect, picking = false, pickPoint = null, onPick, onOcean, lang = 'uk', t,
}) => {
  const wrapRef = useRef(null);
  const [size, setSize] = useState({ w: 360, h: 480 });
  const [vb, setVb] = useState(null);
  // Ukraine and Canada both in sight, Europe in the middle
  const [rot, setRot] = useState([-12, 50]);
  const [scale, setScale] = useState(1.2);
  const drag = useRef(null);

  useEffect(() => {
    const el = wrapRef.current;
    if (!el) return undefined;
    const measure = () => setSize({ w: el.clientWidth || 360, h: el.clientHeight || 480 });
    measure();
    if (typeof ResizeObserver === 'undefined') return undefined;
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // a new size or a new view starts from the whole of Ukraine
  useEffect(() => {
    if (geo) setVb(flatBox(geo, size.w, size.h));
  }, [geo, size.w, size.h]);

  // when a pin is chosen (a tap, or a shared link), bring it into sight: once
  // per pin and view, and only when the map knows its size (a shared link
  // selects the pin before the first measure)
  const centeredFor = useRef(null);
  useEffect(() => {
    if (!selectedId) { centeredFor.current = null; return; }
    const pin = pins.find((p) => p.id === selectedId);
    if (!pin || !geo || (view === 'ua' && !vb)) return;
    const key = `${selectedId}:${view}`;
    if (centeredFor.current === key) return;
    centeredFor.current = key;
    if (view === 'world') {
      setRot([pin.from[1], Math.max(-10, Math.min(75, pin.from[0]))]);
    } else if (vb) {
      // on a phone the card covers the lower half: the pin goes to the upper third
      const ky = size.w < 744 ? 0.3 : 0.5;
      const kx = size.w < 744 ? 0.5 : 0.4; // on a wide screen the card is on the right
      const [x, y] = projFlat(geo.ua, pin.from);
      setVb((cur) => (cur ? [x - cur[2] * kx, y - cur[3] * ky, cur[2], cur[3]] : cur));
    }
    // panning afterwards is the person's: centeredFor keeps it from snapping back
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedId, view, geo, vb, pins]);

  const R = Math.min(size.w, size.h) * 0.47 * scale;
  const cx = size.w / 2;
  const cy = size.h / 2;

  // board/globe coordinates -> screen pixels
  const toScreen = useCallback((ll) => {
    if (view === 'world') {
      const p = projGlobe(rot, R, cx, cy, ll);
      return p[2] > 0.02 ? [p[0], p[1]] : null;
    }
    if (!vb) return null;
    const [x, y] = projFlat(geo.ua, ll);
    return [((x - vb[0]) / vb[2]) * size.w, ((y - vb[1]) / vb[3]) * size.h];
  }, [view, rot, R, cx, cy, vb, geo, size.w, size.h]);

  const fromScreen = useCallback((sx, sy) => {
    if (view === 'world') return unprojGlobe(rot, R, cx, cy, [sx, sy]);
    if (!vb) return null;
    return unprojFlat(geo.ua, [vb[0] + (sx / size.w) * vb[2], vb[1] + (sy / size.h) * vb[3]]);
  }, [view, rot, R, cx, cy, vb, geo, size.w, size.h]);

  const zoom = useCallback((dir, at) => {
    if (view === 'world') {
      setScale((s) => Math.max(0.9, Math.min(4, s * (dir > 0 ? 1.35 : 1 / 1.35))));
      return;
    }
    setVb((cur) => {
      if (!cur || !geo) return cur;
      const base = flatBox(geo, size.w, size.h);
      const f = dir > 0 ? 0.7 : 1 / 0.7;
      const w = Math.max(base[2] * 0.08, Math.min(base[2] * 2.2, cur[2] * f));
      const h = (w * cur[3]) / cur[2];
      const ax = at ? cur[0] + (at[0] / size.w) * cur[2] : cur[0] + cur[2] / 2;
      const ay = at ? cur[1] + (at[1] / size.h) * cur[3] : cur[1] + cur[3] / 2;
      const kx = at ? at[0] / size.w : 0.5;
      const ky = at ? at[1] / size.h : 0.5;
      return [ax - w * kx, ay - h * ky, w, h];
    });
  }, [view, geo, size.w, size.h]);

  const onPointerDown = (e) => {
    if (e.button != null && e.button !== 0) return;
    drag.current = { x: e.clientX, y: e.clientY, vb, rot, moved: false, id: e.pointerId };
  };
  const onPointerMove = (e) => {
    const d = drag.current;
    if (!d) return;
    const dx = e.clientX - d.x;
    const dy = e.clientY - d.y;
    if (!d.moved && Math.hypot(dx, dy) < TAP_PX) return;
    if (!d.moved) {
      d.moved = true;
      try { e.currentTarget.setPointerCapture(d.id); } catch (err) { /* old browser */ }
    }
    if (view === 'world') {
      setRot([d.rot[0] - (dx * 0.35) / scale, Math.max(-10, Math.min(80, d.rot[1] + (dy * 0.35) / scale))]);
    } else if (d.vb) {
      setVb([d.vb[0] - (dx / size.w) * d.vb[2], d.vb[1] - (dy / size.h) * d.vb[3], d.vb[2], d.vb[3]]);
    }
  };
  const onPointerUp = (e) => {
    const d = drag.current;
    drag.current = null;
    if (!d || d.moved) return;
    const target = e.target.closest ? e.target.closest('[data-pin],[data-cluster]') : null;
    if (target && !picking) return; // the pin's own handler selects it
    if (!picking) {
      onSelect(null);
      return;
    }
    const box = wrapRef.current.getBoundingClientRect();
    const ll = fromScreen(e.clientX - box.left, e.clientY - box.top);
    if (!ll) return;
    if (inBorshchOcean(geo.world, ll)) {
      if (onOcean) onOcean();
      return;
    }
    onPick([Math.round(ll[0] * 1000) / 1000, Math.round(ll[1] * 1000) / 1000]);
  };
  const onWheel = (e) => {
    if (!e.ctrlKey && Math.abs(e.deltaY) < 4) return;
    const box = wrapRef.current.getBoundingClientRect();
    zoom(e.deltaY < 0 ? 1 : -1, [e.clientX - box.left, e.clientY - box.top]);
  };

  const shapes = useMemo(() => {
    if (!geo) return null;
    if (view === 'ua') {
      return geo.ua.countries.map((c) => ({ id: c.id, d: c.d }));
    }
    return geo.world.map((c) => {
      let d = '';
      c.r.forEach((flat) => {
        const ll = [];
        for (let i = 0; i + 1 < flat.length; i += 2) ll.push([flat[i + 1] / 10, flat[i] / 10]);
        const pts = clipRingToGlobe(ll, rot, R, cx, cy);
        if (pts.length > 2) d += `M${pts.map((p) => `${p[0].toFixed(1)} ${p[1].toFixed(1)}`).join('L')}Z`;
      });
      return { id: c.id, d };
    }).filter((c) => c.d);
  }, [geo, view, rot, R, cx, cy]);

  const arcs = useMemo(() => pins.filter((p) => p.to).slice(0, 400).map((p) => {
    const pts = greatCircle(p.from, p.to, 28).map(toScreen);
    const segs = [];
    let cur = [];
    pts.forEach((q) => {
      if (q) cur.push(q);
      else if (cur.length) { segs.push(cur); cur = []; }
    });
    if (cur.length) segs.push(cur);
    return {
      id: p.id,
      kind: p.kind,
      d: segs.filter((s) => s.length > 1).map((s) => `M${s.map((q) => `${q[0].toFixed(1)} ${q[1].toFixed(1)}`).join('L')}`).join(''),
    };
  }).filter((a) => a.d), [pins, toScreen]);

  const marks = useMemo(() => {
    const pts = [];
    pins.forEach((p) => {
      const q = toScreen(p.from);
      if (q && q[0] > -20 && q[1] > -20 && q[0] < size.w + 20 && q[1] < size.h + 20) pts.push({ ...p, x: q[0], y: q[1] });
    });
    // the chosen pin and the person's own are never hidden inside a cluster
    const lone = pts.filter((p) => p.id === selectedId || p.kind === 'mine');
    const rest = pts.filter((p) => !(p.id === selectedId || p.kind === 'mine'));
    return { lone, groups: cluster(rest, 30) };
  }, [pins, toScreen, size.w, size.h, selectedId]);

  if (!geo || (view === 'ua' && !vb)) {
    return <div ref={wrapRef} className={style.mapBox} />;
  }

  const k = view === 'ua' ? vb[2] / size.w : 1;
  const transform = view === 'ua' ? `translate(${-vb[0] / k} ${-vb[1] / k}) scale(${1 / k})` : undefined;
  const oceanAt = OCEAN_LABELS[view].map(toScreen).find((q) => q && q[0] > 80 && q[0] < size.w - 80 && q[1] > 70 && q[1] < size.h - 90) || null;
  const name = (town) => (lang === 'en' ? town[1] : town[0]);

  const renderPin = (p, big = false) => {
    const color = KIND_COLOR[p.kind] || KIND_COLOR.memory;
    const s = big ? 1.35 : 1;
    const label = `${p.from_name || ''}${p.title ? `: ${p.title}` : ''}`;
    return (
      <g
        key={p.id}
        data-pin={p.id}
        className={style.pin}
        transform={`translate(${p.x.toFixed(1)} ${p.y.toFixed(1)})`}
        role="button"
        tabIndex={0}
        aria-label={label}
        onClick={(e) => { if (!picking) { e.stopPropagation(); onSelect(p); } }}
        onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onSelect(p); } }}
      >
        <path d={pinPath(s)} fill={color} stroke="#fff" strokeWidth={1.4} />
        <circle cx="0" cy={-13.5 * s} r={3 * s} fill="#fff" />
      </g>
    );
  };

  return (
    <div
      ref={wrapRef}
      className={`${style.mapBox} ${picking ? style.picking : ''}`}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={() => { drag.current = null; }}
      onWheel={onWheel}
    >
      <svg width={size.w} height={size.h} className={style.svg} role="img" aria-label={t('memory.title')}>
        <defs>
          <linearGradient id="nb-borshch-ocean" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#A00322" />
            <stop offset="1" stopColor="#DC143C" />
          </linearGradient>
          <pattern id="nb-borshch-waves" width="26" height="12" patternUnits="userSpaceOnUse">
            <path d="M0 6 Q6.5 1 13 6 T26 6" fill="none" stroke="#FDE5CE" strokeOpacity="0.35" strokeWidth="1.2" />
          </pattern>
          {/* the sea clearly blue: a pale centre read as land */}
          <radialGradient id="nb-sea" cx="45%" cy="40%" r="65%">
            <stop offset="0" stopColor="#D6E8F1" />
            <stop offset="1" stopColor="#B7D3E1" />
          </radialGradient>
        </defs>
        {view === 'world' ? (
          <circle cx={cx} cy={cy} r={R} fill="url(#nb-sea)" stroke="#BCD3DD" />
        ) : (
          <rect width={size.w} height={size.h} fill="#CFE3EC" />
        )}
        <g transform={transform}>
          {shapes.map((c) => {
            if (c.id === RUSSIA_ID) {
              return (
                <g key={c.id} aria-hidden="true">
                  <path d={c.d} fill="url(#nb-borshch-ocean)" />
                  <path d={c.d} fill="url(#nb-borshch-waves)" />
                </g>
              );
            }
            const ukraine = c.id === 'UKR';
            return (
              <path
                key={c.id}
                d={c.d}
                fill={ukraine ? '#FDE5CE' : '#F6EFE8'}
                stroke={ukraine ? '#DC143C' : '#CDBFB3'}
                strokeWidth={(ukraine ? 1.4 : 0.6) * k}
                strokeLinejoin="round"
              />
            );
          })}
        </g>
        {oceanAt && (
          <text x={oceanAt[0]} y={oceanAt[1]} className={style.oceanLabel} textAnchor="middle">{t('memory.ocean')}</text>
        )}
        {view === 'ua' && TOWNS.map((town) => {
          const q = toScreen([town[2], town[3]]);
          return q ? <text key={town[0]} x={q[0]} y={q[1] + 14} className={style.town} textAnchor="middle">{name(town)}</text> : null;
        })}
        {arcs.map((a) => (
          <path key={`a-${a.id}`} d={a.d} className={`${style.arc} ${a.id === selectedId ? style.arcOn : ''}`} />
        ))}
        {marks.groups.map((g) => (g.items.length === 1 ? renderPin(g.items[0]) : (
          <g
            key={`c-${g.items[0].id}`}
            data-cluster="1"
            className={style.cluster}
            transform={`translate(${g.x.toFixed(1)} ${g.y.toFixed(1)})`}
            role="button"
            tabIndex={0}
            aria-label={t('memory.cluster', { count: g.items.length })}
            onClick={(e) => { if (!picking) { e.stopPropagation(); zoom(1, [g.x, g.y]); } }}
            onKeyDown={(e) => { if (e.key === 'Enter') zoom(1, [g.x, g.y]); }}
          >
            <circle r={Math.min(22, 12 + Math.log2(g.items.length) * 2.5)} />
            <text y="4" textAnchor="middle">{g.items.length}</text>
          </g>
        )))}
        {marks.lone.map((p) => renderPin(p, p.id === selectedId))}
        {pickPoint && (() => {
          const q = toScreen(pickPoint);
          return q ? (
            <g transform={`translate(${q[0]} ${q[1]})`} className={style.pickMark}>
              <path d={pinPath(1.5)} fill="#DC143C" stroke="#fff" strokeWidth={2} />
            </g>
          ) : null;
        })()}
      </svg>
      <div className={style.zoom}>
        <button type="button" onClick={(e) => { e.stopPropagation(); zoom(1); }} onPointerDown={(e) => e.stopPropagation()} aria-label={t('memory.zoomIn')}>+</button>
        <button type="button" onClick={(e) => { e.stopPropagation(); zoom(-1); }} onPointerDown={(e) => e.stopPropagation()} aria-label={t('memory.zoomOut')}>−</button>
      </div>
    </div>
  );
};
