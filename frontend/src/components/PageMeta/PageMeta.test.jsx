import { act, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, useNavigate } from 'react-router';
import { PageMeta } from './PageMeta';
import { I18nProvider, useI18n } from '../../i18n';
import { useBorsch } from '../../context/BorschContext';

jest.mock('react-router-dom', () => require('react-router'));
jest.mock('../../context/BorschContext', () => ({ useBorsch: jest.fn() }));
jest.mock('../../context/PlacesContext', () => ({ usePlaces: () => ({ getPlaceById: () => null }) }));

const row = (id, name, venue) => ({
  id_borsch: id, name, place_id: `p-${id}`, place_name: venue, place_city: 'Київ', overall_rating: '—', rating_count: 0, price: '', weight: '',
});
const ROWS = [row('a', 'Борщ', 'Синя Миска'), row('b', 'Борщ з салом', 'Тиха Піч')];
const load = (loading) => useBorsch.mockReturnValue({
  borsch: loading ? [] : ROWS, loading, getBorschById: (id) => (loading ? undefined : ROWS.find((b) => b.id_borsch === id)),
});

const Controls = () => {
  const navigate = useNavigate();
  const { setLang } = useI18n();
  return (
    <>
      <button onClick={() => navigate('/borsch/b')}>next</button>
      <button onClick={() => navigate('/profile')}>profile</button>
      <button onClick={() => setLang('en')}>en</button>
    </>
  );
};
const tree = (path) => (
  <I18nProvider><MemoryRouter initialEntries={[path]}><PageMeta /><Controls /></MemoryRouter></I18nProvider>
);
const canonical = () => document.querySelector('link[rel="canonical"]')?.getAttribute('href') ?? null;

beforeEach(() => {
  localStorage.setItem('lang', 'uk');
  document.head.innerHTML = '';
  document.title = 'Наверни Борщу';
  load(false);
});

test('поки Борщі вантажаться, стоїть бренд, а не «не знайдено»', () => {
  load(true);
  const { rerender } = render(tree('/borsch/a'));
  expect(document.title).toBe('Наверни Борщу');
  expect(canonical()).toBeNull();
  load(false);
  act(() => rerender(tree('/borsch/a')));
  expect(document.title).toBe('Борщ у закладі «Синя Миска», Київ · Наверни Борщу');
  expect(canonical()).toBe('https://map.navernyborshchu.com/borsch/a');
});

test('перехід між сторінками й зміна мови міняють заголовок', () => {
  render(tree('/borsch/a'));
  fireEvent.click(screen.getByText('next'));
  expect(document.title).toBe('Борщ з салом у закладі «Тиха Піч», Київ · Наверни Борщу');
  fireEvent.click(screen.getByText('en'));
  expect(document.title).toMatch(/ at .+, Kyiv · Naverny Borshchu$/);
  expect(document.documentElement.lang).toBe('en');
  fireEvent.click(screen.getByText('profile'));
  expect(document.title).toBe('Naverny Borshchu');
  expect(canonical()).toBeNull();
});

test('форма оцінки вказує на сторінку свого Борщу', () => {
  render(tree('/borsch/a/evaluations'));
  expect(canonical()).toBe('https://map.navernyborshchu.com/borsch/a');
});

test('Борщу з таким id нема', () => {
  render(tree('/borsch/zzz'));
  expect(document.title).toBe('Борщ не знайдено · Наверни Борщу');
  expect(canonical()).toBeNull();
});

test('збій API не робить живий Борщ «не знайденим»', () => {
  useBorsch.mockReturnValue({ borsch: ROWS, loading: false, loadFailed: true, getBorschById: () => undefined });
  render(tree('/borsch/c'));
  expect(document.title).toBe('Наверни Борщу');
  expect(canonical()).toBeNull();
});
