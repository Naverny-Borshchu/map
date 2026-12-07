import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  memoryAPI, textError, nameError, signatureError, errorKeyOf, WHO, SINCE, TEXT_MAX,
} from '../../api/memory';
import { searchPlaces } from './places';
import { pinUrl, shareText, threadsUrl } from './share';
import { routeKm } from './geo';
import { track } from '../../analytics';
import style from './MemoryMap.module.scss';

/**
 * «Постав Борщ своєї родини»: three short steps and no sign-up.
 *   1. where it comes from (a search over 27 000 places of Ukraine, or a tap on the map)
 *   2. where it is cooked now («там само» by default, or anywhere in the world)
 *   3. what makes it special, whose recipe, since when, how to sign
 * Then the pin, its kilometres and the share buttons.
 *
 * The hidden «website» field is a trap for bots (backend/memory/limits.py), and
 * the ticket is asked for when the sheet opens: a form sent sooner than three
 * seconds later is a bot's.
 */

const PlaceStep = ({ t, lang, world, value, onChange, onPickOnMap, autoFocus }) => {
  const [query, setQuery] = useState(value?.name || '');
  const [found, setFound] = useState([]);
  const [searched, setSearched] = useState(false);
  const timer = useRef(0);

  useEffect(() => {
    clearTimeout(timer.current);
    if (value && query === value.name) return undefined;
    timer.current = setTimeout(async () => {
      const list = await searchPlaces(query, { lang, world });
      setFound(list);
      setSearched(query.trim().length >= 2);
    }, 180);
    return () => clearTimeout(timer.current);
  }, [query, lang, world, value]);

  return (
    <div className={style.placeStep}>
      <input
        className={style.input}
        value={query}
        // eslint-disable-next-line jsx-a11y/no-autofocus
        autoFocus={autoFocus}
        onChange={(e) => {
          setQuery(e.target.value);
          if (value && !value.picked) onChange(null);
          if (value && value.picked) onChange({ ...value, name: e.target.value });
        }}
        placeholder={value?.picked ? t('memory.placeName') : t('memory.search')}
        aria-label={value?.picked ? t('memory.placeName') : t('memory.search')}
        maxLength={80}
      />
      {value?.picked && <p className={style.picked}>{t('memory.pickedOnMap')}</p>}
      {!value && found.length > 0 && (
        <ul className={style.found} role="listbox">
          {found.map((p) => (
            <li key={p.key}>
              <button
                type="button"
                role="option"
                aria-selected="false"
                onClick={() => { onChange({ name: p.name, ll: p.ll }); setQuery(p.name); setFound([]); }}
              >
                <b>{p.name}</b><span>{p.hint}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {!value && searched && found.length === 0 && <p className={style.hint}>{t('memory.searchEmpty')}</p>}
      <button type="button" className={style.linkBtn} onClick={() => onPickOnMap(query)}>{t('memory.pickOnMap')}</button>
    </div>
  );
};

export const AddSheet = ({
  t, lang, open, onClose, onPickOnMap, picked, onAdded, initial,
}) => {
  const [step, setStep] = useState(initial?.step || 1);
  const [from, setFrom] = useState(initial?.from || null);
  const [to, setTo] = useState(initial?.to ?? null); // null = «там само»
  const [moved, setMoved] = useState(initial?.moved || false);
  const [text, setText] = useState(initial?.text || '');
  const [who, setWho] = useState(initial?.who || 'babusya');
  const [since, setSince] = useState(initial?.since ?? null);
  const [signature, setSignature] = useState(initial?.signature || '');
  const [website, setWebsite] = useState('');
  const [token, setToken] = useState('');
  // how many times in a row the ticket did not come: each miss asks again a bit later
  const [ticketMiss, setTicketMiss] = useState(0);
  const [error, setError] = useState('');
  const [sending, setSending] = useState(false);
  const [done, setDone] = useState(null);
  const [copied, setCopied] = useState(false);

  // a fresh ticket every time the sheet opens. If it does not come (no network
  // for a moment, the hourly limit of an address many phones share), ask again
  // a little later while the sheet is open: the form never needs a reopen
  useEffect(() => {
    if (!open || token) return undefined;
    let gone = false;
    const miss = () => { if (!gone) setTicketMiss((n) => n + 1); };
    const timer = setTimeout(() => {
      memoryAPI.start().then((tk) => { if (!gone) { if (tk) setToken(tk); else miss(); } }).catch(miss);
    }, ticketMiss ? Math.min(30000, 1000 * ticketMiss) : 0);
    return () => { gone = true; clearTimeout(timer); };
  }, [open, token, ticketMiss]);

  // a place tapped on the map comes back here
  useEffect(() => {
    if (!picked) return;
    if (picked.target === 'from') setFrom({ name: picked.name || '', ll: picked.ll, picked: true });
    if (picked.target === 'to') { setMoved(true); setTo({ name: picked.name || '', ll: picked.ll, picked: true }); }
  }, [picked]);

  useEffect(() => { if (open) track('memory_add_step', { step }); }, [open, step]);

  if (!open) return null;

  const err = (code) => (code ? t(`memory.err.${code}`) : '');
  const next = () => {
    setError('');
    if (step === 1) {
      const code = !from ? 'name_missing' : nameError(from.name);
      if (code) { setError(err(code)); return; }
    }
    if (step === 2 && moved) {
      const code = !to ? 'name_missing' : nameError(to.name);
      if (code) { setError(err(code)); return; }
    }
    setStep((s) => s + 1);
  };

  const send = async () => {
    const code = textError(text) || signatureError(signature);
    if (code) { setError(err(code)); return; }
    setError('');
    setSending(true);
    const target = moved && to ? to : null;
    try {
      const out = await memoryAPI.create({
        from_name: from.name.trim(),
        from_lat: from.ll[0],
        from_lng: from.ll[1],
        to_name: target ? target.name.trim() : '',
        to_lat: target ? target.ll[0] : null,
        to_lng: target ? target.ll[1] : null,
        since,
        who,
        text: text.trim(),
        signature: signature.trim(),
        lang,
        token,
        website,
      });
      const pin = out.pin || {
        id: null, from: from.ll, to: target ? target.ll : null, from_name: from.name, to_name: target ? target.name : '', text,
      };
      setDone({ pin, status: out.status });
      track('memory_add_sent', { status: out.status, km: routeKm(pin), moved: !!target });
      if (out.pin) onAdded(out.pin, out.status);
    } catch (e) {
      const key = errorKeyOf(e);
      setError(err(key));
      if (/^token_/.test(key)) {
        // a new ticket comes by itself; the next press goes with it
        setToken('');
        setTicketMiss((n) => n + 1);
      }
      track('memory_add_error', { code: key });
    } finally {
      setSending(false);
    }
  };

  if (done) {
    const km = routeKm(done.pin);
    const words = shareText(done.pin, t);
    const link = pinUrl(done.pin.id, 'threads');
    const copy = async () => {
      try {
        await navigator.clipboard.writeText(`${words}\n${pinUrl(done.pin.id, 'copy')}`);
        setCopied(true);
        track('memory_share', { channel: 'copy' });
      } catch (e) { setCopied(false); }
    };
    const more = async () => {
      try {
        await navigator.share({ text: words, url: pinUrl(done.pin.id, 'native') });
        track('memory_share', { channel: 'native' });
      } catch (e) { /* closed */ }
    };
    return (
      <div className={style.sheet} role="dialog" aria-modal="true" aria-label={t('memory.done.title')}>
        <button type="button" className={style.close} onClick={onClose} aria-label={t('memory.close')}>×</button>
        <h2 className={style.sheetTitle}>{t('memory.done.title')}</h2>
        {km > 0 && <p className={style.km}>{t('memory.done.km', { km: km.toLocaleString('uk-UA') })}</p>}
        {done.status === 'pending' && <p className={style.hint}>{t('memory.done.pending')}</p>}
        {done.pin.id && done.status !== 'pending' && (
          <div className={style.shareRow}>
            <a
              className={style.primary}
              href={threadsUrl(words, link)}
              target="_blank"
              rel="noopener noreferrer"
              onClick={() => track('memory_share', { channel: 'threads' })}
            >
              {t('memory.done.threads')}
            </a>
            <button type="button" className={style.secondary} onClick={copy}>{copied ? t('memory.done.copied') : t('memory.done.copy')}</button>
            {typeof navigator !== 'undefined' && navigator.share && (
              <button type="button" className={style.secondary} onClick={more}>{t('memory.done.more')}</button>
            )}
          </div>
        )}
        <Link className={style.venues} to="/" onClick={() => track('memory_to_venues', { from: 'done' })}>{t('memory.done.venues')}</Link>
      </div>
    );
  }

  return (
    <div className={style.sheet} role="dialog" aria-modal="true" aria-label={t('memory.add')}>
      <button type="button" className={style.close} onClick={onClose} aria-label={t('memory.close')}>×</button>
      <p className={style.step}>{t('memory.step', { n: step })}</p>
      {/* a trap for bots: people never see or fill it */}
      <label className={style.trap} aria-hidden="true">
        Website
        <input tabIndex={-1} autoComplete="off" name="website" value={website} onChange={(e) => setWebsite(e.target.value)} />
      </label>

      {step === 1 && (
        <>
          <h2 className={style.sheetTitle}>{t('memory.from.title')}</h2>
          <p className={style.hint}>{t('memory.from.hint')}</p>
          <PlaceStep t={t} lang={lang} world={false} value={from} onChange={setFrom} onPickOnMap={(name) => onPickOnMap('from', name)} autoFocus />
        </>
      )}

      {step === 2 && (
        <>
          <h2 className={style.sheetTitle}>{t('memory.to.title')}</h2>
          <p className={style.hint}>{t('memory.to.hint')}</p>
          <div className={style.chips}>
            <button type="button" className={!moved ? style.chipOn : style.chip} onClick={() => { setMoved(false); setTo(null); }}>{t('memory.to.same')}</button>
          </div>
          <PlaceStep
            t={t}
            lang={lang}
            world
            value={moved ? to : null}
            onChange={(v) => { setMoved(!!v || moved); setTo(v); }}
            onPickOnMap={(name) => onPickOnMap('to', name)}
          />
        </>
      )}

      {step === 3 && (
        <>
          <h2 className={style.sheetTitle}>{t('memory.story.title')}</h2>
          <textarea
            className={style.textarea}
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder={t('memory.story.placeholder')}
            aria-label={t('memory.story.title')}
            maxLength={TEXT_MAX}
            rows={3}
          />
          <p className={style.counter}>{text.trim().length}/{TEXT_MAX}</p>
          <p className={style.label}>{t('memory.story.who')}</p>
          <div className={style.chips}>
            {WHO.map((w) => (
              <button key={w} type="button" className={who === w ? style.chipOn : style.chip} onClick={() => setWho(w)}>{t(`memory.who.${w}`)}</button>
            ))}
          </div>
          <p className={style.label}>{t('memory.story.since')}</p>
          <div className={style.chips}>
            {SINCE.map((y) => (
              <button key={y} type="button" className={since === y ? style.chipOn : style.chip} onClick={() => setSince(since === y ? null : y)}>{t('memory.since', { year: y })}</button>
            ))}
          </div>
          <p className={style.label}>{t('memory.story.signature')}</p>
          <input
            className={style.input}
            value={signature}
            onChange={(e) => setSignature(e.target.value)}
            placeholder={t('memory.story.signaturePh')}
            aria-label={t('memory.story.signature')}
            maxLength={40}
          />
        </>
      )}

      {error && <p className={style.error} role="alert">{error}</p>}
      <div className={style.actions}>
        {step > 1 && <button type="button" className={style.secondary} onClick={() => { setError(''); setStep(step - 1); }}>{t('memory.back')}</button>}
        {step < 3 && <button type="button" className={style.primary} onClick={next}>{t('memory.next')}</button>}
        {step === 3 && (
          <button type="button" className={style.primary} onClick={send} disabled={sending}>{sending ? t('memory.sending') : t('memory.send')}</button>
        )}
      </div>
      <p className={style.privacy}>{t('memory.privacy')}</p>
      {step === 1 && <p className={style.credits}>{t('memory.credits')}</p>}
    </div>
  );
};
