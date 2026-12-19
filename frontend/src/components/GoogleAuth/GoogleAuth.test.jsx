import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { I18nProvider } from '../../i18n';
import { GoogleAuth } from './GoogleAuth';
import { featureFlag, onFeatureFlags, track } from '../../analytics';

jest.mock('../../analytics', () => ({
  track: jest.fn(),
  distinctId: () => '019b1a2c-7d4e-7f00-8a11-0123456789ab',
  featureFlag: jest.fn(),
  onFeatureFlags: jest.fn(),
}));
// jsdom lives on http://localhost and only https pages can be handed over;
// the payload itself is the real one
jest.mock('../../services/handoff', () => {
  const real = jest.requireActual('../../services/handoff');
  return { ...real, handoffUrl: (href, opts) => real.handoffUrl(href, opts).replace('http://localhost', 'https://map.navernyborshchu.com') };
});

const THREADS_IOS = 'Mozilla/5.0 (iPhone; CPU iPhone OS 26_6_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/23G83 Barcelona 456.0.0.32.61 (iPhone18,1; iOS 26_6_1; uk_UA; uk; scale=3.00; 1206x2622; IABMV/1; 1114829568)';
const realUA = navigator.userAgent;
const decodeHandoff = (link) => {
  const b64 = new URL(link).searchParams.get('nb_handoff').replace(/-/g, '+').replace(/_/g, '/');
  return JSON.parse(decodeURIComponent(escape(atob(b64 + '='.repeat((4 - (b64.length % 4)) % 4)))));
};
const setUA = (ua) => Object.defineProperty(window.navigator, 'userAgent', { value: ua, configurable: true });
const INSTAGRAM_IOS = 'Mozilla/5.0 (iPhone; CPU iPhone OS 26_4_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/23E254 Instagram 424.1.0.31.54 (iPhone18,4; iOS 26_4_1; en_GB; en-GB; scale=3.00; 1260x2736; IABMV/1; 933996394) NW/3 Safari/604.1';
const FACEBOOK_IOS = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 [FBAN/FBIOS;FBAV/480.0.0.40.108;FBBV/123;FBDV/iPhone15,2;FBMD/iPhone;FBSN/iOS;FBSV/18.5;FBSS/3;FBLC/uk_UA;FBOP/5]';
// Every address the page navigates itself to, while `run` runs
const catchNavigations = async (run) => {
  const assigned = [];
  const realLocation = window.location;
  delete window.location;
  window.location = { ...realLocation, href: realLocation.href, pathname: realLocation.pathname };
  Object.defineProperty(window.location, 'href', {
    get: () => realLocation.href,
    set: (v) => assigned.push(v),
    configurable: true,
  });
  try {
    await run();
  } finally {
    window.location = realLocation;
  }
  return assigned;
};
const withRating = () => {
  window.history.replaceState(null, '', '/borsch/abc/evaluations');
  sessionStorage.setItem('nb:quest-draft:rate:abc', JSON.stringify({ version: 2, step: 9, values: { answers: { overall: 8 }, comment: '' } }));
};

// Google Identity Services, as much of it as the component touches
let gis;
const installGoogle = () => {
  gis = {
    initialize: jest.fn(),
    renderButton: jest.fn((el) => {
      const b = document.createElement('div');
      b.setAttribute('role', 'button');
      b.textContent = 'Google rendered button';
      el.appendChild(b);
    }),
    prompt: jest.fn(),
  };
  window.google = { accounts: { id: gis } };
};
// what Google calls after the person picks an account in its window
const googleSignsIn = (credential = 'google-id-token') => {
  const { callback } = gis.initialize.mock.calls.at(-1)[0];
  return act(async () => { await callback({ credential, select_by: 'btn' }); });
};

const renderAuth = (props) => render(
  <I18nProvider>
    <GoogleAuth onSuccess={jest.fn()} {...props} />
  </I18nProvider>
);

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
  localStorage.setItem('lang', 'uk');
  track.mockClear();
  // like posthog-js: flags already loaded call back at once
  onFeatureFlags.mockImplementation((cb) => {
    cb();
    return () => {};
  });
  delete window.google;
  setUA(realUA);
});

