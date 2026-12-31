import { useEffect } from 'react';
import { matchPath, useLocation } from 'react-router-dom';
import { useBorsch } from '../../context/BorschContext';
import { usePlaces } from '../../context/PlacesContext';
import { useI18n } from '../../i18n';
import { applyMeta, borschMeta, missingBorschMeta, pageMeta } from '../../utils/pageMeta';

/**
 * Заголовок вкладки, опис і канонічна адреса кожної сторінки (utils/pageMeta).
 *
 * Стоїть поза Layout з тієї ж причини, що й PageviewTracker: на десктопі Layout
 * для «/» і «/borsch/:id» малює власний split-вигляд і children не рендерить.
 */
export const PageMeta = () => {
  const { pathname } = useLocation();
  const i18n = useI18n();
  const { borsch, loading, loadFailed, getBorschById } = useBorsch();
  const { getPlaceById } = usePlaces();

  // «/borsch/:id/evaluations» це форма оцінки того самого Борщу
  const id = (matchPath('/borsch/:borschId', pathname) || matchPath('/borsch/:borschId/evaluations', pathname))
    ?.params.borschId;
  const current = id ? getBorschById(id) : null;

  let meta;
  if (current) {
    meta = borschMeta({ borsch: current, place: getPlaceById(current.place_id), all: borsch }, i18n);
  } else if (id && !loading && !loadFailed) {
    // лише коли список справді прийшов: інакше робот, що натрапив на збій API,
    // записав би живий Борщ як «не знайдено»
    meta = missingBorschMeta(i18n.t);
  } else {
    meta = pageMeta(pathname, i18n.t);
  }

  const { title, description, path } = meta;
  const { lang } = i18n;
  useEffect(() => {
    applyMeta({ title, description, path }, lang);
  }, [title, description, path, lang]);

  return null;
};
