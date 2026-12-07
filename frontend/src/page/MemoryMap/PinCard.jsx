import { useState } from 'react';
import { memoryAPI } from '../../api/memory';
import { routeKm } from './geo';
import { pinUrl, shareText, threadsUrl } from './share';
import { track } from '../../analytics';
import style from './MemoryMap.module.scss';

/** One pin, opened: a person's memory or a find with its source. */
export const PinCard = ({ pin, t, onClose, onAdd }) => {
  const [reported, setReported] = useState(false);
  if (!pin) return null;
  const km = routeKm(pin);
  const person = pin.kind === 'memory' || pin.kind === 'mine';
  const kindKey = pin.kind === 'mine' ? 'memory.kind.mine' : `memory.kind.${pin.kind}`;
  const route = pin.to_name ? `${pin.from_name} → ${pin.to_name}` : pin.from_name;
  const meta = [
    person && pin.who ? t(`memory.who.${pin.who}`) : null,
    person && pin.since ? t('memory.since', { year: pin.since }) : null,
    !person && pin.year ? String(pin.year) : null,
  ].filter(Boolean).join(' · ');

  const report = async () => {
    setReported(true);
    track('memory_report', {});
    try { await memoryAPI.report(pin.id, 'other'); } catch (e) { /* thanked anyway */ }
  };
  const words = shareText(pin, t);

  return (
    <div className={style.card} role="dialog" aria-label={route}>
      <button type="button" className={style.close} onClick={onClose} aria-label={t('memory.close')}>×</button>
      <p className={`${style.kind} ${style[`kind_${pin.kind}`] || ''}`}>{t(kindKey)}</p>
      <h2 className={style.cardTitle}>{pin.title || route}</h2>
      {pin.title && <p className={style.route}>{route}</p>}
      {meta && <p className={style.meta}>{meta}</p>}
      <p className={person ? style.memoryText : style.findText}>{pin.text}</p>
      {person && pin.signature && <p className={style.signature}>{pin.signature}</p>}
      {km > 0 && <p className={style.km}>{t('memory.km', { km: km.toLocaleString('uk-UA') })}</p>}
      {pin.status === 'pending' && <p className={style.hint}>{t('memory.pending')}</p>}
      {pin.source && (
        <p className={style.source}>
          {t('memory.source')}: <a href={pin.source.url} target="_blank" rel="noopener noreferrer">{pin.source.name}</a>
        </p>
      )}
      <div className={style.cardActions}>
        {pin.id && pin.status !== 'pending' && (
          <a
            className={style.secondary}
            href={threadsUrl(words, pinUrl(pin.id, 'threads'))}
            target="_blank"
            rel="noopener noreferrer"
            onClick={() => track('memory_share', { channel: 'threads', kind: pin.kind })}
          >
            {t('memory.share')}
          </a>
        )}
        <button type="button" className={style.primary} onClick={onAdd}>{t('memory.ask')}</button>
      </div>
      {pin.kind === 'memory' && (
        <button type="button" className={style.report} onClick={report} disabled={reported}>
          {reported ? t('memory.reported') : t('memory.report')}
        </button>
      )}
    </div>
  );
};
