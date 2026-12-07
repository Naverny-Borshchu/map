/**
 * Place search for the memory map: «звідки родом» and «де варите тепер».
 *
 * Ukraine comes from GeoNames (Ukrainian names only where GeoNames marks them
 * uk), split by the first letter into public/memory/places/p-<hex>.json so a
 * search loads one small file, not 27 000 places. The world is one file of big
 * cities from Natural Earth, without russia. Both are built by
 * frontend/scripts/memory-data.py.
 *
 * A Ukrainian entry: [name uk, name en, lat, lng, region code, weight]
 * A world entry:     [name uk, name en, lat, lng, country uk, country en, weight]
 */

const BASE = `${process.env.PUBLIC_URL || ''}/memory`;

/** GeoNames admin1 codes of Ukraine -> the oblast, as people say it. */
export const REGIONS = {
  '01': ['Черкаська обл.', 'Cherkasy Oblast'],
  '02': ['Чернігівська обл.', 'Chernihiv Oblast'],
  '03': ['Чернівецька обл.', 'Chernivtsi Oblast'],
  '04': ['Дніпропетровська обл.', 'Dnipropetrovsk Oblast'],
  '05': ['Донецька обл.', 'Donetsk Oblast'],
  '06': ['Івано-Франківська обл.', 'Ivano-Frankivsk Oblast'],
  '07': ['Харківська обл.', 'Kharkiv Oblast'],
  '08': ['Херсонська обл.', 'Kherson Oblast'],
  '09': ['Хмельницька обл.', 'Khmelnytskyi Oblast'],
  '10': ['Кіровоградська обл.', 'Kirovohrad Oblast'],
  '11': ['АР Крим', 'Crimea'],
  '12': ['Київ', 'Kyiv'],
  '13': ['Київська обл.', 'Kyiv Oblast'],
  '14': ['Луганська обл.', 'Luhansk Oblast'],
  '15': ['Львівська обл.', 'Lviv Oblast'],
  '16': ['Миколаївська обл.', 'Mykolaiv Oblast'],
  '17': ['Одеська обл.', 'Odesa Oblast'],
  '18': ['Полтавська обл.', 'Poltava Oblast'],
  '19': ['Рівненська обл.', 'Rivne Oblast'],
  '20': ['Севастополь', 'Sevastopol'],
  '21': ['Сумська обл.', 'Sumy Oblast'],
  '22': ['Тернопільська обл.', 'Ternopil Oblast'],
  '23': ['Вінницька обл.', 'Vinnytsia Oblast'],
  '24': ['Волинська обл.', 'Volyn Oblast'],
  '25': ['Закарпатська обл.', 'Zakarpattia Oblast'],
  '26': ['Запорізька обл.', 'Zaporizhzhia Oblast'],
  '27': ['Житомирська обл.', 'Zhytomyr Oblast'],
};

export const normalize = (s) => String(s || '')
  .toLowerCase()
  .replace(/[ʼ’‘`]/g, "'")
  .replace(/\s+/g, ' ')
  .trim();

const cache = new Map();
const loadJson = (url) => {
  if (!cache.has(url)) {
    cache.set(url, fetch(url).then((r) => (r.ok ? r.json() : [])).catch(() => {
      cache.delete(url); // a network blip must not poison the search for good
      return [];
    }));
  }
  return cache.get(url);
};

const chunkUrl = (q) => `${BASE}/places/p-${normalize(q).codePointAt(0).toString(16)}.json`;

/** A place the form can use: what to show and where it is. */
export const ukrainePlace = (e, lang = 'uk') => {
  const region = REGIONS[e[4]];
  const name = lang === 'en' ? e[1] : e[0];
  return {
    key: `ua:${e[0]}:${e[2]}:${e[3]}`,
    name,
    hint: region ? region[lang === 'en' ? 1 : 0] : '',
    ll: [e[2], e[3]],
    weight: e[5],
  };
};

export const worldPlace = (e, lang = 'uk') => ({
  key: `w:${e[1]}:${e[2]}:${e[3]}`,
  name: lang === 'en' ? e[1] : e[0],
  hint: lang === 'en' ? e[5] : e[4],
  ll: [e[2], e[3]],
  weight: e[6],
});

const matches = (q) => (e) => normalize(e[0]).startsWith(q) || normalize(e[1]).startsWith(q);

/** Up to `limit` places whose name starts with the query. */
export const searchPlaces = async (query, { lang = 'uk', world = false, limit = 8 } = {}) => {
  const q = normalize(query);
  if (q.length < 2) return [];
  const [ua, all] = await Promise.all([
    loadJson(chunkUrl(q)),
    world ? loadJson(`${BASE}/world.json`) : Promise.resolve([]),
  ]);
  const found = [
    ...ua.filter(matches(q)).map((e) => ukrainePlace(e, lang)),
    ...all.filter(matches(q)).map((e) => worldPlace(e, lang)),
  ];
  found.sort((a, b) => b.weight - a.weight);
  return found.slice(0, limit);
};

/** For tests: forget loaded files. */
export const _resetPlacesCache = () => cache.clear();