afterEach(() => {
  jest.useRealTimers();
});

it('renders Google\'s own button and never relies on One Tap', () => {
  installGoogle();
  renderAuth();

  expect(gis.initialize).toHaveBeenCalledTimes(1);
  expect(gis.initialize.mock.calls[0][0]).toMatchObject({ ux_mode: 'popup', auto_select: false });
  expect(gis.renderButton).toHaveBeenCalledTimes(1);
  const [el, options] = gis.renderButton.mock.calls[0];
  expect(el).toBe(screen.getByTestId('google-button-slot'));
  expect(options).toMatchObject({ text: 'continue_with', shape: 'pill', locale: 'uk' });
  expect(options.width).toBeGreaterThanOrEqual(200);
  expect(options.width).toBeLessThanOrEqual(400);
  expect(screen.getByRole('button', { name: 'Google rendered button' })).toBeInTheDocument();
  // One Tap is what silently did nothing for five of ten people
  expect(gis.prompt).not.toHaveBeenCalled();
});

it('hands Google\'s credential to onSuccess', async () => {
  installGoogle();
  const onSuccess = jest.fn(async () => {});
  renderAuth({ onSuccess });
  await googleSignsIn('abc.def.ghi');
  expect(onSuccess).toHaveBeenCalledWith({ credential: 'abc.def.ghi', select_by: 'btn' });
  expect(screen.queryByRole('alert')).not.toBeInTheDocument();
});

it('says so when signing in fails after Google, instead of a button that seems dead', async () => {
  installGoogle();
  const onSuccess = jest.fn(async () => { throw new Error('Google auth request failed'); });
  jest.spyOn(console, 'error').mockImplementation(() => {});
  renderAuth({ onSuccess });
  await googleSignsIn();
  // ти, as everywhere else in the app
  expect(await screen.findByRole('alert')).toHaveTextContent('Не вдалося увійти через Google. Спробуй ще раз.');
  expect(track).toHaveBeenCalledWith('auth_google_failed', { stage: 'app', in_app: false });
  console.error.mockRestore();
});

it('re-uses one Google setup across renders: a new handler does not initialise it again', () => {
  installGoogle();
  const { rerender } = renderAuth({ onSuccess: jest.fn() });
  rerender(<I18nProvider><GoogleAuth onSuccess={jest.fn()} /></I18nProvider>);
  rerender(<I18nProvider><GoogleAuth onSuccess={jest.fn()} /></I18nProvider>);
  expect(gis.initialize).toHaveBeenCalledTimes(1);
});

it('the latest handler is the one called', async () => {
  installGoogle();
  const first = jest.fn();
  const second = jest.fn();
  const { rerender } = renderAuth({ onSuccess: first });
  rerender(<I18nProvider><GoogleAuth onSuccess={second} /></I18nProvider>);
  await googleSignsIn();
  expect(first).not.toHaveBeenCalled();
  expect(second).toHaveBeenCalledTimes(1);
});

it('waits for Google\'s script, then shows the button', () => {
  jest.useFakeTimers();
  renderAuth();
  expect(screen.getByRole('button', { name: /Продовжити з Google/ })).toBeDisabled();
  installGoogle();
  act(() => { jest.advanceTimersByTime(250); });
  expect(gis.renderButton).toHaveBeenCalledTimes(1);
  expect(screen.queryByRole('button', { name: /Продовжити з Google/ })).not.toBeInTheDocument();
});

it('explains a script that never came (blocker, network) and still takes it if it comes late', () => {
  jest.useFakeTimers();
  renderAuth();
  act(() => { jest.advanceTimersByTime(9000); });
  expect(screen.getByRole('alert')).toHaveTextContent('Вхід Google не завантажився');
  expect(track).toHaveBeenCalledWith('auth_google_unavailable', { in_app: false });
  installGoogle();
  act(() => { jest.advanceTimersByTime(250); });
  expect(gis.renderButton).toHaveBeenCalledTimes(1);
  expect(screen.queryByRole('alert')).not.toBeInTheDocument();
});

