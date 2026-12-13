import { getDraft, importDraft, updateDraft, deleteDraft, draftIsNew } from './bowlDrafts';
import { ADD_BORSCH_DRAFT_KEY, DRAFT_VERSION, readSessionDraft } from '../components/QuestFlow/sessionDraft';
import { ratingSteps, restoreAnswers } from '../components/QuestFlow/answers';
import { HANDOFF_PARAM } from '../utils/handoffParam';

export { HANDOFF_PARAM };

/**
 * Carrying a completed add flow or a half-finished rating from the browser
 * inside Threads/Instagram to a real one.
 *
 * Google does not sign anybody in from an in-app browser (utils/inAppBrowser),
 * and the answers live in that browser's sessionStorage, which Safari or
 * Chrome cannot see. So the «open in browser» link carries them in one query
 * parameter, and the other browser writes them back before the app renders.
 *
 * Photos are files and do not travel; a bowl or add flow arrives without them.
 *
 * Anybody can write such a link, so what comes in is never trusted:
 *  - one draft only, the rating of the page the link opens (its key comes
 *    from the address, never from the link), so nothing is planted for any
 *    other borshch;
 *  - rebuilt from the known fields, so nothing malformed reaches storage;
 *  - a bowl only for a venue and a borshch the map already has, with their
 *    names read from the map, not from the link (bowlDrafts.importDraft);
 *  - and it never goes out unseen: ratings are summarised before send; an add
 *    flow restarts at its factual fields and then shows the rating summary.
 */
const VERSION = 2;
// The whole address, not just the parameter: nginx refuses a request line
// over 8k, and in-app browsers and messengers choke on long links sooner.
export const MAX_URL = 6000;
// what the comment screen lets anybody type (QuestFlow's textarea)
const COMMENT_MAX = 1000;
const ID = /^[A-Za-z0-9_-]{1,64}$/;

// UTF-8 by way of percent-encoding: comments are Ukrainian, btoa is Latin-1
const toBase64Url = (text) =>
  btoa(encodeURIComponent(text).replace(/%([0-9A-F]{2})/g, (_, h) => String.fromCharCode(parseInt(h, 16))))
    .replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');

const fromBase64Url = (value) => {
  const b64 = value.replace(/-/g, '+').replace(/_/g, '/');
  const bin = atob(b64 + '='.repeat((4 - (b64.length % 4)) % 4));
  return decodeURIComponent(Array.from(bin, (c) => `%${c.charCodeAt(0).toString(16).padStart(2, '0')}`).join(''));
};

const session = () => {
  try {
    return window.sessionStorage;
  } catch (e) {
    return null;
  }
};

const isPlainObject = (v) => Boolean(v) && typeof v === 'object' && !Array.isArray(v);

/**
 * The draft a page holds. Ratings and bowls are keyed by their id; adding a
 * borshch uses one fixed session key and carries a separately sanitised venue.
 */
export const pageDraft = (pathname) => {
  if (/^\/add-borsch\/select-place\/[^/]+\/?$/.test(pathname || '')) {
    return { key: ADD_BORSCH_DRAFT_KEY, kind: 'add', id: null };
  }
  let m = /^\/borsch\/([^/]+)\/evaluations\/?$/.exec(pathname || '');
  let kind = 'rate';
  if (!m) {
    m = /^\/bowl\/([^/]+)\/rate\/?$/.exec(pathname || '');
    kind = 'bowl';
  }
  if (!m) return null;
  let id;
  try {
    id = decodeURIComponent(m[1]);
  } catch (e) {
    return null;
  }
  if (!ID.test(id)) return null;
  return { key: `nb:quest-draft:${kind}:${id}`, kind, id };
};

/**
 * In the receiving browser the photos never come along, so the rating there
 * always opens with its photo screen: photo, the rating screens, the comment.
 * EvaluationsPage clamps again for the screens it really has.
 */
const commentStep = () => 1 + ratingSteps().length;
const addFactsStep = () => 1 + ratingSteps().length;
const text = (value, max) => typeof value === 'string' ? Array.from(value.trim()).slice(0, max).join('') : '';
const finite = (value, lo, hi) => Number.isFinite(Number(value)) && Number(value) >= lo && Number(value) <= hi
  ? Number(value)
  : null;
const MEAT_TYPES = new Set(["Без м'яса", 'Курка', 'Свинина', 'Яловичина', 'Інше']);

