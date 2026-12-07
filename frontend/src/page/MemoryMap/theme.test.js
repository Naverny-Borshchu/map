import fs from 'fs';
import path from 'path';

// The memory page is drawn for daylight. The site's night theme changes the
// tokens under html[data-theme='dark']; the page must keep the daylight value
// of every one of them, or its words turn pale on the cream after 20:00.
const read = (p) => fs.readFileSync(path.join(__dirname, p), 'utf8');
const tokens = (block) => [...block.matchAll(/^\s*--([a-z0-9-]+):\s*(.*?);/gm)].map((m) => [m[1], m[2]]);
const blockAfter = (css, head) => {
  const at = css.indexOf(head);
  expect(at).toBeGreaterThanOrEqual(0);
  return css.slice(at + head.length, css.indexOf('\n}', at));
};

describe('the memory page at night', () => {
  const site = read('../../index.scss');
  const night = tokens(blockAfter(site, "html[data-theme='dark'] {"));
  const day = Object.fromEntries(tokens(blockAfter(site, ':root {')));
  const page = Object.fromEntries(tokens(blockAfter(read('MemoryMap.module.scss'), '.page {')));

  it('keeps the daylight value of every token the night theme changes', () => {
    expect(night.length).toBeGreaterThan(20);
    night.forEach(([name]) => {
      expect([name, page[name]]).toEqual([name, day[name]]);
    });
  });

  it('keeps the browser controls light too', () => {
    expect(read('MemoryMap.module.scss')).toMatch(/\.page \{[^}]*color-scheme: light;/);
  });
});
