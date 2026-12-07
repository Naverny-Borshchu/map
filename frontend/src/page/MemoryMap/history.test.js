import { HISTORY, historyPins } from './history';

describe('memory map: finds with a source', () => {
  it('every find has words in both languages, a place and a source link', () => {
    HISTORY.forEach((h) => {
      expect(h.id).toBeTruthy();
      expect(['history', 'legend', 'news']).toContain(h.kind);
      ['uk', 'en'].forEach((lang) => {
        expect(h.title[lang]).toBeTruthy();
        expect(h.text[lang]).toBeTruthy();
        expect(h.place[lang]).toBeTruthy();
      });
      expect(h.source.url).toMatch(/^https:\/\//);
      expect(h.source.name).toBeTruthy();
    });
  });

  it('places are real coordinates, and ids are unique', () => {
    const ids = new Set();
    HISTORY.forEach((h) => {
      [h.from, h.to].filter(Boolean).forEach(([lat, lng]) => {
        expect(lat).toBeGreaterThan(-85);
        expect(lat).toBeLessThan(85);
        expect(lng).toBeGreaterThanOrEqual(-180);
        expect(lng).toBeLessThanOrEqual(180);
      });
      expect(ids.has(h.id)).toBe(false);
      ids.add(h.id);
    });
  });

  it('there are finds in Donbas and in Crimea', () => {
    const inDonbas = ([lat, lng]) => lat > 46.8 && lat < 50.2 && lng > 36.8 && lng < 40.3;
    const inCrimea = ([lat, lng]) => lat > 44.3 && lat < 46.3 && lng > 32.4 && lng < 36.7;
    expect(HISTORY.filter((h) => inDonbas(h.from)).length).toBeGreaterThanOrEqual(3);
    expect(HISTORY.filter((h) => inCrimea(h.from)).length).toBeGreaterThanOrEqual(3);
  });

  it('pins speak the language asked', () => {
    const en = historyPins('en');
    expect(en[0].title).toBe(HISTORY[0].title.en);
    expect(historyPins('uk')[0].from_name).toBe(HISTORY[0].place.uk);
  });
});
