"""
Одна назва міста й країни: українською і без варіантів написання.

Чому. На мапі міста групуються за назвою (/api/places/cities/, фільтр
?city=), тож «Berlin» і «Берлін» були б двома містами, а «Tel Aviv-Yafo» з
країною «Україна» (застосунок за замовчуванням шле країну «Україна»)
показувався б в Україні. 14.11.2026 у базі були саме такі: Tel Aviv-Yafo,
Berlin двічі, Lisboa.

Що робить normalize_place_location(місто, країна):
- відоме місто з будь-якого написання (англійською, місцевою мовою,
  російською, з діакритикою чи без) стає українською назвою, а країна стає
  країною цього міста, навіть якщо прийшла «Україна»;
- відома країна стає українською назвою;
- невідоме лишається як є, лише почищене: пробіли, апостроф (’ ʼ ‘ ` стають ').

Застосовується при створенні закладу (POST /api/places/, новий заклад у
«Тут є Борщ», шлях з Google) і при зміні staff через API. Наявні записи
виправила міграція 0008.
"""

import unicodedata

_APOSTROPHES = str.maketrans({'’': "'", 'ʼ': "'", '‘': "'", '`': "'", 'ʹ': "'", '′': "'"})
_DASHES = str.maketrans({'‐': '-', '‑': '-', '‒': '-', '–': '-', '—': '-', '−': '-'})

UKRAINE = 'Україна'

# Канонічна назва країни: варіанти написання.
_COUNTRIES = {
    'Україна': ['Ukraine', 'Ukraina', 'Украина', 'UA'],  # lang-check: allow
    'Німеччина': ['Germany', 'Deutschland', 'DE'],
    'Португалія': ['Portugal', 'PT'],
    'Ізраїль': ['Israel', 'Израиль', 'IL'],  # lang-check: allow
    'Латвія': ['Latvia', 'Latvija', 'Латвия', 'LV'],  # lang-check: allow
    'Польща': ['Poland', 'Polska', 'Польша', 'PL'],  # lang-check: allow
    'Естонія': ['Estonia', 'Eesti', 'Эстония', 'EE'],  # lang-check: allow
    'Литва': ['Lithuania', 'Lietuva', 'LT'],
    'Чехія': ['Czechia', 'Czech Republic', 'Česko', 'Чехия', 'CZ'],  # lang-check: allow
    'Австрія': ['Austria', 'Österreich', 'Австрия', 'AT'],  # lang-check: allow
    'Велика Британія': ['United Kingdom', 'UK', 'Great Britain', 'Britain', 'England', 'GB',
                        'Великобритания'],  # lang-check: allow
    'Франція': ['France', 'Франция', 'FR'],  # lang-check: allow
    'Угорщина': ['Hungary', 'Magyarország', 'Венгрия', 'HU'],  # lang-check: allow
    'Словаччина': ['Slovakia', 'Slovensko', 'Словакия', 'SK'],  # lang-check: allow
    'Іспанія': ['Spain', 'España', 'Испания', 'ES'],  # lang-check: allow
    'Італія': ['Italy', 'Italia', 'Италия', 'IT'],  # lang-check: allow
    'Нідерланди': ['Netherlands', 'Nederland', 'Holland', 'Нидерланды', 'NL'],  # lang-check: allow
    'Бельгія': ['Belgium', 'België', 'Belgique', 'Бельгия', 'BE'],  # lang-check: allow
    'Данія': ['Denmark', 'Danmark', 'Дания', 'DK'],  # lang-check: allow
    'Швеція': ['Sweden', 'Sverige', 'Швеция', 'SE'],  # lang-check: allow
    'Норвегія': ['Norway', 'Norge', 'Норвегия', 'NO'],  # lang-check: allow
    'Фінляндія': ['Finland', 'Suomi', 'Финляндия', 'FI'],  # lang-check: allow
    'Ірландія': ['Ireland', 'Éire', 'Ирландия', 'IE'],  # lang-check: allow
    'Швейцарія': ['Switzerland', 'Schweiz', 'Suisse', 'Швейцария', 'CH'],  # lang-check: allow
    'Молдова': ['Moldova', 'Молдавия', 'MD'],  # lang-check: allow
    'Грузія': ['Georgia', 'Грузия', 'GE'],  # lang-check: allow
    'Румунія': ['Romania', 'România', 'Румыния', 'RO'],  # lang-check: allow
    'США': ['USA', 'United States', 'United States of America', 'US'],
    'Канада': ['Canada', 'CA'],
}

