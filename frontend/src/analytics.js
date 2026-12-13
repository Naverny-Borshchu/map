// Повна збірка, не «slim». Slim важить на 46 кБ gzip менше, але вона не
// просто відкладає автозахоплення кліків, запис сесій і теплокарти — вона їх
// не має взагалі й нічого не підвантажує. Перевірено живою сесією на map1:
// зі slim у проєкт приходили самі лише $pageview.
import posthog from 'posthog-js';
import { withoutHandoff } from './utils/handoffParam';

/**
 * Аналітика (PostHog).
 *
 * Ключ проєкту публічний — це write-only токен, який однаково їде в бандлі до
 * кожного браузера, тож тримати його в репозиторії безпечно; секретом тут є
 * лише особистий API-ключ, якого в фронтенді нема.
 *
 * Інжест іде не на posthog.com, а на наш власний шлях /kastrulia/ (nginx
 * проксює його далі). Причина проста: блокувальники реклами ріжуть запити на
 * домени аналітики за назвою, і без проксі частина візитів просто не існує
 * в даних. Шлях навмисно не схожий на «аналітику» з тієї ж причини.
 */
const KEY = process.env.REACT_APP_POSTHOG_KEY;

// map і map1 шлють в один проєкт. Щоб дашборди прода не рахували наші ж
// перевірки на map1, кожна подія несе `site`, а фільтр внутрішніх юзерів
// у PostHog відкидає map1.
const SITE = process.env.REACT_APP_SITE || 'map';

const apiHost = () =>
  process.env.REACT_APP_POSTHOG_HOST ||
  `${window.location.origin}/kastrulia`;

let ready = false;

/**
 * Поки на екрані панель вбудованого браузера, в адресі лежить nb_handoff
 * (services/handoff): там відповіді й коментар людини. У події, профілі й
 * записи сесій він не йде.
 */
const scrubBag = (bag) => {
  if (!bag || typeof bag !== 'object') return bag;
  const out = { ...bag };
  Object.keys(out).forEach((k) => { out[k] = withoutHandoff(out[k]); });
  return out;
};

export function scrubHandoff(event) {
  if (!event || typeof event !== 'object') return event;
  return {
    ...event,
    properties: scrubBag(event.properties),
    ...(event.$set ? { $set: scrubBag(event.$set) } : {}),
    ...(event.$set_once ? { $set_once: scrubBag(event.$set_once) } : {}),
  };
}

/** Викликається один раз зі src/index.js. Без ключа — повний no-op. */
export function initAnalytics() {
  if (ready || !KEY) return;

  posthog.init(KEY, {
    api_host: apiHost(),
    // Посилання «відкрити в PostHog» з тулбара мають вести на сам PostHog,
    // а не на наш проксі.
    ui_host: 'https://eu.posthog.com',
    // Переглядів сторінок SDK сам не рахує: у SPA перехід між маршрутами не
    // перезавантажує документ, тож $pageview шлемо вручну з App.js.
    capture_pageview: false,
    capture_pageleave: true,
    person_profiles: 'always',
    // Одна людина, яка прийшла з лендінгу в апку, має лишитись однією людиною:
    // кука живе на домені другого рівня.
    cross_subdomain_cookie: true,
    persistence: 'localStorage+cookie',
    // Політика приватності обіцяє, що сигнал Do Not Track ми поважаємо —
    // за замовчуванням SDK на нього не дивиться.
    respect_dnt: true,
    session_recording: {
      maskAllInputs: true,
    },
    get_current_url: (href) => withoutHandoff(href),
    before_send: scrubHandoff,
  });

  posthog.register({ site: SITE });
  ready = true;
}

/** Подія продукту. Мовчки нічого не робить, поки аналітика не піднялась. */
export function track(event, properties) {
  if (!ready) return;
  posthog.capture(event, properties);
}

/** Перегляд сторінки — окремо, бо його шле роутер, а не код фічі. */
export function trackPageview() {
  if (!ready) return;
  posthog.capture('$pageview');
}

/** Анонімний id цього браузера в PostHog, або null, поки аналітика не піднялась. */
export function distinctId() {
  if (!ready) return null;
  try {
    return posthog.get_distinct_id?.() || null;
  } catch (e) {
    return null;
  }
}

/**
 * Значення feature flag з PostHog: true/false, або undefined, поки прапори не
 * завантажились чи аналітики нема (тоді діє поведінка за замовчуванням).
 */
export function featureFlag(key) {
  if (!ready) return undefined;
  try {
    return posthog.isFeatureEnabled?.(key);
  } catch (e) {
    return undefined;
  }
}

/** Викликати cb, коли прапори (пере)завантажились. Повертає відписку. */
export function onFeatureFlags(cb) {
  if (!ready) return () => {};
  try {
    const off = posthog.onFeatureFlags?.(() => cb());
    return typeof off === 'function' ? off : () => {};
  } catch (e) {
    return () => {};
  }
}

