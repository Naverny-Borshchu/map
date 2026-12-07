// 2 since Оцінювання 3.0 (NAV-216): the answers changed their keys and the
// screens their order, so a draft of the old seven scores is dropped instead
// of opening on the wrong screen with half-understood values.
export const DRAFT_VERSION = 2;
export const ADD_BORSCH_DRAFT_KEY = 'nb:quest-draft:add-borsch';
const VERSION = DRAFT_VERSION;
// This lock belongs to the current page instance, not to the draft. Persisting
// it made a refresh/crash during a request poison the draft forever: the new
// page kept seeing `submitting` and silently refused every retry even though
// the old request no longer existed.
const activeSubmissions = new Set();

const storage = () => {
  try {
    return window.sessionStorage;
  } catch (e) {
    return null;
  }
};

export const readSessionDraft = (key) => {
  try {
    const target = storage();
    const parsed = JSON.parse(target?.getItem(key) || 'null');
    if (parsed?.version === VERSION) return parsed;
    // an older draft is not merely ignored: left behind it would ride into the
    // next write (writeSessionDraft spreads what it reads) and linger
    if (parsed) target?.removeItem(key);
    return null;
  } catch (e) {
    return null;
  }
};

export const writeSessionDraft = (key, patch) => {
  try {
    const target = storage();
    if (!target) return null;
    const next = { version: VERSION, ...(readSessionDraft(key) || {}), ...patch };
    target.setItem(key, JSON.stringify(next));
    return next;
  } catch (e) {
    return null;
  }
};

export const clearSessionDraft = (key) => {
  activeSubmissions.delete(key);
  storage()?.removeItem(key);
};

// Claim synchronously before any network request. Failed writes release the
// claim; successful writes clear the whole draft.
export const claimSessionDraftSubmission = (key) => {
  if (activeSubmissions.has(key)) return false;
  activeSubmissions.add(key);
  writeSessionDraft(key, { submissionState: 'submitting' });
  return true;
};

export const releaseSessionDraftSubmission = (key) => {
  activeSubmissions.delete(key);
  writeSessionDraft(key, { submissionState: 'ready' });
};