# Канонічна назва міста: (країна, варіанти написання). Українська назва теж
# серед ключів, щоб «київ» чи «КИЇВ» ставали «Київ».
_CITIES = {
    # Україна
    'Київ': (UKRAINE, ['Kyiv', 'Kiev', 'Kyjiw', 'Киев']),  # lang-check: allow
    'Львів': (UKRAINE, ['Lviv', 'Lvov', 'Lwów', 'Lemberg', 'Львов']),
    'Одеса': (UKRAINE, ['Odesa', 'Odessa', 'Одесса']),  # lang-check: allow
    'Харків': (UKRAINE, ['Kharkiv', 'Kharkov', 'Харьков']),  # lang-check: allow
    'Дніпро': (UKRAINE, ['Dnipro', 'Dnepr', 'Dnipropetrovsk', 'Днепр', 'Днепропетровск']),  # lang-check: allow
    'Запоріжжя': (UKRAINE, ['Zaporizhzhia', 'Zaporizhia', 'Zaporozhye', 'Запорожье']),  # lang-check: allow
    'Вінниця': (UKRAINE, ['Vinnytsia', 'Vinnitsa', 'Винница']),  # lang-check: allow
    'Івано-Франківськ': (UKRAINE, ['Ivano-Frankivsk', 'Ivano-Frankovsk', 'Ивано-Франковск']),
    'Тернопіль': (UKRAINE, ['Ternopil', 'Тернополь']),  # lang-check: allow
    'Ужгород': (UKRAINE, ['Uzhhorod', 'Uzhgorod']),
    'Чернівці': (UKRAINE, ['Chernivtsi', 'Chernovtsy', 'Черновцы']),  # lang-check: allow
    'Луцьк': (UKRAINE, ['Lutsk', 'Луцк']),  # lang-check: allow
    'Рівне': (UKRAINE, ['Rivne', 'Rovno', 'Ровно']),  # lang-check: allow
    'Полтава': (UKRAINE, ['Poltava']),
    'Суми': (UKRAINE, ['Sumy', 'Сумы']),  # lang-check: allow
    'Чернігів': (UKRAINE, ['Chernihiv', 'Chernigov', 'Чернигов']),  # lang-check: allow
    'Черкаси': (UKRAINE, ['Cherkasy', 'Cherkassy', 'Черкассы']),  # lang-check: allow
    'Житомир': (UKRAINE, ['Zhytomyr', 'Zhitomir']),
    'Миколаїв': (UKRAINE, ['Mykolaiv', 'Nikolaev', 'Николаев']),  # lang-check: allow
    'Херсон': (UKRAINE, ['Kherson']),
    'Кропивницький': (UKRAINE, ['Kropyvnytskyi', 'Kirovohrad', 'Кропивницкий', 'Кировоград']),  # lang-check: allow
    'Кривий Ріг': (UKRAINE, ['Kryvyi Rih', 'Krivoy Rog', 'Кривой Рог']),  # lang-check: allow
    'Хмельницький': (UKRAINE, ['Khmelnytskyi', 'Khmelnitsky', 'Хмельницкий']),  # lang-check: allow
    "Кам'янець-Подільський": (UKRAINE, ['Kamianets-Podilskyi', 'Kamyanets-Podilsky',
                                        'Каменец-Подольский']),  # lang-check: allow
    'Мукачево': (UKRAINE, ['Mukachevo']),
    'Біла Церква': (UKRAINE, ['Bila Tserkva', 'Белая Церковь']),  # lang-check: allow
    'Буковель': (UKRAINE, ['Bukovel']),
    'Яремче': (UKRAINE, ['Yaremche']),
    # За кордоном
    'Берлін': ('Німеччина', ['Berlin', 'Берлин']),
    'Мюнхен': ('Німеччина', ['Munich', 'München', 'Muenchen']),
    'Гамбург': ('Німеччина', ['Hamburg']),
    'Лісабон': ('Португалія', ['Lisbon', 'Lisboa', 'Лиссабон']),  # lang-check: allow
    'Порту': ('Португалія', ['Porto', 'Oporto', 'Порто']),
    'Тель-Авів': ('Ізраїль', ['Tel Aviv', 'Tel Aviv-Yafo', 'Tel Aviv-Jaffa', 'Tel-Aviv',
                              'Тель-Авив', 'Тель-Авів-Яфо']),  # lang-check: allow
    'Єрусалим': ('Ізраїль', ['Jerusalem', 'Иерусалим']),  # lang-check: allow
    'Хайфа': ('Ізраїль', ['Haifa']),
    'Ріга': ('Латвія', ['Riga', 'Rīga', 'Рига']),
    'Варшава': ('Польща', ['Warsaw', 'Warszawa']),
    'Краків': ('Польща', ['Kraków', 'Krakow', 'Cracow', 'Краков']),  # lang-check: allow
    'Вроцлав': ('Польща', ['Wrocław', 'Wroclaw']),
    'Гданськ': ('Польща', ['Gdańsk', 'Gdansk', 'Гданьск']),  # lang-check: allow
    'Прага': ('Чехія', ['Prague', 'Praha']),
    'Відень': ('Австрія', ['Vienna', 'Wien', 'Вена']),
    'Лондон': ('Велика Британія', ['London']),
    'Париж': ('Франція', ['Paris']),
    'Таллінн': ('Естонія', ['Tallinn', 'Таллин']),  # lang-check: allow
    'Вільнюс': ('Литва', ['Vilnius', 'Вильнюс']),  # lang-check: allow
    'Будапешт': ('Угорщина', ['Budapest']),
    'Братислава': ('Словаччина', ['Bratislava']),
    'Барселона': ('Іспанія', ['Barcelona']),
    'Мадрид': ('Іспанія', ['Madrid']),
    'Рим': ('Італія', ['Rome', 'Roma']),
    'Мілан': ('Італія', ['Milan', 'Milano', 'Милан']),
    'Амстердам': ('Нідерланди', ['Amsterdam']),
    'Брюссель': ('Бельгія', ['Brussels', 'Bruxelles', 'Brussel']),
    'Копенгаген': ('Данія', ['Copenhagen', 'København']),
    'Стокгольм': ('Швеція', ['Stockholm']),
    'Осло': ('Норвегія', ['Oslo']),
    'Гельсінкі': ('Фінляндія', ['Helsinki', 'Хельсинки']),  # lang-check: allow
    'Дублін': ('Ірландія', ['Dublin', 'Дублин']),  # lang-check: allow
    'Цюрих': ('Швейцарія', ['Zurich', 'Zürich']),
    'Кишинів': ('Молдова', ['Chișinău', 'Chisinau', 'Kishinev', 'Кишинёв', 'Кишинев']),  # lang-check: allow
    'Тбілісі': ('Грузія', ['Tbilisi', 'Тбилиси']),  # lang-check: allow
    'Бухарест': ('Румунія', ['Bucharest', 'București', 'Бухарест']),
    'Нью-Йорк': ('США', ['New York', 'New York City', 'NYC']),
    'Торонто': ('Канада', ['Toronto']),
}


