import { fireEvent, render, screen } from '@testing-library/react';
import { I18nProvider } from '../../i18n';
import { FotoBorschGallary } from './FotoBorschGallary';

/**
 * The photos are a strip the finger scrolls. jsdom has no layout, so a swipe is
 * played as what the browser reports after one: a new scrollLeft and a scroll
 * event. The real gesture is checked in a browser.
 */

const WIDTH = 390;
const pics = (n, name = 'a') => Array.from({ length: n }, (_, i) => `https://x.test/${name}${i + 1}.jpg`);

const ui = (images) => (
  <I18nProvider>
    <FotoBorschGallary images={images} height="100%" />
  </I18nProvider>
);

const setup = (images) => {
  const view = render(ui(images));
  const strip = screen.queryByTestId('photo-strip');
  if (strip) Object.defineProperty(strip, 'clientWidth', { value: WIDTH });
  const swipeTo = (left) => {
    strip.scrollLeft = left;
    fireEvent.scroll(strip);
  };
  const active = () => {
    const dots = [...view.container.querySelectorAll('.dots > *')];
    return dots.findIndex((d) => d.classList.contains('active')) + 1;
  };
  const srcs = () => screen.queryAllByRole('img', { name: /^Фото Борщу/ }).map((i) => i.getAttribute('src'));
  const loadAll = () => screen.getAllByRole('img', { name: /^Фото Борщу/ }).forEach((i) => fireEvent.load(i));
  return { ...view, strip, swipeTo, active, srcs, loadAll };
};

beforeEach(() => localStorage.setItem('lang', 'uk'));

test('a swipe changes the photo, and the dots follow the finger', () => {
  const { swipeTo, active, srcs } = setup(pics(3));
  expect(active()).toBe(1);

  swipeTo(WIDTH * 0.4); // not half way yet: still the first one
  expect(active()).toBe(1);
  swipeTo(WIDTH);
  expect(active()).toBe(2);
  expect(srcs()).toContain('https://x.test/a2.jpg');
  swipeTo(0);
  expect(active()).toBe(1);
});

test('the bounce past either end of the strip stays on a real photo', () => {
  const { swipeTo, active } = setup(pics(2));
  swipeTo(-WIDTH * 0.7);
  expect(active()).toBe(1);
  swipeTo(WIDTH * 1.7);
  expect(active()).toBe(2);
});

test('the arrows and the dots move the same strip, and the arrows go round', () => {
  const { strip, active, container } = setup(pics(3));
  const next = screen.getByRole('button', { name: 'Наступне фото' });
  const prev = screen.getByRole('button', { name: 'Попереднє фото' });

  fireEvent.click(next);
  expect([strip.scrollLeft, active()]).toEqual([WIDTH, 2]);
  fireEvent.click(next);
  fireEvent.click(next);
  expect([strip.scrollLeft, active()]).toEqual([0, 1]);
  fireEvent.click(prev);
  expect([strip.scrollLeft, active()]).toEqual([WIDTH * 2, 3]);
  fireEvent.click(container.querySelectorAll('.dots > *')[1]);
  expect([strip.scrollLeft, active()]).toEqual([WIDTH, 2]);
});

test('mobile data: the neighbours load only after the open photo, the rest when reached', () => {
  const { srcs, loadAll, swipeTo } = setup(pics(6));
  expect(srcs()).toEqual(['https://x.test/a1.jpg']);
  loadAll();
  expect(srcs()).toEqual(['https://x.test/a1.jpg', 'https://x.test/a2.jpg', 'https://x.test/a6.jpg']);
  swipeTo(WIDTH);
  loadAll();
  expect(srcs()).toContain('https://x.test/a3.jpg');
  expect(srcs()).not.toContain('https://x.test/a4.jpg');
});

test('one photo has nothing to flip, and no photos render nothing', () => {
  const { srcs, unmount } = setup(pics(1));
  expect(srcs()).toEqual(['https://x.test/a1.jpg']);
  expect(screen.queryByRole('button')).toBeNull();
  unmount();
  const { container } = render(ui([]));
  expect(container).toBeEmptyDOMElement();
});

test('fewer photos than the open one: the last photo, not a broken picture', () => {
  const { swipeTo, active, srcs, rerender } = setup(pics(3));
  swipeTo(WIDTH * 2);
  rerender(ui(pics(2, 'b')));
  expect(active()).toBe(2);
  expect(srcs()).toContain('https://x.test/b2.jpg');
  expect(srcs().join()).not.toMatch(/undefined/);
});
