import { borschMeta, missingBorschMeta, pageMeta, applyMeta, SITE_URL } from './pageMeta';
import { translations, CITY_LABELS } from '../i18n/translations';
import { venueLabel } from '../i18n/venueNames';
import { dishLabel } from '../i18n/dishNames';

const i18nFor = (lang) => ({
  lang,
  t: (key, vars = {}) => {
    const dict = translations[lang];
    const plural = vars.count === 1 && dict[`${key}_one`] ? `${key}_one` : key;
    return Object.entries(vars).reduce((s, [k, v]) => s.split(`{${k}}`).join(String(v)), dict[plural] ?? key);
  },
  venueLabel: (name) => venueLabel(name, lang),
  dishLabel: (name) => dishLabel(name, lang),
  cityLabel: (city) => CITY_LABELS[lang]?.[city] || city,
});
const uk = i18nFor('uk');
const en = i18nFor('en');

const place = { id: 'p1', name: 'Синя Миска', city: 'Чернігів', adress: '17, проспект Садовий, Чернігів, Чернігівська область, 14000' };
const borsch = {
  id_borsch: 'b1', name: 'Борщ з реберцем', place_id: 'p1', place_name: 'Синя Миска', place_city: 'Чернігів',
  overall_rating: '8.0', rating_count: 1, price: '≈180 ₴', weight: '300 g.',
};

describe('сторінка Борщу', () => {
  it('називає страву, заклад і місто, в описі адреса, оцінка й ціна', () => {
    expect(borschMeta({ borsch, place }, uk)).toEqual({
      title: 'Борщ з реберцем у закладі «Синя Миска», Чернігів · Наверни Борщу',
      description: 'Борщ з реберцем у закладі «Синя Миска», 17, проспект Садовий, Чернігів. Оцінка 8 з 10, 1 відгук. Ціна ≈180 грн, порція 300 г. Маршрут і відгуки на мапі Борщу.',
      path: '/borsch/b1',
    });
  });

  it('англійською перекладає страву й місто, кирилиці в заголовку нема', () => {
    const { title } = borschMeta({ borsch, place }, en);
    expect(title).toMatch(/ at .+, Chernihiv · Naverny Borshchu$/);
    expect(title).not.toMatch(/[а-яіїєґ]/i);
  });

  it('без оцінок, ціни й адреси не лишає порожніх місць і нуля', () => {
    const bare = { ...borsch, overall_rating: '—', rating_count: 0, price: '', weight: '' };
    const { description } = borschMeta({ borsch: bare, place: null }, uk);
    expect(description).toBe('Борщ з реберцем у закладі «Синя Миска», Чернігів. Ще без оцінок. Маршрут і відгуки на мапі Борщу.');
  });

  it('два заклади з однаковою назвою в місті розрізняє вулицею', () => {
    const twin = { ...borsch, id_borsch: 'b2', place_id: 'p2', name: 'борщ з реберцем ' };
    const twinPlace = { ...place, id: 'p2', adress: 'вулиця Нова, 2в, Чернігів, Чернігівська область, 14001' };
    const all = [borsch, twin];
    const a = borschMeta({ borsch, place, all }, uk).title;
    const b = borschMeta({ borsch: twin, place: twinPlace, all }, uk).title;
    expect(a).toContain('Чернігів, 17, проспект Садовий ·');
    expect(b).toContain('Чернігів, вулиця Нова, 2в ·');
    expect(borschMeta({ borsch, place, all: [borsch] }, uk).title).not.toContain('проспект');
  });

  it('рекламний хвіст назви й повтор міста в адресі не показує', () => {
    const long = { ...place, name: 'СИНЯ МИСКА - Домашня кухня | Сніданки до 14:00', city: 'Одеса', adress: 'вулиця Нова, 2, Одеса, Одеса, 65000' };
    const meta = borschMeta({ borsch, place: long }, uk);
    expect(meta.title).toBe('Борщ з реберцем у закладі «СИНЯ МИСКА», Одеса · Наверни Борщу');
    expect(meta.description).toContain('вулиця Нова, 2, Одеса. Оцінка');
  });

  it('назву, в якій уже є лапки, у другі не бере', () => {
    const own = { ...place, name: 'Кафе "Миска"' };
    expect(borschMeta({ borsch, place: own }, uk).title).toBe('Борщ з реберцем у закладі Кафе "Миска", Чернігів · Наверни Борщу');
  });
});

describe('решта сторінок', () => {
  const PUBLIC = ['/', '/list', '/help', '/faq', '/app-guide', '/pamyat'];

  it.each([['uk', uk], ['en', en]])('%s: у кожної сторінки зі списку для Google свій заголовок і опис', (_, { t }) => {
    const metas = PUBLIC.map((path) => pageMeta(path, t));
    metas.forEach((meta, i) => {
      expect(meta.path).toBe(PUBLIC[i]);
      expect(meta.title).not.toMatch(/^(meta|memory)\./);
      expect(meta.description).not.toMatch(/^(meta|memory)\./);
    });
    expect(new Set(metas.map((m) => m.title)).size).toBe(PUBLIC.length);
    expect(new Set(metas.map((m) => m.description)).size).toBe(PUBLIC.length);
  });

  it('скісна риска в кінці й спільний пін ведуть на ту саму сторінку', () => {
    expect(pageMeta('/list/', uk.t).path).toBe('/list');
    expect(pageMeta('/pamyat/abc', uk.t).path).toBe('/pamyat');
  });

  it('кабінет і форми лишаються з назвою бренду і без канонічної адреси', () => {
    expect(pageMeta('/profile', uk.t)).toMatchObject({ title: 'Наверни Борщу', path: null });
    expect(missingBorschMeta(uk.t)).toMatchObject({ title: 'Борщ не знайдено · Наверни Борщу', path: null });
  });
});

describe('applyMeta', () => {
  beforeEach(() => { document.head.innerHTML = '<meta name="description" content="static">'; });

  it('міняє наявний опис, а не додає другий, і прибирає канонічну адресу', () => {
    applyMeta({ title: 'Один', description: 'перший', path: '/list' }, 'uk');
    applyMeta({ title: 'Два', description: 'другий', path: '/' }, 'en');
    expect(document.title).toBe('Два');
    expect(document.documentElement.lang).toBe('en');
    expect([...document.querySelectorAll('meta[name="description"]')].map((n) => n.content)).toEqual(['другий']);
    expect([...document.querySelectorAll('link[rel="canonical"]')].map((n) => n.href)).toEqual([`${SITE_URL}/`]);
    applyMeta({ title: 'Три', description: 'третій', path: null }, 'uk');
    expect(document.querySelector('link[rel="canonical"]')).toBeNull();
  });
});
