import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { useI18n } from '../../i18n';
import { memoryAPI, myPins, toPin } from '../../api/memory';
import { historyPins } from './history';
import { MapView } from './MapView';
import { AddSheet } from './AddSheet';
import { PinCard } from './PinCard';
import { MEMORY_PATH } from './share';
import { track } from '../../analytics';
import style from './MemoryMap.module.scss';

/**
 * Мапа памʼяті Борщу (/pamyat, a pin: /pamyat/<id>; ?add=1 opens the form).
 *
 * One screen: the map, a line of words, one red button. Finds with a source
 * are on it from the first day, so the map is never empty; people's pins come
 * from backend/memory. No sign-up anywhere on this page.
 */

const GEO_URL = `${process.env.PUBLIC_URL || ''}/memory/geo.json`;

export const MemoryMap = () => {
  const { t, lang } = useI18n();
  const { pinId } = useParams();
  const [search, setSearch] = useSearchParams();
  const navigate = useNavigate();

  const [geo, setGeo] = useState(null);
  const [geoFailed, setGeoFailed] = useState(false);
  const [people, setPeople] = useState([]);
  const [count, setCount] = useState(0);
  const [pinsFailed, setPinsFailed] = useState(false);
  const [mine, setMine] = useState(() => myPins());
  const [extra, setExtra] = useState(null); // a shared pin not in the list (older than the newest 2000)
  const [view, setView] = useState('ua');
  const [addOpen, setAddOpen] = useState(search.get('add') === '1');
  const [addKey, setAddKey] = useState(0);
  const [picking, setPicking] = useState(null); // { target: 'from'|'to', name }
  const [picked, setPicked] = useState(null);
  const [toast, setToast] = useState('');

  useEffect(() => {
    const before = document.title;
    document.title = t('memory.metaTitle');
    return () => { document.title = before; };
  }, [t]);

  useEffect(() => {
    track('memory_view', {
      pin: pinId || null,
      utm_source: search.get('utm_source') || null,
    });
    // once per page open
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    let alive = true;
    fetch(GEO_URL).then((r) => (r.ok ? r.json() : Promise.reject(r.status)))
      .then((g) => { if (alive) setGeo(g); })
      .catch(() => { if (alive) setGeoFailed(true); });
    memoryAPI.list()
      .then(({ count: n, pins }) => { if (alive) { setPeople(pins); setCount(n); } })
      .catch(() => { if (alive) setPinsFailed(true); });
    return () => { alive = false; };
  }, []);

  const finds = useMemo(() => historyPins(lang), [lang]);

  // the person's own pins: from this browser, shown even while they wait for a check
  const minePins = useMemo(() => {
    const listed = new Set(people.map((p) => p.id));
    return mine.filter((p) => p && p.id && !listed.has(p.id)).map((p) => ({ ...toPin(p), kind: 'mine' }));
  }, [mine, people]);

  const pins = useMemo(() => {
    const all = [...finds, ...people.map((p) => (mine.some((m) => m.id === p.id) ? { ...p, kind: 'mine' } : p)), ...minePins];
    if (extra && !all.some((p) => p.id === extra.id)) all.push(extra);
    return all;
  }, [finds, people, minePins, mine, extra]);

  // a shared link names a pin that may not be in the list
  useEffect(() => {
    if (!pinId || pins.some((p) => p.id === pinId) || /^[hdcnl]-/.test(pinId)) return;
    memoryAPI.get(pinId).then(setExtra).catch(() => {});
  }, [pinId, pins]);

  const selected = pins.find((p) => p.id === pinId) || null;

  const select = useCallback((pin) => {
    if (!pin) {
      if (pinId) navigate(`${MEMORY_PATH}${window.location.search}`, { replace: true });
      return;
    }
    track('memory_pin_open', { kind: pin.kind });
    navigate(`${MEMORY_PATH}/${encodeURIComponent(pin.id)}`, { replace: !!pinId });
  }, [navigate, pinId]);

  const openAdd = useCallback((from) => {
    track('memory_add_open', { from });
    setAddOpen(true);
  }, []);

  const closeAdd = useCallback(() => {
    setAddOpen(false);
    setPicked(null);
    setAddKey((k) => k + 1); // the next time, a clean form
    if (search.get('add')) { search.delete('add'); setSearch(search, { replace: true }); }
  }, [search, setSearch]);

  const startPicking = useCallback((target, name) => {
    setPicking({ target, name });
    setAddOpen(false);
    if (target === 'to') setView('world');
  }, []);

  const onPick = useCallback((ll) => {
    setPicked({ target: picking.target, ll, name: picking.name || '' });
    setPicking(null);
    setAddOpen(true);
  }, [picking]);

  const say = useCallback((words) => {
    setToast(words);
    setTimeout(() => setToast(''), 2600);
  }, []);

  const onAdded = useCallback((pin, status) => {
    setMine(myPins());
    if (status === 'visible') {
      setPeople((list) => [toPin(pin), ...list.filter((p) => p.id !== pin.id)]);
      setCount((n) => n + 1);
    }
  }, []);

  return (
    <div className={style.page}>
      <header className={style.head}>
        <div className={style.titles}>
          <h1 className={style.title}>{t('memory.title')}</h1>
          <p className={style.lead}>{t('memory.lead')}</p>
          {count > 0 && <p className={style.count}>{t('memory.count', { count })}</p>}
        </div>
        <Link to="/" className={style.venuesTop} onClick={() => track('memory_to_venues', { from: 'header' })}>{t('memory.toVenues')}</Link>
      </header>

      <div className={style.stage}>
        {geoFailed ? (
          <p className={style.error}>{t('memory.err.network')}</p>
        ) : (
          <MapView
            geo={geo}
            view={view}
            pins={pins}
            selectedId={selected ? selected.id : null}
            onSelect={select}
            picking={!!picking}
            pickPoint={picked && !addOpen ? picked.ll : null}
            onPick={onPick}
            onOcean={() => say(t('memory.oceanTap'))}
            lang={lang}
            t={t}
          />
        )}
        {!geo && !geoFailed && <p className={style.loading}>{t('memory.loading')}</p>}

        <div className={style.viewSwitch} role="group">
          <button type="button" className={view === 'ua' ? style.segOn : style.seg} onClick={() => setView('ua')}>{t('memory.view.ua')}</button>
          <button type="button" className={view === 'world' ? style.segOn : style.seg} onClick={() => setView('world')}>{t('memory.view.world')}</button>
        </div>

        {picking && <p className={style.pickBanner}>{t('memory.pickHint')}</p>}
        {pinsFailed && <p className={style.notice}>{t('memory.pinsUnavailable')}</p>}
        {toast && <p className={style.toast} role="status">{toast}</p>}

        <ul className={style.legend} aria-hidden="true">
          <li><i className={style.dotMemory} />{t('memory.legend.memory')}</li>
          <li><i className={style.dotHistory} />{t('memory.legend.history')}</li>
          <li><i className={style.dotLegend} />{t('memory.legend.legend')}</li>
          <li><i className={style.dotNews} />{t('memory.legend.news')}</li>
        </ul>

        {!addOpen && !selected && !picking && (
          <button type="button" className={style.cta} onClick={() => openAdd('cta')}>{t('memory.add')}</button>
        )}

        {selected && !addOpen && !picking && (
          <PinCard pin={selected} t={t} onClose={() => select(null)} onAdd={() => { select(null); openAdd('card'); }} />
        )}

        <AddSheet
          key={addKey}
          t={t}
          lang={lang}
          open={addOpen}
          onClose={closeAdd}
          onPickOnMap={startPicking}
          picked={picked}
          onAdded={onAdded}
        />
      </div>
    </div>
  );
};
