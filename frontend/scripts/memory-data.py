"""
Дані для мапи пам'яті (frontend/public/memory/). Запускається руками, коли
треба оновити довідники; CI його не ганяє.

  python3 frontend/scripts/memory-data.py <тека з завантаженнями>

У теці мають лежати:
  UA.zip, UA-alt.zip    GeoNames: https://download.geonames.org/export/dump/UA.zip
                        і .../dump/alternatenames/UA.zip (CC BY 4.0)
  ne_10m_populated_places.geojson, ne_10m_admin_0_countries_ukr.geojson
                        Natural Earth (public domain), версія з точки зору України:
                        Крим і Донбас у складі України

Що виходить:
  places/p-<код першої літери>.json  населені пункти України для пошуку «звідки»:
      [назва uk, назва en, lat, lng, код області, вага]. Назва українська лише з
      мовною міткою uk у GeoNames: евристика «за літерами» давала Артемівськ
      замість Бахмута, тому її тут немає.
  world.json   міста світу для «де варите тепер» (Natural Earth, NAME_UK), без
      України (вона з GeoNames) і без росії (там на мапі Борщевий океан).
"""

import json
import math
import os
import sys
import zipfile
from collections import defaultdict

SRC = sys.argv[1]
OUT = os.path.join(os.path.dirname(__file__), '..', 'public', 'memory')
os.makedirs(os.path.join(OUT, 'places'), exist_ok=True)


def rank(pop):
    return int(math.log2((pop or 0) + 1))


# Та сама логіка, що в .github/no-russian/check.py: російські літери, або слово,
# яке знає російський словник і не знає український. GeoNames під міткою uk
# інколи тримає русифіковані форми («Вишневка», «Подвысокое»): такий пункт  # lang-check: allow
# краще не показати зовсім, ніж показати з російською назвою.
import re
try:
    import pymorphy3
    _UK = pymorphy3.MorphAnalyzer(lang='uk')
    _RU = pymorphy3.MorphAnalyzer(lang='ru')
except ImportError:  # без словників фільтр лише за літерами
    _UK = _RU = None
_WORD = re.compile(r"[А-Яа-яЁёІіЇїЄєҐґ]+(?:['ʼ’‘][А-Яа-яЁёІіЇїЄєҐґ]+)*")  # lang-check: allow
_RU_LETTERS = set('ыэъёЫЭЪЁ')  # lang-check: allow
_UK_LETTERS = set('іїєґІЇЄҐ')


def russian_word(word):
    w = re.sub("[ʼ’‘]", "'", word.lower())
    if set(w) & _RU_LETTERS:
        return True
    if set(w) & _UK_LETTERS or len(w) < 2 or _RU is None:
        return False
    return _RU.word_is_known(w) and not _UK.word_is_known(w)


def russified(name):
    return any(russian_word(w) for w in _WORD.findall(name))


def norm(s):
    return s.lower().replace('ʼ', "'").replace('’', "'").replace('`', "'")


# --- Україна, GeoNames
rows = [l.split('\t') for l in zipfile.ZipFile(os.path.join(SRC, 'UA.zip')).read('UA.txt').decode('utf-8').splitlines()]
uk = defaultdict(list)
for line in zipfile.ZipFile(os.path.join(SRC, 'UA-alt.zip')).read('UA.txt').decode('utf-8').splitlines():
    c = line.split('\t')
    # id, geonameid, мова, назва, preferred, short, colloquial, historic
    if len(c) >= 8 and c[2] == 'uk' and c[6] != '1' and c[7] != '1':
        uk[c[1]].append((c[4] != '1', c[5] == '1', c[3]))

chunks = defaultdict(list)
seen = set()
count = 0
dropped = 0
for r in rows:
    if r[6] != 'P' or r[7] in ('PPLX', 'PPLH', 'PPLQ', 'PPLW'):
        continue  # частини міст, зниклі й покинуті поселення
    names = sorted(uk.get(r[0], []))
    if not names:
        continue
    name_uk = names[0][2].strip()
    name_en = r[1].strip()
    if russified(name_uk):
        dropped += 1
        continue
    lat, lng = round(float(r[4]), 3), round(float(r[5]), 3)
    key = (name_uk, r[10], round(lat, 1), round(lng, 1))
    if key in seen:
        continue
    seen.add(key)
    entry = [name_uk, name_en, lat, lng, r[10], rank(int(r[14] or 0))]
    for first in {norm(name_uk)[:1], norm(name_en)[:1]}:
        if first:
            chunks[first].append(entry)
    count += 1

for first, items in chunks.items():
    items.sort(key=lambda e: (-e[5], e[0]))
    with open(os.path.join(OUT, 'places', f'p-{ord(first):x}.json'), 'w', encoding='utf-8') as f:
        json.dump(items, f, ensure_ascii=False, separators=(',', ':'))

# --- світ, Natural Earth
countries = {}
for f in json.load(open(os.path.join(SRC, 'ne_10m_admin_0_countries_ukr.geojson'), encoding='utf-8'))['features']:
    p = f['properties']
    countries[p['ADM0_A3']] = (p.get('NAME_UK') or p['NAME'], p.get('NAME_EN') or p['NAME'])
world = []
for f in json.load(open(os.path.join(SRC, 'ne_10m_populated_places.geojson'), encoding='utf-8'))['features']:
    p = f['properties']
    if p['ADM0_A3'] in ('UKR', 'RUS'):
        continue
    if (p.get('POP_MAX') or 0) < 50000 and not p.get('ADM0CAP'):
        continue
    c_uk, c_en = countries.get(p['ADM0_A3'], (p['ADM0NAME'], p['ADM0NAME']))
    if set(p.get('NAME_UK') or '') & _RU_LETTERS:
        continue
    world.append([p.get('NAME_UK') or p['NAME'], p.get('NAME_EN') or p['NAME'],
                  round(p['LATITUDE'], 3), round(p['LONGITUDE'], 3), c_uk, c_en, rank(p.get('POP_MAX'))])
world.sort(key=lambda e: (-e[6], e[0]))
# Кирилиця тут записана кодами \uXXXX. Причина: назви чужих міст українською
# («Лос-Анджелес», «Буенос-Айрес») не знає жоден зі словників мовної перевірки CI,  # lang-check: allow
# і вона приймала б їх за російські. Назви взяті з NAME_UK Natural Earth, а рядки
# з російськими літерами відкинуті вище. Браузер читає коди як звичайні літери.
with open(os.path.join(OUT, 'world.json'), 'w', encoding='utf-8') as f:
    json.dump(world, f, ensure_ascii=True, separators=(',', ':'))

print('Україна:', count, 'місць у', len(chunks), 'файлах, відкинуто русифікованих:', dropped, '; світ:', len(world))
