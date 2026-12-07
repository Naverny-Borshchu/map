import { pinUrl, shareText, threadsUrl } from './share';

const t = (key, vars = {}) => `${key}${Object.entries(vars).map(([k, v]) => ` ${k}=${v}`).join('')}`;

describe('memory map sharing', () => {
  it('a pin link carries utm tags of its channel', () => {
    const url = pinUrl('abc-1', 'threads');
    expect(url).toContain('/pamyat/abc-1?');
    expect(url).toContain('utm_source=threads');
    expect(url).toContain('utm_campaign=memory');
  });

  it('a borshch that moved is shared with its kilometres', () => {
    const text = shareText({ from: [49.56, 34.08], to: [43.65, -79.38], from_name: 'Решетилівка', to_name: 'Торонто' }, t);
    expect(text).toMatch(/^memory\.share\.km km=/);
    expect(text).toContain('from=Решетилівка');
    expect(text).toContain('memory.share.ask');
  });

  it('a borshch that stayed home is shared by where it is from', () => {
    const text = shareText({ from: [49.56, 34.08], to: null, from_name: 'Решетилівка' }, t);
    expect(text).toMatch(/^memory\.share\.home from=Решетилівка/);
  });

  it('Threads gets the words and the link in one text', () => {
    const url = threadsUrl('Борщ моєї родини', 'https://map.navernyborshchu.com/pamyat/x');
    expect(url.startsWith('https://www.threads.net/intent/post?text=')).toBe(true);
    expect(decodeURIComponent(url)).toContain('https://map.navernyborshchu.com/pamyat/x');
  });
});
