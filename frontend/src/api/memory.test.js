import { textError, nameError, signatureError, errorKeyOf, toPin } from './memory';

describe('memory map: what a pin may say (mirrors backend/memory/rules.py)', () => {
  it('needs a sentence, not a word, and not an essay', () => {
    expect(textError('коротко')).toBe('text_short');
    expect(textError('х'.repeat(281))).toBe('text_long');
    expect(textError('Бабуся кидала галушки лише в неділю.')).toBeNull();
  });

  it('refuses links, mail and phones, but not years', () => {
    expect(textError('Рецепт тут: borshch.com, заходьте')).toBe('link');
    expect(textError('Пишіть на oksana@example.org, розкажу')).toBe('link');
    expect(textError('Дзвоніть +380 67 123 45 67, розкажу')).toBe('link');
    expect(textError('Так варили з 1932 - 1933 і до 1960-х')).toBeNull();
  });

  it('asks for Ukrainian or English', () => {
    expect(textError('Это был лучший борщ')).toBe('language');  // lang-check: allow
  });

  it('places and signatures', () => {
    expect(nameError('')).toBe('name_missing');
    expect(nameError('Решетилівка')).toBeNull();
    expect(signatureError('')).toBeNull();
    expect(signatureError('О.')).toBeNull();
    expect(signatureError('х'.repeat(41))).toBe('name_length');
  });

  it('turns API answers into the words of the form', () => {
    expect(errorKeyOf({ status: 400, data: { errors: { text: ['link'] } } })).toBe('link');
    expect(errorKeyOf({ status: 429, data: { detail: 'Request was throttled.' } })).toBe('limit_hour');
    expect(errorKeyOf({ status: 429, data: { errors: { non_field_errors: ['limit_day'] } } })).toBe('limit_day');
    expect(errorKeyOf(new Error('Failed to fetch'))).toBe('network');
  });

  it('an API pin becomes a pin of the map', () => {
    const pin = toPin({ id: 'a', from_lat: 49.56, from_lng: 34.08, to_lat: null, to_lng: null });
    expect(pin.from).toEqual([49.56, 34.08]);
    expect(pin.to).toBeNull();
    expect(pin.kind).toBe('memory');
  });
});
