import { featureFlag } from '../analytics';

/**
 * Which way out of the app's browser the sign-in panel leads with (NAV-249).
 *
 *  - `open`: the «Відкрити в Safari» button (iOS `x-safari-https://`, an
 *    Android intent), «Скопіювати посилання» under it. What shipped in #97.
 *  - `copy`: no Safari button; a big «Скопіювати посилання» and the ⋯ →
 *    «Відкрити в браузері» route spelled out. The way back if the button
 *    keeps doing nothing: on 07–10.12.2026 three people tapped it 13 times
 *    in Threads on iOS, and not one of them arrived in Safari.
 *
 * Which one is decided without a release: the PostHog feature flag
 * `inapp-copy-first` turns `copy` on. `?nb_inapp=copy` (or `open`) in the
 * address overrides it for this tab, to check either from a phone.
 */
export const COPY_FIRST_FLAG = 'inapp-copy-first';
const PARAM = 'nb_inapp';
const KEY = 'nb:inapp-mode';
const MODES = new Set(['open', 'copy']);

const session = () => {
  try {
    return window.sessionStorage;
  } catch (e) {
    return null;
  }
};

/** Reads `?nb_inapp=` once into this tab; the address keeps it, harmlessly. */
const override = () => {
  try {
    const asked = new URL(window.location.href).searchParams.get(PARAM);
    if (MODES.has(asked)) session()?.setItem(KEY, asked);
    const kept = session()?.getItem(KEY);
    return MODES.has(kept) ? kept : null;
  } catch (e) {
    return null;
  }
};

export const inAppMode = () => override() || (featureFlag(COPY_FIRST_FLAG) === true ? 'copy' : 'open');