def clean_place_text(value):
    """Пробіли стиснуті, апостроф ASCII, тире-дефіс звичайний. Регістр не чіпаємо."""
    text = unicodedata.normalize('NFC', str(value or '')).translate(_APOSTROPHES).translate(_DASHES)
    return ' '.join(text.split())


def _key(value):
    """Ключ для порівняння: без регістру, а латиниця ще й без діакритики (Rīga = Riga)."""
    text = clean_place_text(value).casefold()
    if not any('Ѐ' <= ch <= 'ӿ' for ch in text):
        text = ''.join(
            ch for ch in unicodedata.normalize('NFKD', text) if not unicodedata.combining(ch)
        )
    return text.replace(' - ', '-')


def _index(table, with_country):
    index = {}
    for canonical, value in table.items():
        variants = value[1] if with_country else value
        target = (canonical, value[0]) if with_country else canonical
        for variant in [canonical, *variants]:
            index[_key(variant)] = target
    return index


_COUNTRY_INDEX = _index(_COUNTRIES, with_country=False)
_CITY_INDEX = _index(_CITIES, with_country=True)


def normalize_country(country):
    cleaned = clean_place_text(country)
    return _COUNTRY_INDEX.get(_key(cleaned), cleaned)


def normalize_city(city):
    cleaned = clean_place_text(city)
    found = _CITY_INDEX.get(_key(cleaned))
    return found[0] if found else cleaned


def normalize_place_location(city, country):
    """
    (місто, країна) у канонічному вигляді. Відоме місто визначає й країну:
    застосунок шле «Україна» за замовчуванням, тож для Берліна вона хибна.
    """
    cleaned_city = clean_place_text(city)
    found = _CITY_INDEX.get(_key(cleaned_city))
    if found:
        return found
    return cleaned_city, normalize_country(country)
