import { routeKm } from './geo';

/**
 * Sharing a pin. Every share is a door back in: the link opens the map on that
 * pin with «А звідки твій Борщ?» under it, and its utm tags let PostHog count
 * how many people one pin brought (the AppMap trick: show people the reach of
 * their own post).
 */

export const MEMORY_PATH = '/pamyat';

const origin = () => {
  try {
    return window.location.origin;
  } catch (e) {
    return 'https://map.navernyborshchu.com';
  }
};

/** The link of one pin, tagged with where it was shared. */
export const pinUrl = (id, channel = 'link') => {
  const base = `${origin()}${MEMORY_PATH}${id ? `/${encodeURIComponent(id)}` : ''}`;
  const tags = new URLSearchParams({ utm_source: channel, utm_medium: 'share', utm_campaign: 'memory' });
  return `${base}?${tags.toString()}`;
};

/** The words of a share: the route and its kilometres, or where the borshch is from. */
export const shareText = (pin, t) => {
  const km = routeKm(pin);
  const from = pin.from_name || '';
  const to = pin.to_name || '';
  const lead = km > 0
    ? t('memory.share.km', { km: km.toLocaleString('uk-UA'), from, to })
    : t('memory.share.home', { from });
  return `${lead} ${t('memory.share.ask')}`;
};

/** Threads opens its composer with the words and the link already in it. */
export const threadsUrl = (text, url) => {
  const params = new URLSearchParams({ text: `${text}\n${url}` });
  return `https://www.threads.net/intent/post?${params.toString()}`;
};