it('disabled (terms not accepted) covers Google\'s button so it cannot be tapped', () => {
  installGoogle();
  const { container } = renderAuth({ disabled: true });
  const box = screen.getByTestId('google-button-slot').parentElement;
  expect(box).toHaveAttribute('title', 'Погодьтесь з умовами користування');
  expect(container.querySelector('[aria-hidden="true"]')).toBeInTheDocument();
});

it('disabled means no sign-in at all, even if Google\'s button was reached from the keyboard', async () => {
  installGoogle();
  const onSuccess = jest.fn();
  renderAuth({ disabled: true, onSuccess });
  // Tab cannot reach the frame…
  expect(screen.getByTestId('google-button-slot')).toHaveAttribute('inert');
  // …and a credential that arrives anyway is dropped
  await googleSignsIn();
  expect(onSuccess).not.toHaveBeenCalled();
  expect(track).toHaveBeenCalledWith('auth_google_blocked', { in_app: false });
});

it('turns back on once the terms are accepted', async () => {
  installGoogle();
  const onSuccess = jest.fn();
  const { rerender } = renderAuth({ disabled: true, onSuccess });
  rerender(<I18nProvider><GoogleAuth disabled={false} onSuccess={onSuccess} /></I18nProvider>);
  expect(screen.getByTestId('google-button-slot')).not.toHaveAttribute('inert');
  await googleSignsIn();
  expect(onSuccess).toHaveBeenCalledTimes(1);
});

