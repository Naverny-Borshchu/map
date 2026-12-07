/**
 * Знахідки з джерелом: те, що лежить на мапі пам'яті з першого дня, поки
 * людей там ще мало. Кожна знахідка має посилання на джерело, і кожну звірено
 * з ним (історичні: з текстом першоджерела або статті, де його цитують).
 *
 * kind: 'history' — факт з джерелом; 'legend' — переказ, так і підписаний;
 * 'news' — новина «Кипить» з блогу «Наверни Борщу».
 * to: куди Борщ поїхав (лінія на мапі), якщо поїхав.
 */

const BLOG = 'https://navernyborshchu.com/blog/';

export const HISTORY = [
  {
    id: 'h-1584-kyiv',
    kind: 'history',
    year: 1584,
    from: [50.44, 30.38],
    place: { uk: 'Київ, річка Борщагівка', en: 'Kyiv, Borshchahivka river' },
    title: { uk: '«Кожен варить його вдома»', en: '«Everyone cooks it at home»' },
    text: {
      uk: '17 жовтня 1584 року купець Мартин Груневеґ ночував під Києвом над річкою Борщівкою. Він записав: русини купують Борщ рідко або ніколи, бо кожен варить його вдома.',
      en: 'On 17 October 1584 the merchant Martin Gruneweg camped near Kyiv by the Borshchivka river. He wrote that people here rarely or never buy borshch, because everyone cooks it at home.',
    },
    source: { name: 'Історична правда, 2020', url: 'https://www.istpravda.com.ua/articles/2020/11/3/158395/' },
  },
  {
    id: 'h-1874-steinbach',
    kind: 'history',
    year: 1874,
    from: [47.62, 34.32],
    to: [49.53, -96.69],
    place: { uk: 'Борозенко біля Нікополя → Стейнбах, Манітоба', en: 'Borozenko near Nikopol → Steinbach, Manitoba' },
    title: { uk: 'Менонітський Борщ їде до Канади', en: 'Mennonite borshch goes to Canada' },
    text: {
      uk: 'Менноніти з колонії Борозенко біля Нікополя заснували 1874 року Стейнбах у Манітобі й назвали його на честь свого села. Їхні нащадки досі варять капустяний і буряковий Борщ і пишуть, що він родом з України.',
      en: 'Mennonites from the Borozenko colony near Nikopol founded Steinbach, Manitoba in 1874 and named it after their village. Their descendants still cook cabbage and beet borshch and write that it comes from Ukraine.',
    },
    source: { name: 'Mennonite Heritage Village', url: 'https://mhv.ca/culture-through-food-recipes' },
  },
  {
    id: 'h-1891-nebyliv',
    kind: 'history',
    year: 1891,
    from: [48.82, 24.22],
    to: [49.9, -97.14],
    place: { uk: 'Небилів → Вінніпег', en: 'Nebyliv → Winnipeg' },
    title: { uk: 'Перші українці в Канаді', en: 'The first Ukrainians in Canada' },
    text: {
      uk: 'Іван Пилипів і Василь Єленяк з Небилова висадились у Квебеку й поїхали потягом до Вінніпега. Це перші задокументовані українські переселенці до Канади.',
      en: 'Ivan Pylypiw and Wasyl Eleniak from Nebyliv landed in Quebec City and took the train to Winnipeg: the first documented Ukrainian settlers in Canada.',
    },
    source: { name: 'Canadian Institute of Ukrainian Studies', url: 'https://www.ualberta.ca/en/canadian-institute-of-ukrainian-studies/centres-and-programs/kule-centre/ukrainians-in-alberta.html' },
  },
  {
    id: 'h-1913-klynovetska',
    kind: 'history',
    year: 1913,
    from: [49.84, 24.03],
    place: { uk: 'Львів і Київ', en: 'Lviv and Kyiv' },
    title: { uk: 'Книжка, де Борщ іде першим', en: 'The cookbook that starts with borshch' },
    text: {
      uk: 'Книжку Зиновії Клиновецької «Страви й напитки на Україні» видали 1913 року у Львові та Києві. Перший її розділ «Борщі та юшки»: гетьманський, волинський, чернігівський, київський з куркою, пісний з вушками.',
      en: 'Zynoviia Klynovetska\'s cookbook «Dishes and drinks of Ukraine» came out in 1913 in Lviv and Kyiv. Its first chapter is borshch: hetman\'s, Volhynian, Chernihiv, Kyiv with chicken, lenten with dumplings.',
    },
    source: { name: 'archive.org: Клиновецька, 1913', url: 'https://archive.org/details/klinovetska' },
  },
  // --- Донбас
  {
    id: 'd-1883-sviatohirsk',
    kind: 'history',
    year: 1883,
    from: [49.03, 37.57],
    place: { uk: 'Святогірськ', en: 'Sviatohirsk' },
    title: { uk: 'Миска Борщу для прочан', en: 'A bowl of borshch for pilgrims' },
    text: {
      uk: 'У нарисі Миколи Каронина-Петропавловського 1883 року прочанин у Святогірській обителі розповідає: у трапезній дадуть миску Борщу з хлібом.',
      en: 'In an 1883 essay by Mykola Karonin-Petropavlovsky a pilgrim at the Sviatohirsk monastery says the refectory will give him a bowl of borshch with bread.',
    },
    source: { name: 'Вікіджерела: нариси про Донецький басейн, 1883', url: 'https://ru.wikisource.org/wiki/%D0%9E%D1%87%D0%B5%D1%80%D0%BA%D0%B8_%D0%94%D0%BE%D0%BD%D0%B5%D1%86%D0%BA%D0%BE%D0%B3%D0%BE_%D0%B1%D0%B0%D1%81%D1%81%D0%B5%D0%B9%D0%BD%D0%B0_%28%D0%9A%D0%B0%D1%80%D0%BE%D0%BD%D0%B8%D0%BD-%D0%9F%D0%B5%D1%82%D1%80%D0%BE%D0%BF%D0%B0%D0%B2%D0%BB%D0%BE%D0%B2%D1%81%D0%BA%D0%B8%D0%B9%29' },
  },
  {
    id: 'd-sosiura-tretia-rota',
    kind: 'history',
    year: 1908,
    from: [48.94, 38.45],
    place: { uk: 'Третя Рота, тепер Лисичанськ', en: 'Tretia Rota, now Lysychansk' },
    title: { uk: '«Пахне борщем і ковбасою»', en: '«It smells of borshch and sausage»' },
    text: {
      uk: 'Володимир Сосюра в повісті «Третя Рота» згадує осінній ярмарок свого дитинства в селищі, яке тепер є частиною Лисичанська: «Пахне борщем і ковбасою».',
      en: 'In his memoir «Tretia Rota» Volodymyr Sosiura recalls the autumn fair of his childhood in the village that is now part of Lysychansk: «It smells of borshch and sausage».',
    },
    source: { name: 'Освіта.ua: Сосюра, «Третя Рота»', url: 'https://osvita.ua/school/literature/s/75300/list-11.html' },
  },
  {
    id: 'd-1916-yuzivka',
    kind: 'history',
    year: 1916,
    from: [48.02, 37.8],
    place: { uk: 'Юзівка, тепер Донецьк', en: 'Yuzivka, now Donetsk' },
    title: { uk: 'Борщ шахтаря', en: 'A miner\'s borshch' },
    text: {
      uk: '1916 року газета писала про побут донецьких шахтарів, зокрема в Юзівці й Макіївці. Головна їжа шахтаря: картопля, «борщ із травки», молоко й чай, а мʼясо буває рідко.',
      en: 'In 1916 a newspaper described the life of Donbas miners, Yuzivka and Makiivka among them. A miner mostly ate potatoes, «borshch of greens», milk and tea, and meat rarely.',
    },
    source: { name: 'Вікіджерела: стаття про донецьких шахтарів, 1916', url: 'https://ru.wikisource.org/wiki/%D0%96%D0%B8%D0%B7%D0%BD%D1%8C_%D0%B4%D0%BE%D0%BD%D0%B5%D1%86%D0%BA%D0%B8%D1%85_%D1%88%D0%B0%D1%85%D1%82%D1%91%D1%80%D0%BE%D0%B2_%28%D0%94%D0%BE%D0%BD%D0%B5%D1%86%D0%BA%D0%B8%D0%B9_%D0%BC%D0%B0%D0%B9%29' },
  },
  {
    id: 'd-2015-airport',
    kind: 'history',
    year: 2015,
    from: [48.07, 37.74],
    place: { uk: 'Донецький аеропорт', en: 'Donetsk airport' },
    title: { uk: 'Борщ кіборгів', en: 'The cyborgs\' borshch' },
    text: {
      uk: 'Узимку 2015 року кіборги тримали Донецький аеропорт. Роман Гребенюк згадував: «навіть борщ варили: закидали тушонку і сухий пайок».',
      en: 'In the winter of 2015 the «cyborgs» held Donetsk airport. Roman Hrebeniuk remembered: «we even cooked borshch, threw in tinned meat and dry rations».',
    },
    source: { name: 'Крим.Реалії, 2019', url: 'https://ua.krymr.com/a/u-donetskomu-aeroportu-buly-sylni-lyudy-kiborg-roman-grebenyuk/29729042.html' },
  },
  {
    id: 'd-popasna',
    kind: 'history',
    year: 2022,
    from: [48.63, 38.38],
    place: { uk: 'Попасна', en: 'Popasna' },
    title: { uk: 'Фестиваль Борщу в досьє ЮНЕСКО', en: 'A borshch festival in the UNESCO file' },
    text: {
      uk: 'У досьє України до ЮНЕСКО 2022 року серед фестивалів Борщу названо фестиваль у Попасній на Луганщині.',
      en: 'Ukraine\'s 2022 UNESCO file lists a borshch festival in Popasna, Luhansk region, among the borshch festivals of the country.',
    },
    source: { name: 'ЮНЕСКО: номінаційне досьє, 2022', url: 'https://ich.unesco.org/doc/download.php?versionID=66857' },
  },
  {
    id: 'd-kramatorsk',
    kind: 'history',
    year: 2022,
    from: [48.74, 37.58],
    place: { uk: 'Краматорськ і Сєвєродонецьк', en: 'Kramatorsk and Sievierodonetsk' },
    title: { uk: 'Донеччина й Луганщина в номінації', en: 'Donetsk and Luhansk regions in the nomination' },
    text: {
      uk: 'Серед тих, хто погодив номінацію Борщу до ЮНЕСКО, обласні центри культури в Краматорську й Сєвєродонецьку. Досьє окремо каже, що війна загрожує традиції саме на Донеччині й Луганщині.',
      en: 'The regional culture centres in Kramatorsk and Sievierodonetsk are among those who backed the UNESCO nomination of borshch. The file says the war threatens the tradition in Donetsk and Luhansk regions in particular.',
    },
    source: { name: 'ЮНЕСКО: номінаційне досьє, 2022', url: 'https://ich.unesco.org/doc/download.php?versionID=66857' },
  },
  {
    id: 'd-2022-mariupol',
    kind: 'history',
    year: 2022,
    from: [47.1, 37.54],
    place: { uk: 'Маріуполь', en: 'Mariupol' },
    title: { uk: 'Відра Борщу в облозі', en: 'Buckets of borshch under siege' },
    text: {
      uk: 'Під час облоги Маріуполя 2022 року артпростір «Халабуда» готував відра Борщу й рятував людей і тварин.',
      en: 'During the siege of Mariupol in 2022 the art space «Khalabuda» cooked borshch by the bucket and saved people and animals.',
    },
    source: { name: 'Platfor.ma, 2022', url: 'https://www.platfor.ma/topic/nadmitsna-halabuda-yak-artprostir-u-mariupoli-gotuvav-vidra-borshhu-j-ryatuvav-lyudej-tvaryn/' },
  },
  // --- Крим
  {
    id: 'c-1854-perekop',
    kind: 'history',
    year: 1854,
    from: [46.16, 33.69],
    place: { uk: 'Перекоп', en: 'Perekop' },
    title: { uk: 'Борщ у заїзді на Перекопі', en: 'Borshch at an inn in Perekop' },
    text: {
      uk: 'У листопаді 1854 року хірург Микола Пирогов їхав до Севастополя. У Перекопі господар заїзду, грек, обіцяв подорожнім пиріжки, Борщ і вино, і Пирогов написав про це дружині.',
      en: 'In November 1854 the surgeon Mykola Pyrohov was on his way to Sevastopol. In Perekop the Greek innkeeper promised travellers pies, borshch and wine, and Pyrohov wrote about it to his wife.',
    },
    source: { name: 'Вікіджерела: листи Пирогова до дружини', url: 'https://ru.wikisource.org/wiki/%D0%9F%D0%B8%D1%81%D1%8C%D0%BC%D0%B0_%D0%BA_%D0%90._%D0%90._%D0%9F%D0%B8%D1%80%D0%BE%D0%B3%D0%BE%D0%B2%D0%BE%D0%B9_(%D0%9F%D0%B8%D1%80%D0%BE%D0%B3%D0%BE%D0%B2)/%D0%94%D0%9E' },
  },
  {
    id: 'c-1854-sevastopol',
    kind: 'history',
    year: 1854,
    from: [44.6, 33.52],
    place: { uk: 'Севастополь', en: 'Sevastopol' },
    title: { uk: 'Борщ хірурга в облозі', en: 'A surgeon\'s borshch under siege' },
    text: {
      uk: 'Пирогов оперував поранених в обложеному Севастополі. Він писав дружині, що після шпиталю вони обідають, а шпитальний кухар-солдат уміє дві страви: Борщ або суп і біфштекс.',
      en: 'Pyrohov operated on the wounded in besieged Sevastopol. He wrote to his wife that after the hospital they had dinner, and the soldier cook knew two dishes: borshch or soup, and a steak.',
    },
    source: { name: 'Вікіджерела: листи Пирогова до дружини', url: 'https://ru.wikisource.org/wiki/%D0%9F%D0%B8%D1%81%D1%8C%D0%BC%D0%B0_%D0%BA_%D0%90._%D0%90._%D0%9F%D0%B8%D1%80%D0%BE%D0%B3%D0%BE%D0%B2%D0%BE%D0%B9_(%D0%9F%D0%B8%D1%80%D0%BE%D0%B3%D0%BE%D0%B2)/%D0%94%D0%9E' },
  },
  {
    id: 'c-2018-sevastopol',
    kind: 'history',
    year: 2018,
    from: [44.56, 33.44],
    place: { uk: 'Севастополь', en: 'Sevastopol' },
    title: { uk: 'Найдовша черга по український Борщ', en: 'The longest queue was for Ukrainian borshch' },
    text: {
      uk: 'Травень 2018 року, фестиваль національних кухонь у Севастополі: найдовша черга стоїть по український Борщ. Цілий чан на багатті зварили активісти Українського національно-культурного товариства Севастополя.',
      en: 'May 2018, a festival of national cuisines in Sevastopol: the longest queue is for Ukrainian borshch. Activists of the Ukrainian cultural society of Sevastopol cooked a whole cauldron of it over a fire.',
    },
    source: { name: 'Крим.Реалії, 2018', url: 'https://ua.krymr.com/a/video/29214614.html' },
  },
  {
    id: 'c-crimea-unesco',
    kind: 'history',
    year: 2022,
    from: [44.95, 34.1],
    place: { uk: 'Автономна Республіка Крим', en: 'Autonomous Republic of Crimea' },
    title: { uk: 'Крим у досьє Борщу', en: 'Crimea in the borshch file' },
    text: {
      uk: 'Досьє України до ЮНЕСКО каже: культуру приготування українського Борщу мають громади всіх регіонів, зокрема Автономної Республіки Крим і Севастополя.',
      en: 'Ukraine\'s UNESCO file says the culture of Ukrainian borshch cooking belongs to communities of every region, including the Autonomous Republic of Crimea and Sevastopol.',
    },
    source: { name: 'ЮНЕСКО: номінаційне досьє, 2022', url: 'https://ich.unesco.org/doc/download.php?versionID=66857' },
  },
  {
    id: 'l-stryi-hetman',
    kind: 'legend',
    year: 2026,
    from: [49.26, 23.85],
    place: { uk: 'Стрийщина', en: 'Stryi district' },
    title: { uk: 'Гетьманський Борщ Виговського', en: 'Hetman Vyhovsky\'s borshch' },
    text: {
      uk: 'У лютому 2026 року традицію «гетьманського борщу» внесли до реєстру спадщини Стрийського району. Документа, що Виговський їв саме такий Борщ, немає: це відтворення за переказами.',
      en: 'In February 2026 the «hetman\'s borshch» was added to the heritage register of Stryi district. No document says Vyhovsky ate this very borshch: it is rebuilt from family stories.',
    },
    source: { name: 'Туристичний центр Стрийщини', url: 'https://stryi-tur.info/proyekti/kulturna-nematerialna-spadshchyna-stryyskoho-rayonu/hetmanskyy-borshch-tradytsiyna-strava-ukrainskoi-kukhni' },
  },
  {
    id: 'n-opishnia',
    kind: 'news',
    year: 2014,
    from: [49.96, 34.61],
    place: { uk: 'Опішня', en: 'Opishnia' },
    title: { uk: '102 Борщі етнологині з Опішні', en: '102 borshches of an ethnologist from Opishnia' },
    text: {
      uk: 'Олена Щербань понад 20 років збирає кулінарну спадщину й задокументувала 102 рецепти Борщу. Її фестиваль Борщу роками збирав гостей у Опішні.',
      en: 'Olena Shcherban has collected culinary heritage for over 20 years and recorded 102 borshch recipes. Her borshch festival drew guests to Opishnia for years.',
    },
    source: { name: '«Кипить»', url: `${BLOG}etnolohynia-z-opishni-zibrala-102-retsepty-borshchu-i-varyt-yoho/` },
  },
  {
    id: 'n-virgil',
    kind: 'news',
    year: 2026,
    from: [43.22, -79.12],
    place: { uk: 'Вірджил, Онтаріо', en: 'Virgil, Ontario' },
    title: { uk: 'Менонітський обід з Борщем', en: 'A Mennonite borshch dinner' },
    text: {
      uk: 'Менонітська церква біля Вірджила в Канаді зібрала повну залу на благодійний обід з капустяним Борщем.',
      en: 'A Mennonite church near Virgil, Canada filled its hall for a charity dinner of cabbage borshch.',
    },
    source: { name: '«Кипить»', url: `${BLOG}borshch-bez-buriaka-menonitska-tserkva-bilia-virdzhyla-zibrala-povnu/` },
  },
  {
    id: 'n-philadelphia',
    kind: 'news',
    year: 2026,
    from: [39.95, -75.17],
    place: { uk: 'Філадельфія', en: 'Philadelphia' },
    title: { uk: 'Борщова ковбаса як страва дня', en: 'Borshch kielbasa as the dish of the day' },
    text: {
      uk: 'Ресторан у Філадельфії подав смажену ковбасу в буряковому соусі зі сметаною, часником і кропом.',
      en: 'A Philadelphia restaurant served fried sausage in a beet sauce with sour cream, garlic and dill.',
    },
    source: { name: '«Кипить»', url: `${BLOG}borshchova-kovbasa-u-filadelfii-restoran-u-frantsuzkomu-styli-podav/` },
  },
  {
    id: 'n-zhytomyr',
    kind: 'news',
    year: 2026,
    from: [50.25, 28.66],
    place: { uk: 'Житомир, Житній ринок', en: 'Zhytomyr, Zhytnii market' },
    title: { uk: '3 літри Борщу за 104 гривні', en: '3 litres of borshch for 104 hryvnias' },
    text: {
      uk: 'Стільки коштує набір на три літри Борщу на Житньому ринку. Торік було майже 76.',
      en: 'That is the price of a three-litre borshch set at the Zhytnii market. A year ago it was about 76.',
    },
    source: { name: '«Кипить»', url: `${BLOG}try-litry-borshchu-z-zhytnoho-rynku-v-zhytomyri-koshtuiut-104-hryvni/` },
  },
];

/** Знахідка -> те, що малює мапа (те саме, що й пін людини). */
export const historyPins = (lang = 'uk') => HISTORY.map((h) => ({
  id: h.id,
  kind: h.kind,
  year: h.year,
  from: h.from,
  to: h.to || null,
  from_name: h.place[lang] || h.place.uk,
  title: h.title[lang] || h.title.uk,
  text: h.text[lang] || h.text.uk,
  source: h.source,
}));