/**
 * Who handed the page over, for the funnel in PostHog (NAV-249): the tap in
 * the app's browser, the arrival here, the save after signing in. Nothing in
 * it reaches the page or the server, only analytics, and it is rebuilt from
 * known values like everything else in the link.
 *  - id: one per sign-in panel, the same in every link it makes;
 *  - source: the app (utils/inAppBrowser), lower case, or «webview»;
 *  - kind: what the page holds, a rating (`rate`), a bowl, an added borshch
 *    (`add`), or `none`;
 *  - via: the «Open in Safari» button, «Copy link», or the address the app's
 *    own ⋯ menu opens;
 *  - ph: the PostHog id of the visitor in the app's browser, so that both
 *    browsers count as one person (analytics.linkHandoffVisitor);
 *  - at: when the link was made, in seconds. A link copied from the address
 *    can be pasted anywhere and opened by somebody else days later; only a
 *    fresh one joins the two visitors (HANDOFF_FRESH_S).
 */
const META_SOURCES = new Set(['threads', 'instagram', 'facebook', 'tiktok', 'linkedin', 'snapchat', 'line', 'webview']);
const META_KINDS = new Set(['rate', 'bowl', 'add', 'none']);
const META_VIA = new Set(['open', 'copy', 'address']);
const META_ID = /^[A-Za-z0-9_-]{6,40}$/;
const META_PH = /^[A-Za-z0-9_-]{8,64}$/;
export const HANDOFF_FRESH_S = 60 * 60;

export const sanitizeMeta = (raw) => {
  if (!isPlainObject(raw) || typeof raw.id !== 'string' || !META_ID.test(raw.id)) return null;
  return {
    id: raw.id,
    source: META_SOURCES.has(raw.source) ? raw.source : 'webview',
    kind: META_KINDS.has(raw.kind) ? raw.kind : 'none',
    via: META_VIA.has(raw.via) ? raw.via : 'address',
    ...(typeof raw.ph === 'string' && META_PH.test(raw.ph) ? { ph: raw.ph } : {}),
    ...(Number.isSafeInteger(raw.at) && raw.at > 0 ? { at: raw.at } : {}),
  };
};

/** Seconds since the link was made, or null when it does not say. */
export const handoffAge = (meta, now = Date.now()) => (
  meta && Number.isSafeInteger(meta.at) ? Math.round(now / 1000) - meta.at : null
);

/** What a page is, for the funnel: the kind of its draft, or `none`. */
export const handoffKind = (pathname = window.location.pathname) => pageDraft(pathname)?.kind || 'none';

/** A complete add flow rebuilt from known fields. No server ids or progress
 * cross browsers: a link must never choose an existing record or resume a
 * partially written transaction on somebody else's account. */
export const sanitizeAddDraft = (raw) => {
  if (!isPlainObject(raw) || !isPlainObject(raw.values) || !isPlainObject(raw.context) || !isPlainObject(raw.context.place)) return null;
  const p = raw.context.place;
  const name = text(p.name, 80);
  const city = text(raw.context.city, 100);
  const lat = finite(p.location?.lat, -90, 90);
  const lng = finite(p.location?.lng, -180, 180);
  if (!name || !city || lat === null || lng === null) return null;

  const values = {
    ...restoreAnswers(raw.values),
    meatType: MEAT_TYPES.has(raw.values.meatType) ? raw.values.meatType : null,
    name: text(raw.values.name, 80),
    price: text(String(raw.values.price ?? ''), 12),
    weight: text(String(raw.values.weight ?? ''), 12),
    comment: text(raw.values.comment, COMMENT_MAX),
    photos: [],
  };
  if (!values.overall || !values.meatType || !values.name || !(Number(values.price) > 0) || !(Number(values.weight) > 0)) return null;

  return {
    version: DRAFT_VERSION,
    // The rating is summarised before send; the venue title stays above it.
    // Start at the first factual field so every hidden value from the
    // untrusted link (meat, name, price, weight) is shown before sign-in.
    step: addFactsStep(),
    values,
    context: {
      place: {
        name,
        type: text(p.type, 80),
        location: { lat, lng },
        // External ids in a URL are untrusted too. This flag makes submission
        // create/deduplicate by the visible name and coordinates instead of a
        // hidden Google id or the legacy global name search.
        handoff: true,
      },
      street: text(raw.context.street, 200),
      city,
      country: text(raw.context.country, 100),
    },
    handoff: true,
  };
};