describe('inside Threads', () => {
  beforeEach(() => setUA(THREADS_IOS));

  it('says Google will not sign in here and offers Safari, before the button', () => {
    installGoogle();
    renderAuth();
    expect(screen.getByText('У браузері Threads Google не дає увійти')).toBeInTheDocument();
    const open = screen.getByRole('button', { name: 'Відкрити в Safari' });
    const google = screen.getByRole('button', { name: 'Google rendered button' });
    // the way out comes first on the screen
    expect(open.compareDocumentPosition(google) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('opens Safari as a new window, the one way Threads lets it out, with the answers in the link', async () => {
    installGoogle();
    withRating();
    const open = jest.spyOn(window, 'open').mockImplementation(() => null);
    try {
      const assigned = await catchNavigations(async () => {
        renderAuth();
        await userEvent.click(screen.getByRole('button', { name: 'Відкрити в Safari' }));
      });
      // a page navigation to x-safari-https is what Threads dropped, 18 taps out of 18
      expect(assigned).toHaveLength(0);
      expect(open).toHaveBeenCalledTimes(1);
      const [target, name] = open.mock.calls[0];
      expect(name).toBe('_blank');
      expect(target).toMatch(/^x-safari-https:\/\/map\.navernyborshchu\.com\/borsch\/abc\/evaluations\?nb_handoff=[A-Za-z0-9_-]+$/);
      expect(track).toHaveBeenCalledWith('auth_open_in_browser', { app: 'Threads', os: 'ios', scheme: true, method: 'window' });
      // the first step of the funnel, and its id in the link for the next two
      const click = track.mock.calls.find(([event]) => event === 'handoff_click')[1];
      expect(click).toEqual({
        handoff_id: expect.stringMatching(/^[a-z0-9]{6,40}$/),
        handoff_source: 'threads',
        handoff_kind: 'rate',
        handoff_via: 'open',
        carried: true,
        os: 'ios',
        mode: 'open',
        scheme: true,
        method: 'window',
      });
      const sent = decodeHandoff(target.replace('x-safari-https://', 'https://'));
      expect(sent.draft.answers).toEqual({ overall: 8 });
      expect(sent.m).toEqual({
        id: click.handoff_id,
        source: 'threads',
        kind: 'rate',
        via: 'open',
        ph: '019b1a2c-7d4e-7f00-8a11-0123456789ab',
        at: expect.any(Number),
      });
      expect(Math.abs(sent.m.at - Date.now() / 1000)).toBeLessThan(60);
    } finally {
      open.mockRestore();
      window.history.replaceState(null, '', '/');
    }
  });

  it('one panel, one id: the address, the button and the copied link share it', async () => {
    installGoogle();
    window.history.replaceState(null, '', '/borsch/abc/evaluations');
    sessionStorage.setItem('nb:quest-draft:rate:abc', JSON.stringify({ version: 2, step: 9, values: { answers: { overall: 8 }, comment: '' } }));
    const writeText = jest.fn(async () => {});
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    try {
      const { unmount } = renderAuth();
      const inAddress = decodeHandoff(window.location.href).m;
      expect(inAddress).toMatchObject({ source: 'threads', kind: 'rate', via: 'address' });
      await userEvent.click(screen.getByRole('button', { name: 'Скопіювати посилання' }));
      await waitFor(() => expect(writeText).toHaveBeenCalled());
      const copied = decodeHandoff(writeText.mock.calls[0][0]).m;
      expect(copied).toMatchObject({ id: inAddress.id, via: 'copy' });
      expect(track).toHaveBeenCalledWith('handoff_click', expect.objectContaining({
        handoff_id: inAddress.id, handoff_via: 'copy', carried: true, ok: true,
      }));
      unmount();
    } finally {
      window.history.replaceState(null, '', '/');
    }
  });

  it('copies the link for the ⋯ menu route', async () => {
    installGoogle();
    const writeText = jest.fn(async () => {});
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    renderAuth();
    await userEvent.click(screen.getByRole('button', { name: 'Скопіювати посилання' }));
    await waitFor(() => expect(screen.getByRole('button', { name: /Скопійовано/ })).toBeInTheDocument());
    expect(writeText).toHaveBeenCalledWith(expect.stringMatching(/^https:\/\/map\.navernyborshchu\.com\//));
  });

  describe('says what travels and what does not', () => {
    const RATE = '/borsch/abc/evaluations';
    const withDraft = () => sessionStorage.setItem('nb:quest-draft:rate:abc', JSON.stringify({
      version: 2, step: 9, values: { answers: { overall: 8 }, comment: 'Смачний' },
    }));
    afterEach(() => window.history.replaceState(null, '', '/'));

    it('a rating with answers: they come along, and the address carries them for the ⋯ menu', () => {
      installGoogle();
      window.history.replaceState(null, '', `${RATE}?utm_source=threads`);
      withDraft();
      const { unmount } = renderAuth();
      expect(screen.getByText(/а твої відповіді перенесуться разом зі сторінкою/)).toBeInTheDocument();
      expect(screen.queryByText(/дані відповіді/)).not.toBeInTheDocument();
      const here = new URL(window.location.href);
      expect(here.pathname).toBe(RATE);
      expect(here.searchParams.get('utm_source')).toBe('threads');
      expect(here.searchParams.get('nb_handoff')).toMatch(/^[A-Za-z0-9_-]+$/);
      // signed in, another screen: the address is clean again
      unmount();
      expect(window.location.search).toBe('?utm_source=threads');
    });

    it.each([
      ['/login', null],
      ['/t/ABC123', null],
      ['/tip/new', null],
      ['/borsch/abc/evaluations', null], // a rating with nothing answered yet
    ])('%s: nothing travels, so it says to start there, and the address stays as it is', (path, draft) => {
      installGoogle();
      window.history.replaceState(null, '', path);
      if (draft) sessionStorage.setItem(draft[0], JSON.stringify(draft[1]));
      renderAuth();
      expect(screen.getByText('Відкрий сторінку у звичайному браузері, увійди й почни там. З цього вікна туди нічого не переноситься.')).toBeInTheDocument();
      expect(screen.queryByText(/перенесуться/)).not.toBeInTheDocument();
      expect(window.location.pathname).toBe(path);
      expect(window.location.search).toBe('');
    });

    it('a completed add-borsch draft travels to the browser that can sign in', () => {
      installGoogle();
      window.history.replaceState(null, '', '/add-borsch/select-place/new');
      sessionStorage.setItem('nb:quest-draft:add-borsch', JSON.stringify({
        version: 2,
        step: 13,
        values: { overall: 8, meatType: 'Свинина', name: 'Борщ', price: '220', weight: '350', comment: '' },
        context: { place: { name: 'Криївка', location: { lat: 49.84, lng: 24.03 } }, street: 'Ринок, 14', city: 'Львів', country: 'Україна' },
      }));
      renderAuth();
      expect(screen.getByText(/а твої відповіді перенесуться разом зі сторінкою/)).toBeInTheDocument();
      expect(new URL(window.location.href).searchParams.get('nb_handoff')).toMatch(/^[A-Za-z0-9_-]+$/);
    });
  });

  it('no «Відкрити в браузері» where no link can open one (Instagram on iPad looks like a Mac)', () => {
    setUA('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Instagram 410.0.0.25.88 (iPad13,16; iPadOS 18_1; uk_UA; uk; scale=2.00; 1640x2360; 862365470)');
    installGoogle();
    renderAuth();
    expect(screen.getByText('У браузері Instagram Google не дає увійти')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Відкрити в/ })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Скопіювати посилання' })).toBeInTheDocument();
    expect(screen.getByText('Натисни ⋯ у кутку екрана й обери «Відкрити в браузері».')).toBeInTheDocument();
  });

  it('when copying fails, the link is there to select by hand', async () => {
    installGoogle();
    window.history.replaceState(null, '', '/login');
    Object.defineProperty(navigator, 'clipboard', { value: { writeText: jest.fn(async () => { throw new Error('denied'); }) }, configurable: true });
    const execCommand = document.execCommand;
    document.execCommand = jest.fn(() => false);
    try {
      renderAuth();
      await userEvent.click(screen.getByRole('button', { name: 'Скопіювати посилання' }));
      const field = await screen.findByRole('textbox', { name: 'Посилання на цю сторінку' });
      expect(field).toHaveValue('https://map.navernyborshchu.com/login');
      expect(field).toHaveAttribute('readonly');
      expect(screen.getByText('Не вийшло скопіювати. Виділи посилання нижче й скопіюй його.')).toBeInTheDocument();
      expect(track).toHaveBeenCalledWith('auth_copy_link', { app: 'Threads', ok: false });
    } finally {
      document.execCommand = execCommand;
      window.history.replaceState(null, '', '/');
    }
  });
});

describe('copy first, the way back if «Відкрити в Safari» does nothing (NAV-249)', () => {
  beforeEach(() => {
    setUA(THREADS_IOS);
    featureFlag.mockReset();
  });
  afterEach(() => window.history.replaceState(null, '', '/'));

  it('by default leads with Safari, as shipped, and says so in the panel event', () => {
    installGoogle();
    renderAuth();
    expect(screen.getByRole('button', { name: 'Відкрити в Safari' })).toBeInTheDocument();
    expect(track).toHaveBeenCalledWith('handoff_panel_shown', expect.objectContaining({
      handoff_source: 'threads', mode: 'open', can_open: true, carried: false,
    }));
  });

  it('the PostHog flag hides the Safari button and makes copying the main action', async () => {
    featureFlag.mockImplementation((key) => key === 'inapp-copy-first');
    installGoogle();
    const writeText = jest.fn(async () => {});
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    renderAuth();
    expect(screen.queryByRole('button', { name: /Відкрити в/ })).not.toBeInTheDocument();
    const copy = screen.getByRole('button', { name: 'Скопіювати посилання' });
    expect(copy).toHaveClass('openBtn');
    expect(screen.getByText('Потім натисни ⋯ у кутку екрана й обери «Відкрити в браузері». Або встав посилання в Safari чи Chrome.')).toBeInTheDocument();
    expect(screen.queryByText(/Не відкривається\?/)).not.toBeInTheDocument();
    await userEvent.click(copy);
    await waitFor(() => expect(writeText).toHaveBeenCalled());
    expect(track).toHaveBeenCalledWith('handoff_click', expect.objectContaining({ handoff_via: 'copy', mode: 'copy' }));
    expect(track).toHaveBeenCalledWith('handoff_panel_shown', expect.objectContaining({ mode: 'copy' }));
  });

  it('waits for flags that are still loading, so the panel event logs the mode people saw', () => {
    jest.useFakeTimers();
    try {
      let loaded;
      onFeatureFlags.mockImplementationOnce((cb) => {
        loaded = cb;
        return () => {};
      });
      installGoogle();
      renderAuth();
      expect(track).not.toHaveBeenCalledWith('handoff_panel_shown', expect.anything());
      expect(screen.getByRole('button', { name: 'Відкрити в Safari' })).toBeInTheDocument();
      featureFlag.mockImplementation((key) => key === 'inapp-copy-first');
      act(() => loaded());
      expect(screen.queryByRole('button', { name: /Відкрити в/ })).not.toBeInTheDocument();
      expect(track).toHaveBeenCalledWith('handoff_panel_shown', expect.objectContaining({ mode: 'copy', flags: 'loaded' }));
      expect(track.mock.calls.filter(([e]) => e === 'handoff_panel_shown')).toHaveLength(1);
    } finally {
      jest.useRealTimers();
    }
  });

  it('logs the panel anyway when flags never come (PostHog blocked)', () => {
    jest.useFakeTimers();
    try {
      onFeatureFlags.mockImplementationOnce(() => () => {});
      installGoogle();
      renderAuth();
      expect(track).not.toHaveBeenCalledWith('handoff_panel_shown', expect.anything());
      act(() => jest.advanceTimersByTime(3000));
      expect(track).toHaveBeenCalledWith('handoff_panel_shown', expect.objectContaining({ mode: 'open', flags: 'timeout' }));
    } finally {
      jest.useRealTimers();
    }
  });

  it('?nb_inapp= picks either one for this tab, whatever the flag says', () => {
    featureFlag.mockImplementation(() => true);
    installGoogle();
    window.history.replaceState(null, '', '/login?nb_inapp=open');
    const { unmount } = renderAuth();
    expect(screen.getByRole('button', { name: 'Відкрити в Safari' })).toBeInTheDocument();
    unmount();
    // the tab remembers it without the parameter
    window.history.replaceState(null, '', '/login');
    renderAuth();
    expect(screen.getByRole('button', { name: 'Відкрити в Safari' })).toBeInTheDocument();
  });

  it('?nb_inapp=copy turns it on with no flag at all', () => {
    installGoogle();
    window.history.replaceState(null, '', '/login?nb_inapp=copy');
    renderAuth();
    expect(screen.queryByRole('button', { name: /Відкрити в/ })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Скопіювати посилання' })).toHaveClass('openBtn');
  });
});

describe('«Відкрити в Safari» that did not open: the copy route comes by itself (NAV-249)', () => {
  let open;
  const results = () => track.mock.calls.filter(([e]) => e === 'handoff_open_result').map(([, p]) => p);
  beforeEach(() => {
    setUA(THREADS_IOS);
    featureFlag.mockReset();
    open = jest.spyOn(window, 'open').mockImplementation(() => null);
    jest.useFakeTimers();
  });
  afterEach(() => {
    open.mockRestore();
    jest.useRealTimers();
    window.history.replaceState(null, '', '/');
  });
  const tap = (name = 'Відкрити в Safari') => act(() => { screen.getByRole('button', { name }).click(); });

  it('still on the page 2.5 s after the tap: no Safari button any more, copying leads, with what to do', () => {
    installGoogle();
    withRating();
    renderAuth();
    tap();
    act(() => jest.advanceTimersByTime(2000));
    // not yet: leaving for Safari can take a moment
    expect(screen.getByRole('button', { name: 'Відкрити в Safari' })).toBeInTheDocument();
    act(() => jest.advanceTimersByTime(500));
    expect(screen.queryByRole('button', { name: /Відкрити в/ })).not.toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent('Не відкрилось? Скопіюй посилання.');
    expect(screen.getByRole('button', { name: 'Скопіювати посилання' })).toHaveClass('openBtn');
    expect(screen.getByText('Потім натисни ⋯ у кутку екрана й обери «Відкрити в браузері». Або встав посилання в Safari чи Chrome.')).toBeInTheDocument();
    const click = track.mock.calls.find(([e]) => e === 'handoff_click')[1];
    expect(results()).toEqual([{
      handoff_id: click.handoff_id,
      handoff_source: 'threads',
      handoff_kind: 'rate',
      os: 'ios',
      method: 'window',
      result: 'stayed',
      signal: null,
      waited_ms: 2500,
    }]);
  });

  it('a copy after that says it came after the Safari tap', async () => {
    installGoogle();
    const writeText = jest.fn(async () => {});
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    renderAuth();
    tap();
    act(() => jest.advanceTimersByTime(2500));
    await act(async () => { screen.getByRole('button', { name: 'Скопіювати посилання' }).click(); });
    expect(writeText).toHaveBeenCalledWith(expect.stringMatching(/^https:\/\/map\.navernyborshchu\.com\//));
    expect(track).toHaveBeenCalledWith('handoff_click', expect.objectContaining({ handoff_via: 'copy', open_tried: true }));
  });

  it('five taps in a row: one watch from the first, the copy route 2.5 s after it', () => {
    installGoogle();
    renderAuth();
    tap();
    act(() => jest.advanceTimersByTime(1000));
    tap(); tap(); tap(); tap();
    expect(open).toHaveBeenCalledTimes(5);
    act(() => jest.advanceTimersByTime(1500));
    expect(screen.queryByRole('button', { name: /Відкрити в/ })).not.toBeInTheDocument();
    expect(results()).toHaveLength(1);
    expect(track.mock.calls.filter(([e]) => e === 'handoff_click')).toHaveLength(5);
  });

  it('the page went to the background: logged as left', () => {
    installGoogle();
    renderAuth();
    tap();
    const state = jest.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden');
    act(() => { document.dispatchEvent(new Event('visibilitychange')); });
    state.mockRestore();
    act(() => jest.advanceTimersByTime(2500));
    expect(results()).toEqual([expect.objectContaining({ method: 'window', result: 'left', signal: 'hidden' })]);
  });

  it('the app switch blurred the window: logged as left', () => {
    installGoogle();
    renderAuth();
    tap();
    act(() => { window.dispatchEvent(new Event('blur')); });
    // then the page goes too: the first sign is the one logged
    act(() => { window.dispatchEvent(new Event('pagehide')); });
    act(() => jest.advanceTimersByTime(2500));
    expect(results()).toEqual([expect.objectContaining({ result: 'left', signal: 'blur' })]);
  });

  it('the page was put away (pagehide): logged as left', () => {
    installGoogle();
    renderAuth();
    tap();
    act(() => { window.dispatchEvent(new Event('pagehide')); });
    act(() => jest.advanceTimersByTime(2500));
    expect(results()).toEqual([expect.objectContaining({ result: 'left', signal: 'pagehide' })]);
  });

  it('listens only while it waits: nothing stays attached to the window after', () => {
    const add = jest.spyOn(window, 'addEventListener');
    const remove = jest.spyOn(window, 'removeEventListener');
    try {
      installGoogle();
      renderAuth();
      tap();
      act(() => jest.advanceTimersByTime(2500));
      ['pagehide', 'blur'].forEach((type) => {
        const added = add.mock.calls.filter(([t]) => t === type).map(([, fn]) => fn);
        const removed = remove.mock.calls.filter(([t]) => t === type).map(([, fn]) => fn);
        expect(added.length).toBeGreaterThan(0);
        added.forEach((fn) => expect(removed).toContain(fn));
      });
    } finally {
      add.mockRestore();
      remove.mockRestore();
    }
  });

  it('a timer that ran only once the app came back (Safari was up in between): logged as left', () => {
    installGoogle();
    renderAuth();
    tap();
    // iOS holds the timers of an app in the background: the clock moves on, the timer waits
    jest.setSystemTime(Date.now() + 60000);
    act(() => jest.advanceTimersByTime(2500));
    expect(results()).toEqual([expect.objectContaining({ result: 'left', signal: 'late', waited_ms: 62500 })]);
    // whoever comes back to this page is shown the copy route all the same
    expect(screen.queryByRole('button', { name: /Відкрити в/ })).not.toBeInTheDocument();
  });

  it('a panel that is gone before the wait is over logs nothing and leaves nothing behind', () => {
    installGoogle();
    const { unmount } = renderAuth();
    tap();
    unmount();
    act(() => jest.advanceTimersByTime(5000));
    expect(results()).toHaveLength(0);
  });

  it('Instagram on iOS: a real link to its own extbrowser, with the answers as of the tap', () => {
    setUA(INSTAGRAM_IOS);
    installGoogle();
    withRating();
    renderAuth();
    expect(screen.getByText('У браузері Instagram Google не дає увійти')).toBeInTheDocument();
    const link = screen.getByRole('link', { name: 'Відкрити в браузері' });
    expect(link).toHaveClass('openBtn');
    expect(link.getAttribute('href')).toMatch(/^instagram:\/\/extbrowser\/\?url=https%3A%2F%2Fmap\.navernyborshchu\.com%2Fborsch%2Fabc%2Fevaluations%3Fnb_handoff%3D/);
    // what the link is followed to, after the page's own handler ran (jsdom does not navigate)
    let followed = null;
    const follow = (e) => {
      followed = e.target.closest('a')?.getAttribute('href');
      e.preventDefault();
    };
    document.addEventListener('click', follow);
    try {
      act(() => { link.click(); });
    } finally {
      document.removeEventListener('click', follow);
    }
    expect(open).not.toHaveBeenCalled();
    const exit = new URL(followed);
    expect(`${exit.protocol}//${exit.host}${exit.pathname}`).toBe('instagram://extbrowser/');
    const sent = decodeHandoff(exit.searchParams.get('url'));
    expect(sent.draft.answers).toEqual({ overall: 8 });
    expect(sent.m).toMatchObject({ source: 'instagram', kind: 'rate', via: 'open' });
    expect(track).toHaveBeenCalledWith('handoff_click', expect.objectContaining({ handoff_source: 'instagram', method: 'link' }));
    act(() => jest.advanceTimersByTime(2500));
    expect(results()).toEqual([expect.objectContaining({ handoff_source: 'instagram', method: 'link', result: 'stayed' })]);
    expect(screen.queryByRole('link', { name: 'Відкрити в браузері' })).not.toBeInTheDocument();
  });

  it('other apps keep their page navigation (Facebook on iOS), and get the copy route too', async () => {
    setUA(FACEBOOK_IOS);
    installGoogle();
    const assigned = await catchNavigations(async () => {
      renderAuth();
      tap();
    });
    expect(open).not.toHaveBeenCalled();
    expect(assigned).toEqual([expect.stringMatching(/^x-safari-https:\/\/map\.navernyborshchu\.com\//)]);
    act(() => jest.advanceTimersByTime(2500));
    expect(results()).toEqual([expect.objectContaining({ handoff_source: 'facebook', method: 'location', result: 'stayed' })]);
  });

  it('English, too', () => {
    localStorage.setItem('lang', 'en');
    installGoogle();
    renderAuth();
    tap('Open in Safari');
    act(() => jest.advanceTimersByTime(2500));
    expect(screen.getByRole('alert')).toHaveTextContent('Did not open? Copy the link.');
    expect(screen.getByRole('button', { name: 'Copy link' })).toHaveClass('openBtn');
  });
});
