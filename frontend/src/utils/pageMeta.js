import { formatGrade, hasRating } from './rating';
import { priceLabel, weightLabel } from './price';

/**
 * Заголовок, опис і канонічна адреса сторінки. Google підписує результат саме
 * ними, а до NAV-275 усі 292 сторінки мапи звалися однаково, «Наверни Борщу»,
 * тож у пошуку один заклад від іншого не відрізнявся.
 *
 * Канонічна адреса завжди продова: map1 у пошук не йде.
 */
export const SITE_URL = 'https://map.navernyborshchu.com';

/** Сторінки зі списку для Google (scripts/generate-sitemap.mjs), крім Борщів. */
const PAGES = {
  '/': { title: 'meta.home.title', text: 'meta.home.text' },
  '/list': { title: 'meta.list.title', text: 'meta.list.text' },
  '/help': { title: 'meta.help.title', text: 'meta.help.text' },
  '/faq': { title: 'meta.faq.title', text: 'meta.faq.text' },
  '/app-guide': { title: 'meta.guide.title', text: 'meta.guide.text' },
  '/pamyat': { title: 'memory.metaTitle', text: 'memory.lead' },
};

const cleanPath = (pathname) => pathname.replace(/\/+$/, '') || '/';

/** Кабінет, вхід, форми, стіл: у пошуку їм нічого робити, лишається бренд. */
const plain = (t) => ({ title: t('brand.name'), description: t('meta.home.text'), path: null });

export const pageMeta = (pathname, t) => {
  const path = cleanPath(pathname);
  // спільний пін (/pamyat/:id) показує ту саму мапу памʼяті
  const key = path.startsWith('/pamyat/') ? '/pamyat' : path;
  const page = PAGES[key];
  return page ? { title: t(page.title), description: t(page.text), path: key } : plain(t);
};

/** «17, проспект Миру, Чернігів, Чернігівська область, 14000» без області й індексу. */
const addressParts = (address) => String(address || '')
  .split(',')
  .map((part) => part.trim())
  .filter((part) => part && !/^\d{5}$/.test(part) && !/область$/i.test(part) && part !== 'Україна')
  .filter((part, i, parts) => part !== parts[i - 1]); // «Одеса, Одеса»: місто й округ

const sameText = (a, b) => String(a || '').trim().toLowerCase() === String(b || '').trim().toLowerCase();

/** Заклади однієї мережі в одному місті з однаковою назвою страви. */
const hasTwin = (borsch, all) => all.some((other) => String(other.id_borsch) !== String(borsch.id_borsch)
  && sameText(other.place_name, borsch.place_name)
  && sameText(other.place_city, borsch.place_city)
  && sameText(other.name, borsch.name));

/** «СТАРИЙ МЛИН - Музейна ресторація | Сніданки до 14:00»: у заголовок іде сама назва. */
const shortName = (name) => (name.length > 40 ? name.split(/ [|-] /)[0].trim() || name : name);

/** Назва в лапках, крім тих, у яких лапки вже є: «Ресто-кафе "LUMIE"» читається гірше. */
const quoted = (name, lang) => (lang === 'uk' && !/["«»“”„]/.test(name) ? `«${name}»` : name);

const lowerFirst = (text) => text.charAt(0).toLowerCase() + text.slice(1);

export const borschMeta = ({ borsch, place, all = [] }, { t, lang, venueLabel, dishLabel, cityLabel }) => {
  const dish = dishLabel(borsch.name) || t('meta.borsch.dish');
  const name = place?.name || borsch.place_name || '';
  const storedCity = place?.city || borsch.place_city;
  const city = cityLabel(storedCity);
  const address = addressParts(place?.address || place?.adress);
  // вулиця з номером: перші дві частини адреси до назви міста
  const street = address.filter((part) => part !== storedCity).slice(0, 2).join(', ');
  const where = [city, hasTwin(borsch, all) && street].filter(Boolean).join(', ');
  const vars = { dish, place: quoted(venueLabel(shortName(name)), lang) };

  const price = priceLabel(borsch.price, t);
  const weight = weightLabel(borsch.weight, t);
  const facts = [
    price && `${t('borsch.price')} ${price}`,
    weight && `${t('borsch.portion')} ${weight}`,
  ].filter(Boolean).map((fact, i) => (i ? lowerFirst(fact) : fact)).join(', ');

  const description = [
    `${t('meta.borsch.at', vars)}, ${address.join(', ') || city}.`,
    hasRating(borsch.overall_rating)
      ? `${t('meta.borsch.rated', { grade: formatGrade(borsch.overall_rating) })}, ${t('card.reviewCount', { count: borsch.rating_count })}.`
      : `${t('card.noRatings')}.`,
    facts && `${facts}.`,
    t('meta.borsch.tail'),
  ].filter(Boolean).join(' ');

  return {
    title: `${t('meta.borsch.at', vars)}, ${where} · ${t('brand.name')}`,
    description,
    path: `/borsch/${borsch.id_borsch}`,
  };
};

/** Посилання на Борщ, якого вже нема: канонічної адреси в такої сторінки нема теж. */
export const missingBorschMeta = (t) => ({ ...plain(t), title: `${t('borsch.notFound')} · ${t('brand.name')}` });

const upsert = (selector, create, attribute, value) => {
  let node = document.head.querySelector(selector);
  if (!value) {
    if (node) node.remove();
    return;
  }
  if (!node) {
    node = create();
    document.head.appendChild(node);
  }
  node.setAttribute(attribute, value);
};

export const applyMeta = ({ title, description, path }, lang) => {
  document.title = title;
  document.documentElement.setAttribute('lang', lang);
  upsert('meta[name="description"]', () => {
    const node = document.createElement('meta');
    node.setAttribute('name', 'description');
    return node;
  }, 'content', description);
  upsert('link[rel="canonical"]', () => {
    const node = document.createElement('link');
    node.setAttribute('rel', 'canonical');
    return node;
  }, 'href', path && `${SITE_URL}${path}`);
};