/**
 * A carried draft rebuilt from the fields a rating has, or null when there is
 * nothing in it worth writing. Whatever else the link holds stays behind.
 */
export const sanitizeDraft = (raw) => {
  if (!isPlainObject(raw)) return null;
  const answers = restoreAnswers(isPlainObject(raw.answers) ? raw.answers : null);
  const comment = typeof raw.comment === 'string' ? Array.from(raw.comment).slice(0, COMMENT_MAX).join('') : '';
  const answered = Object.values(answers).some((v) => v !== null && v !== undefined);
  if (!answered && !comment.trim()) return null;
  const step = Number.isInteger(raw.step) ? Math.min(Math.max(raw.step, 0), commentStep()) : 0;
  return { version: DRAFT_VERSION, step, values: { answers, comment }, handoff: true };
};

// only what was answered: the link stays short
const packDraft = (saved) => {
  const answers = Object.fromEntries(
    Object.entries(restoreAnswers(saved?.values?.answers)).filter(([, v]) => v !== null && v !== undefined)
  );
  const comment = typeof saved?.values?.comment === 'string' ? saved.values.comment : '';
  if (!Object.keys(answers).length && !comment.trim()) return null;
  return { step: Number.isInteger(saved.step) ? saved.step : 0, answers, comment };
};

/**
 * What this page would lose by moving to another browser, or null. A bowl of
 * a venue or a borshch the map does not have yet does not travel (the other
 * browser would refuse it), so a bowl page with one has nothing to carry.
 */
export const collectHandoff = (pathname = window.location.pathname) => {
  const target = pageDraft(pathname);
  if (!target) return null;
  const saved = readSessionDraft(target.key);
  if (target.kind === 'add') {
    const add = sanitizeAddDraft(saved);
    return add ? { v: VERSION, add } : null;
  }
  const draft = packDraft(saved);
  if (!draft) return null;
  if (target.kind === 'rate') return { v: VERSION, draft };
  const bowl = getDraft(target.id);
  if (!bowl || draftIsNew(bowl)) return null;
  return {
    v: VERSION,
    draft,
    bowl: {
      id: bowl.id,
      createdAt: bowl.createdAt,
      place: { id: bowl.place.id },
      borsch: { id: bowl.borsch.id },
      photoMode: bowl.photoMode,
    },
  };
};

/** Does this page have answers that a link would carry? Drives the in-app panel. */
export const canHandoff = (pathname = window.location.pathname) => {
  try {
    return Boolean(collectHandoff(pathname));
  } catch (e) {
    return false;
  }
};

/**
 * This page's address with its answers in it. Without anything to carry, the
 * plain address: the person still gets to a browser that can sign in.
 *
 * The whole address stays within `maxLength`. A rating never fills that by
 * itself, so what does is somebody else's: the other query parameters go
 * first (an ad click id, say), and only then is the comment cut, from the
 * end. The answers always travel.
 *
 * `meta` (sanitizeMeta) rides along for the funnel. A page with nothing to
 * carry keeps its plain address all the same: there the person starts over,
 * and the funnel is about what travels.
 */
export const handoffUrl = (href = window.location.href, { maxLength = MAX_URL, meta = null } = {}) => {
  const url = new URL(href);
  url.searchParams.delete(HANDOFF_PARAM);
  let payload = null;
  try {
    payload = collectHandoff(url.pathname);
  } catch (e) {
    payload = null;
  }
  if (!payload) return url.toString();
  const m = sanitizeMeta(meta);
  if (m) payload = { ...payload, m };

  const payloadComment = payload.add ? payload.add.values.comment : payload.draft.comment;
  const build = (base, comment) => {
    const next = new URL(base.toString());
    const body = payload.add
      ? { ...payload, add: { ...payload.add, values: { ...payload.add.values, comment } } }
      : { ...payload, draft: { ...payload.draft, comment } };
    next.searchParams.set(HANDOFF_PARAM, toBase64Url(JSON.stringify(body)));
    return next.toString();
  };
  const fits = (s) => s.length <= maxLength;

  const full = build(url, payloadComment);
  if (fits(full)) return full;

  const bare = new URL(url.toString());
  bare.search = '';
  const plain = build(bare, payloadComment);
  if (fits(plain)) return plain;

  // the longest start of the comment that fits (by characters, not halves of one)
  const chars = Array.from(payloadComment);
  let lo = 0;
  let hi = chars.length;
  while (lo < hi) {
    const mid = Math.ceil((lo + hi) / 2);
    if (fits(build(bare, chars.slice(0, mid).join('')))) lo = mid;
    else hi = mid - 1;
  }
  return build(bare, chars.slice(0, lo).join(''));
};

