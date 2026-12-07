import { apiRequest } from './index';

/**
 * Мапа пам'яті Борщу: піни без входу (backend/memory).
 *
 *   GET  /memory/start/              a form ticket: a pin without one is refused,
 *                                    and so is one sent sooner than 3 s after it
 *   GET  /memory/pins/               { count, results }: pins everybody sees
 *   POST /memory/pins/               a new pin -> { pin, status: visible|pending }
 *   GET  /memory/pins/{id}/          one pin, for a shared link
 *   POST /memory/pins/{id}/report/   «Поскаржитись»
 *
 * Errors come back as codes ({ errors: { text: ['link'] } }); errorKeyOf maps
 * them to the words of the form (memory.err.*).
 *
 * The limits mirror backend/memory/rules.py so the form says what is wrong
 * before anything leaves the phone; the server checks again either way.
 */

export const TEXT_MIN = 10;
export const TEXT_MAX = 280;
export const NAME_MAX = 80;
export const SIGNATURE_MAX = 40;
export const WHO = ['babusya', 'prababusya', 'mama', 'tato', 'didus', 'rodyna', 'sam'];
export const SINCE = [1900, 1920, 1940, 1950, 1960, 1970, 1980, 1990, 2000, 2010, 2020];

const LINK_RE = /(https?:\/\/|www\.|\b[a-z0-9-]+\.(com|net|org|ua|io|me|ru|su|info|biz|link|ly|shop|xyz|top)\b|t\.me\/|@[a-z0-9_]{4,})/i;
const EMAIL_RE = /[\w.+-]+@[\w-]+\.[\w.]+/;
const PHONE_RE = /\+?\d[\d\s()-]{8,}\d/g;
const RUSSIAN_LETTERS = /[ыэъёЫЭЪЁ]/; // lang-check: allow

export const squash = (s) => String(s ?? '').replace(/\s+/g, ' ').trim();

const hasPhone = (s) => (String(s).match(PHONE_RE) || []).some((m) => (m.match(/\d/g) || []).length >= 10);
export const hasContactOrLink = (s) => LINK_RE.test(s) || EMAIL_RE.test(s) || hasPhone(s);

/** Why the words cannot go, or null. */
export const textError = (text) => {
  const s = squash(text);
  if (s.length < TEXT_MIN) return 'text_short';
  if (s.length > TEXT_MAX) return 'text_long';
  if (hasContactOrLink(s)) return 'link';
  if (RUSSIAN_LETTERS.test(s)) return 'language';
  return null;
};

export const nameError = (name) => {
  const s = squash(name);
  if (!s) return 'name_missing';
  if (s.length < 2 || s.length > NAME_MAX) return 'name_length';
  if (hasContactOrLink(s)) return 'link';
  if (RUSSIAN_LETTERS.test(s)) return 'language';
  return null;
};

export const signatureError = (s) => {
  const v = squash(s);
  if (!v) return null;
  if (v.length > SIGNATURE_MAX) return 'name_length';
  if (hasContactOrLink(v)) return 'link';
  if (RUSSIAN_LETTERS.test(v)) return 'language';
  return null;
};

/** The first error code of an API answer, as a key of memory.err.*. */
export const errorKeyOf = (error) => {
  // DRF's own throttle answers {detail}, not our codes
  if (error?.status === 429 && !error?.data?.errors) return 'limit_hour';
  if (error?.status === 503 && !error?.data?.errors) return 'busy';
  const data = error?.data || error?.response || error;
  const errors = data?.errors;
  if (errors && typeof errors === 'object') {
    for (const value of Object.values(errors)) {
      const code = Array.isArray(value) ? value[0] : value;
      if (typeof code === 'string' && /^[a-z_]+$/.test(code)) return code;
    }
  }
  return 'network';
};

/** A device id for limits, the same one for every pin from this browser. */
const DEVICE_KEY = 'nb-memory-device';
export const deviceId = () => {
  try {
    let id = localStorage.getItem(DEVICE_KEY);
    if (!id) {
      id = `m_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 10)}`;
      localStorage.setItem(DEVICE_KEY, id);
    }
    return id;
  } catch (e) {
    return '';
  }
};

/** API pin -> the shape the page draws: from/to as [lat, lng]. */
export const toPin = (p) => ({
  ...p,
  kind: 'memory',
  from: [Number(p.from_lat), Number(p.from_lng)],
  to: p.to_lat == null || p.to_lng == null ? null : [Number(p.to_lat), Number(p.to_lng)],
});

/** Pins this browser added stay visible to it even while they wait for a check. */
const MINE_KEY = 'nb-memory-mine';
export const myPins = () => {
  try {
    const list = JSON.parse(localStorage.getItem(MINE_KEY) || '[]');
    return Array.isArray(list) ? list : [];
  } catch (e) {
    return [];
  }
};
const rememberMine = (pin, status) => {
  try {
    const list = myPins().filter((p) => p.id !== pin.id);
    list.unshift({ ...pin, status });
    localStorage.setItem(MINE_KEY, JSON.stringify(list.slice(0, 20)));
  } catch (e) { /* no storage: the pin is still on the server */ }
};

export const memoryAPI = {
  list: async () => {
    const data = await apiRequest('/memory/pins/');
    return { count: Number(data?.count) || 0, pins: (data?.results || []).map(toPin) };
  },
  get: async (id) => toPin(await apiRequest(`/memory/pins/${encodeURIComponent(id)}/`)),
  start: async () => (await apiRequest('/memory/start/'))?.token || '',
  create: async (body) => {
    const data = await apiRequest('/memory/pins/', {
      method: 'POST',
      body,
      headers: { 'X-Device-ID': deviceId() },
    });
    if (data?.pin) rememberMine(data.pin, data.status);
    return { pin: data?.pin ? toPin(data.pin) : null, status: data?.status || 'pending' };
  },
  report: (id, reason = 'other') => apiRequest(`/memory/pins/${encodeURIComponent(id)}/report/`, {
    method: 'POST',
    body: { reason },
    headers: { 'X-Device-ID': deviceId() },
  }),
};