/**
 * Людина перейшла з браузера всередині Threads/Instagram у Safari чи Chrome
 * (services/handoff): для PostHog це два різні браузери, тобто дві різні
 * людини, і воронка «клік → прибув → збережено» рвалася б на другому кроці.
 * alias склеює їх в одну, але лише поки цей браузер анонімний: акаунт, у
 * який тут уже увійшли, чужим id з посилання не перезаписується. Сам id
 * приходить у посиланні, яке може написати будь-хто, тож гірше, ніж
 * склеєна аналітика двох анонімів, з ним статися нічого не може.
 */
export function linkHandoffVisitor(id) {
  if (!ready || !id) return false;
  try {
    if (posthog.get_property?.('$user_state') === 'identified') return false;
    if (id === posthog.get_distinct_id?.()) return false;
    posthog.alias(id);
    return true;
  } catch (e) {
    return false;
  }
}

/**
 * Привʼязати події до акаунта. Викликати лише там, де вхід реально стався:
 * identify з випадковим id склеїть чужі сесії в одну людину.
 */
export function identifyUser(user) {
  if (!ready || !user) return;
  const id = user.id ?? user.pk ?? user.user_id ?? user.email;
  if (!id) return;

  posthog.identify(String(id), {
    email: user.email || undefined,
    name: user.name || user.full_name || user.username || undefined,
  });
}

/**
 * Куди дивитись, щоб побачити ваду на власні очі.
 *
 * Запис сесії вже вмикається в initAnalytics, тож замість скриншоту (який
 * показує один кадр і не каже, що людина робила до нього) звіт несе посилання
 * на реплей. `timestampLookBack` відмотує програвач трохи НАЗАД від кліку:
 * момент, що спричинив скаргу, має бути ще на екрані, а не вже позаду.
 */
export function replayPointer() {
  const empty = { replayUrl: null, sessionId: null, distinctId: null };
  if (!ready) return empty;
  try {
    return {
      replayUrl: posthog.get_session_replay_url?.({ withTimestamp: true, timestampLookBack: 30 }) ?? null,
      sessionId: posthog.get_session_id?.() ?? null,
      distinctId: posthog.get_distinct_id?.() ?? null,
    };
  } catch (e) {
    return empty;
  }
}

/**
 * Те, що людина не напише сама, але без чого звіт не відтворити: де вона була,
 * на чому і що бачила. Збирається мовчки — питати про це у формі означало б
 * просити користувача виконати роботу браузера.
 */
export function bugContext() {
  const nav = typeof navigator === 'undefined' ? {} : navigator;
  const loc = typeof window === 'undefined' ? {} : window.location;
  let lang = null;
  try { lang = localStorage.getItem('lang'); } catch (e) { /* приватний режим */ }
  return {
    path: loc.pathname || null,
    search: withoutHandoff(loc.search || '') || null,
    lang,
    site: SITE,
    viewport: typeof window === 'undefined' ? null : `${window.innerWidth}x${window.innerHeight}`,
    userAgent: nav.userAgent || null,
    online: nav.onLine ?? null,
    at: new Date().toISOString(),
  };
}

/**
 * Чи справді подія кудись поїде.
 *
 * `track` мовчки нічого не робить без ключа, а PostHog сам відкидає події,
 * коли людина увімкнула Do Not Track (ми його поважаємо, див. initAnalytics)
 * або коли блокувальник не дав SDK піднятись. Для більшості подій це
 * правильна поведінка — не падати. Для скарги ні: подякувати за повідомлення,
 * якого ніхто не отримав, гірше, ніж чесно сказати «не дійшло».
 */
function capturing() {
  if (!ready) return false;
  try {
    return !posthog.has_opted_out_capturing?.();
  } catch (e) {
    return false;
  }
}

/**
 * Звіт про ваду. Повертає посилання на реплей, щоб екран подяки міг показати
 * людині, що саме поїхало — і `delivered`, щоб той екран не брехав.
 */
export function reportBug(message) {
  const replay = replayPointer();
  const payload = { message, ...bugContext(), ...replay };
  track('bug_report', payload);
  return { ...payload, delivered: capturing() };
}

/**
 * Скарга на сам заклад: зачинився або переїхав.
 *
 * Окрема подія, а не `bug_report`, бо це не поломка застосунку, а застаріла
 * реальність: у день запуску двоє людей одразу написали про це в чат — одна
 * бачила на мапі місця, що не працюють уже кілька років, інший знайшов
 * заклад, який переїхав з-під купола у двори. Обидва мали куди написати лише
 * тому, що знали автора особисто.
 *
 * `reason` тримаємо окремим полем ('closed' | 'moved'), щоб такі сигнали
 * можна було рахувати й сортувати, не вичитуючи вільний текст.
 */
export function reportVenue({ reason, note = '', placeId = null, placeName = null, borschId = null }) {
  const payload = {
    reason,
    note,
    place_id: placeId,
    place_name: placeName,
    borsch_id: borschId,
    ...bugContext(),
    ...replayPointer(),
  };
  track('venue_report', payload);
  return { ...payload, delivered: capturing() };
}

/** Вихід з акаунта: далі це вже інша (анонімна) людина. */
export function resetAnalytics() {
  if (!ready) return;
  posthog.reset();
}