/**
 * Names of a carried bowl's venue and borshch, from the map by the borshch's
 * id. A borshch the map does not have (404) takes the bowl with it: a link
 * may hand over a bowl only for what is already on the map.
 */
const resolveBowl = async (bowlId, borschId, lookupBorsch) => {
  try {
    const b = await lookupBorsch(borschId);
    if (!b || String(b.id_borsch) !== borschId) return;
    updateDraft(bowlId, {
      place: { id: b.place_id ? String(b.place_id) : getDraft(bowlId)?.place?.id || null, name: b.place_name || '', city: b.place_city || '' },
      borsch: { id: borschId, name: b.name || '' },
    });
  } catch (e) {
    if (e?.status === 404) await deleteDraft(bowlId);
  }
};

/**
 * Run once from src/index.js, before React reads anything: writes the carried
 * rating back and takes the parameter out of the address, so it is neither
 * shared nor recorded. A draft this browser already has wins: it is newer
 * than a link. A value that cannot be read writes nothing.
 *
 * lookupBorsch(id) reads a borshch from the map (borschAPI.getById), for the
 * names of a carried bowl.
 *
 * Returns what was restored, for the analytics event, or null. With the
 * funnel's `meta` in the link, the result carries it, and so does the draft
 * written (`handoffMeta`), for the save that may follow (trackHandoffSaved).
 */
export const applyHandoff = ({ lookupBorsch = null, now = Date.now() } = {}) => {
  let url;
  try {
    url = new URL(window.location.href);
  } catch (e) {
    return null;
  }
  const raw = url.searchParams.get(HANDOFF_PARAM);
  if (raw === null) return null;
  url.searchParams.delete(HANDOFF_PARAM);
  try {
    window.history.replaceState(window.history.state, '', `${url.pathname}${url.search}${url.hash}`);
  } catch (e) { /* the address keeps the parameter; harmless */ }

  // longer than any link this app makes
  if (raw.length > MAX_URL) return null;
  let payload;
  try {
    payload = JSON.parse(fromBase64Url(raw));
  } catch (e) {
    return null;
  }
  if (!isPlainObject(payload) || payload.v !== VERSION) return null;

  const meta = sanitizeMeta(payload.m);
  const result = (drafts, bowl) => (meta ? { drafts, bowl, meta } : { drafts, bowl });
  const withMeta = (draft) => (meta ? { ...draft, handoffMeta: meta } : draft);

  const target = pageDraft(url.pathname);
  const store = session();
  if (!target || !store) return result(0, false);
  if (readSessionDraft(target.key)) return result(0, false);

  if (target.kind === 'add') {
    const add = sanitizeAddDraft(payload.add);
    if (!add) return result(0, false);
    try {
      store.setItem(target.key, JSON.stringify(withMeta(add)));
    } catch (e) {
      return result(0, false);
    }
    return result(1, false);
  }

  const draft = sanitizeDraft(payload.draft);
  if (!draft) return result(0, false);
  let bowl = false;
  if (target.kind === 'bowl') {
    const had = getDraft(target.id, now);
    if (!had) {
      const carried = isPlainObject(payload.bowl) && payload.bowl.id === target.id
        ? importDraft(payload.bowl, now)
        : null;
      // answers for a bowl this browser does not have would land nowhere
      if (!carried) return result(0, false);
      bowl = true;
      if (lookupBorsch) resolveBowl(carried.id, carried.borsch.id, lookupBorsch);
    }
  }

  try {
    store.setItem(target.key, JSON.stringify(withMeta(draft)));
  } catch (e) {
    return result(0, bowl);
  }
  return result(1, bowl);
};

/**
 * The last step of the funnel: a carried draft has just been saved on the
 * server. Call before the draft is cleared; a draft that did not come by a
 * link with `meta` sends nothing. `track` is analytics.track, passed in so
 * this module stays free of the SDK.
 */
export const trackHandoffSaved = (key, track, extra = {}) => {
  const meta = sanitizeMeta(readSessionDraft(key)?.handoffMeta);
  if (!meta) return false;
  track('handoff_saved', {
    handoff_id: meta.id,
    handoff_source: meta.source,
    handoff_kind: meta.kind,
    handoff_via: meta.via,
    ...extra,
  });
  return true;
};
