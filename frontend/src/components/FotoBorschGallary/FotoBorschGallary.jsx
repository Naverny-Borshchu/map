import { useCallback, useEffect, useRef, useState } from 'react';
import style from './FotoBorschGallary.module.css';
import { BorschSkeleton } from '../BorschSkeleton';
import { useT } from '../../i18n';
import { IconChevronLeft, IconChevronRight } from '../Icons';

const srcOf = (path) =>
  path?.startsWith('http') ? path : `https://map.navernyborshchu.com${path}`;

/**
 * The photos of one borshch, side by side in a strip the browser itself
 * scrolls (scroll-snap): a finger drags them, and dragging up or down still
 * scrolls the page. Before, there was one <img> and only the arrows changed it,
 * so a swipe on a phone did nothing.
 */
export const FotoBorschGallary = ({ images, height }) => {
  const t = useT();
  const [index, setIndex] = useState(0);
  // the photos that have settled, by path: loaded, or failed to
  const [loaded, setLoaded] = useState(() => new Set());
  const stripRef = useRef(null);

  const total = images?.length || 0;
  // the list can get shorter than the photo that was open
  const currentIndex = Math.min(index, Math.max(total - 1, 0));
  const currentLoaded = loaded.has(images?.[currentIndex]);

  // Called both on load and on error, so a broken URL doesn't leave the pot
  // simmering forever.
  const settle = useCallback(
    (path) => setLoaded((prev) => (prev.has(path) ? prev : new Set(prev).add(path))),
    []
  );

  // A cached image can be complete before onLoad ever fires.
  useEffect(() => {
    const img = stripRef.current?.children[currentIndex]?.querySelector('img');
    if (img?.complete) settle(images[currentIndex]);
  }, [currentIndex, images, settle]);

  if (!images || total === 0) return null;

  // Warm the neighbours so flipping is instant, once the open photo is there.
  // Only ±1 — loading the whole gallery would waste mobile data for photos most
  // people never reach.
  const isNeighbour = (i) =>
    i === (currentIndex + 1) % total || i === (currentIndex - 1 + total) % total;
  const isMounted = (i) =>
    i === currentIndex || loaded.has(images[i]) || (currentLoaded && isNeighbour(i));

  // clamped: iOS lets the strip bounce past both ends
  const onScroll = ({ currentTarget: { scrollLeft, clientWidth } }) => {
    if (!clientWidth) return;
    setIndex(Math.min(Math.max(Math.round(scrollLeft / clientWidth), 0), total - 1));
  };

  // stopPropagation: the photo sits inside a card that carries its own click
  // handlers — flipping a photo must not also trigger those.
  const show = (i) => (e) => {
    e.stopPropagation();
    e.preventDefault();
    const strip = stripRef.current;
    strip.scrollLeft = i * strip.clientWidth;
    setIndex(i);
  };

  return (
    <div className={style.gallery}>
      <div className={style.frame} style={{ height }}>
        <div ref={stripRef} className={style.strip} onScroll={onScroll} data-testid="photo-strip">
          {images.map((path, i) => (
            <div key={`${i}-${path}`} className={style.slide}>
              {isMounted(i) && (
                <>
                  <BorschSkeleton visible={!loaded.has(path)} className={style.skeleton} />
                  <img
                    src={srcOf(path)}
                    alt={t('photo.alt', { n: i + 1, total })}
                    className={`${style.image} ${loaded.has(path) ? style.imageReady : ''}`}
                    loading={i === 0 ? 'lazy' : 'eager'}
                    decoding="async"
                    onLoad={() => settle(path)}
                    onError={() => settle(path)}
                  />
                </>
              )}
            </div>
          ))}
        </div>

        {total > 1 && (
          <>
            <button
              type="button"
              className={`${style.nav} ${style.prev}`}
              onClick={show((currentIndex - 1 + total) % total)}
              aria-label={t('card.prevPhoto')}
            >
              <IconChevronLeft size={18} />
            </button>
            <button
              type="button"
              className={`${style.nav} ${style.next}`}
              onClick={show((currentIndex + 1) % total)}
              aria-label={t('card.nextPhoto')}
            >
              <IconChevronRight size={18} />
            </button>

            <div className={style.dots}>
              {images.map((_, i) => (
                <span
                  key={i}
                  className={`${style.dot} ${i === currentIndex ? style.active : ''}`}
                  onClick={show(i)}
                />
              ))}
            </div>
          </>
        )}
      </div>
    </div>
  );
};
