import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router';
import { I18nProvider } from '../../i18n';
import { MemoryMap } from './MemoryMap';
import { _resetPlacesCache } from './places';

// react-router-dom v7 pulls 'react-router/dom', which CRA's jest resolver
// cannot see (same workaround as Layout.test.jsx).
jest.mock('react-router-dom', () => require('react-router'));

const GEO = {
  ua: { lon0: 20, lat1: 54, k: 0.66, s: 60, countries: [{ id: 'UKR', d: 'M0 0L10 0L10 10Z' }, { id: 'RUS', d: 'M20 0L30 0L30 10Z' }] },
  world: [{ id: 'UKR', r: [[220, 440, 380, 440, 380, 520, 220, 520]] }, { id: 'RUS', r: [[300, 500, 1900, 500, 1900, 750, 300, 750]] }],
};
const PIN = {
  id: '11111111-1111-1111-1111-111111111111', from_name: 'Полтава', from_lat: 49.59, from_lng: 34.55,
  to_name: '', to_lat: null, to_lng: null, since: 1960, who: 'mama', text: 'Мама додавала квасолю й трохи груш.', signature: 'Ірина',
};

let posted = null;
const reply = (data, status = 200) => Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(data) });

beforeEach(() => {
  localStorage.clear();
  localStorage.setItem('lang', 'uk');
  _resetPlacesCache();
  posted = null;
  global.fetch = jest.fn((url, opts = {}) => {
    const u = String(url);
    if (u.endsWith('/memory/geo.json')) return reply(GEO);
    if (u.includes('/memory/places/')) return reply([['Решетилівка', 'Reshetylivka', 49.563, 34.079, '18', 13]]);
    if (u.includes('/memory/world.json')) return reply([]);
    if (u.includes('/memory/start/')) return reply({ token: 'ticket' });
    if (u.includes('/memory/pins/') && opts.method === 'POST') {
      posted = JSON.parse(opts.body);
      return reply({ pin: { ...PIN, id: '22222222-2222-2222-2222-222222222222', from_name: posted.from_name, from_lat: 49.56, from_lng: 34.08, text: posted.text }, status: 'visible' }, 201);
    }
    if (u.includes('/memory/pins/')) return reply({ count: 1, results: [PIN] });
    return reply({}, 404);
  });
});

const renderAt = (path) => render(
  <I18nProvider>
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/pamyat" element={<MemoryMap />} />
        <Route path="/pamyat/:pinId" element={<MemoryMap />} />
      </Routes>
    </MemoryRouter>
  </I18nProvider>
);

describe('Мапа памʼяті Борщу', () => {
  it('shows the map, the families on it and one button', async () => {
    renderAt('/pamyat');
    expect(screen.getByRole('heading', { name: 'Мапа памʼяті Борщу' })).toBeInTheDocument();
    expect(await screen.findByText('1 родина вже на мапі')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Постав Борщ своєї родини' })).toBeInTheDocument();
    // on the globe the words of the ocean lie along parallels through russia,
    // in one line or, where russia is a narrow band, in two
    // (copies of the words are drawn off the map too, to measure them)
    fireEvent.click(screen.getByRole('button', { name: 'Світ' }));
    await waitFor(() => expect(document.querySelectorAll('textPath').length).toBeGreaterThan(0));
    const onPaths = [...document.querySelectorAll('textPath')].map((el) => el.textContent).join(' ');
    expect(onPaths).toBe('Борщевий океан');
  });

  it('puts a family borshch on the map in three steps, with no sign-up', async () => {
    renderAt('/pamyat');
    fireEvent.click(screen.getByRole('button', { name: 'Постав Борщ своєї родини' }));
    expect(screen.getByText('Крок 1 із 3')).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('Назва села чи міста'), { target: { value: 'Реш' } });
    fireEvent.click(await screen.findByRole('option', { name: /Решетилівка/ }, { timeout: 2000 }));
    fireEvent.click(screen.getByRole('button', { name: 'Далі' }));

    expect(screen.getByText('А де його варять тепер?')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Далі' })); // «там само»

    fireEvent.change(screen.getByLabelText('Що в ньому особливого?'), { target: { value: 'Бабуся кидала галушки лише в неділю.' } });
    fireEvent.click(screen.getByRole('button', { name: 'Бабуся' }));
    fireEvent.click(screen.getByRole('button', { name: 'Поставити на мапу' }));

    expect(await screen.findByText('Твій Борщ на мапі!')).toBeInTheDocument();
    expect(posted).toMatchObject({ from_name: 'Решетилівка', token: 'ticket', website: '', who: 'babusya', to_name: '' });
    const threads = screen.getByRole('link', { name: 'Поділитися в Threads' });
    expect(threads.getAttribute('href')).toMatch(/^https:\/\/www\.threads\.net\/intent\/post\?text=/);
    expect(decodeURIComponent(threads.getAttribute('href'))).toContain('/pamyat/22222222-2222-2222-2222-222222222222');
  });

  it('asks for the form ticket again when it did not come, so the pin still goes', async () => {
    // the first ticket is lost (no network for a moment), the next ones come
    const base = global.fetch;
    let asked = 0;
    global.fetch = jest.fn((url, opts) => {
      if (String(url).includes('/memory/start/')) {
        asked += 1;
        if (asked === 1) return Promise.reject(new TypeError('Failed to fetch'));
      }
      return base(url, opts);
    });
    renderAt('/pamyat');
    fireEvent.click(screen.getByRole('button', { name: 'Постав Борщ своєї родини' }));
    fireEvent.change(screen.getByLabelText('Назва села чи міста'), { target: { value: 'Реш' } });
    fireEvent.click(await screen.findByRole('option', { name: /Решетилівка/ }, { timeout: 2000 }));
    fireEvent.click(screen.getByRole('button', { name: 'Далі' }));
    fireEvent.click(screen.getByRole('button', { name: 'Далі' }));
    fireEvent.change(screen.getByLabelText('Що в ньому особливого?'), { target: { value: 'Бабуся кидала галушки лише в неділю.' } });
    // the sheet asked again by itself a second later
    await waitFor(() => expect(asked).toBe(2), { timeout: 3000 });
    fireEvent.click(screen.getByRole('button', { name: 'Поставити на мапу' }));
    expect(await screen.findByText('Твій Борщ на мапі!')).toBeInTheDocument();
    expect(posted).toMatchObject({ token: 'ticket' });
  });

  it('says what is wrong before anything is sent', async () => {
    renderAt('/pamyat');
    fireEvent.click(screen.getByRole('button', { name: 'Постав Борщ своєї родини' }));
    fireEvent.click(screen.getByRole('button', { name: 'Далі' }));
    expect(screen.getByRole('alert')).toHaveTextContent('Обери або впиши місце.');
    expect(posted).toBeNull();
  });

  it('opens a find with its source from a shared link', async () => {
    renderAt('/pamyat/h-1584-kyiv');
    const card = await screen.findByRole('dialog');
    expect(within(card).getByText('«Кожен варить його вдома»')).toBeInTheDocument();
    expect(within(card).getByRole('link', { name: 'Історична правда, 2020' })).toHaveAttribute('href', 'https://www.istpravda.com.ua/articles/2020/11/3/158395/');
    await waitFor(() => expect(global.fetch).toHaveBeenCalled());
  });
});
