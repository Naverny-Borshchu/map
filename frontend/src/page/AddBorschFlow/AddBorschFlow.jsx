import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { QuestFlow, XP_PER_STEP } from '../../components/QuestFlow';
import { EmptyState } from '../../components/EmptyState';
import { DailyLimitStop } from '../../components/DailyLimit';
import { isDailyLimitError, useDailyLimit } from '../../hook/useDailyLimit';
import { coinsEarned, emptyAnswers, ratingSteps, restoreAnswers } from '../../components/QuestFlow/answers';
import { placesAPI, borschAPI, commentsAPI } from '../../api';
import { googleAuth } from '../../services/googleAuth';
import { tokenStorage } from '../../services/tokenStorage';
import { useUser } from '../../context/UserContext';
import {
  ADD_BORSCH_DRAFT_KEY,
  claimSessionDraftSubmission,
  clearSessionDraft,
  readSessionDraft,
  releaseSessionDraftSubmission,
  writeSessionDraft,
} from '../../components/QuestFlow/sessionDraft';
import { useT } from '../../i18n';
import { track } from '../../analytics';
import { trackHandoffSaved } from '../../services/handoff';
import { submitAddBorsch, uploadPendingPhotos, emptyProgress, STAGES } from './addBorschSubmit';
import { getPriceChipsForCountry } from '../../utils/currency';
import { WEIGHT_CHIPS } from '../../utils/borschFacts';
import style from './AddBorschFlow.module.scss';

/**
 * Adding a borsch, as a quest instead of a form.
 *
 * The old screen was one page with photo, name, price, weight and meat type,
 * and it asked for all of it BEFORE the person got to say anything about the
 * borsch they had just eaten — the interesting part came last, or never. This
 * flow inverts it: the taste questions come while the taste is still in your
 * mouth, then the dull facts one screen at a time with chips to tap, then
 * (only then) the account, because by that point there is something worth
 * saving.
 *
 * The photo is the one exception that stays at the very front. It used to sit
 * second from the end, and that put it after all seven taste questions — which
 * only somebody who has eaten the bowl can answer. So the app asked for a
 * picture at the exact moment the bowl was empty. It is still optional; it is
 * simply asked while there is something left to photograph.
 *
 * A brand-new borsch has never been tasted by anyone, so finishing this makes
 * you its Першовар — ×3 XP, same as discovering a virgin pin on the map.
 */

// The values must stay the Ukrainian labels the API layer maps to its enum.
const MEAT_OPTIONS = [
  { value: "Без м'яса", i18n: 'ans.meatNo' },
  { value: 'Курка',     i18n: 'ans.meatChicken' },
  { value: 'Свинина',   i18n: 'ans.meatPork' },
  { value: 'Яловичина', i18n: 'ans.meatBeef' },
  { value: 'Інше',      i18n: 'ans.meatOther' },
];


/**
 * The quest's screens. Pure, so the screens before it (the map pick and the
 * address check) can count them for their step events.
 */
export const buildAddSteps = ({ needsSignIn, priceChips = getPriceChipsForCountry('') }) => [
  // The photo goes first, because by the end there is nothing left to
  // photograph. Every question in ratingSteps() (how much meat, how thick,
  // how salty, what aftertaste) can only be answered by someone who has
  // eaten the bowl, so asking for a picture afterwards asks for it at the
  // one moment it cannot exist. It stays optional and skippable.
  { type: 'photo', key: 'photo', i18n: 'flow.photoTitle', hint: 'r3.photoHint' },
  ...ratingSteps(),
  { type: 'choice', key: 'meatType', i18n: 'flow.qMeatType', options: MEAT_OPTIONS },
  {
    type: 'text',
    key: 'name',
    i18n: 'flow.qName',
    hint: 'flow.qNameHint',
    placeholder: 'flow.qNamePlaceholder',
    chips: ['chip.borsch', 'chip.borschRed', 'chip.borschGreen', 'chip.borschPampushky'],
  },
  { type: 'number', key: 'price', i18n: 'flow.qPrice', hint: 'flow.qPriceHint', unit: priceChips.unit, chips: priceChips.chips, min: 0 },
  { type: 'number', key: 'weight', i18n: 'flow.qWeight', hint: 'flow.qWeightHint', unit: 'flow.unitGram', chips: WEIGHT_CHIPS, min: 0 },
  { type: 'comment', key: 'comment', i18n: 'flow.commentTitle', hint: 'flow.commentHint' },
  ...(needsSignIn
    ? [{ type: 'signin', key: 'signin', i18n: 'flow.signinTitle', hint: 'flow.signinHint' }]
    : []),
  { type: 'done', key: 'done' },
];

/** The map pick and the address check come before the quest (step events). */
export const ADD_PLACE_STEPS = ['place', 'place_confirm'];
export const addFlowTotal = () =>
  ADD_PLACE_STEPS.length + buildAddSteps({ needsSignIn: !tokenStorage.getAccess() }).length;

const XP_MULTIPLIER = 3;
const DRAFT_KEY = ADD_BORSCH_DRAFT_KEY;

export const AddBorschFlow = () => {
  const { state } = useLocation();
  const navigate = useNavigate();
  const t = useT();
  const { completeGoogleSignIn } = useUser();
  // A draft left from another venue must not ride along: its progress can hold
  // that venue's id, and the new borshch would be filed under it.
  const [restoredDraft] = useState(() => {
    const draft = readSessionDraft(DRAFT_KEY);
    if (!draft || !state?.place) return draft;
    const ctx = draft.context || {};
    const sameVenue = ctx.place?.name === state.place.name && (ctx.placeId || null) === (state.placeId || null);
    if (sameVenue) return draft;
    clearSessionDraft(DRAFT_KEY);
    return null;
  });
  const flowContext = state?.place ? state : restoredDraft?.context;
  // Two new borshch ratings a day (11.2026): asked before the flow, which
  // opens with the rating; a borshch new to the map has no id to ask about.
  const dailyLimit = useDailyLimit({ borschId: null, enabled: Boolean(flowContext?.place), where: 'add' });
  const blockForToday = dailyLimit.block;

  // Decide once at mount so the step list stays stable until the successful
  // callback. A real token, not the legacy auth flag, is the contract.
  const [needsSignIn] = useState(() => !tokenStorage.getAccess());

  const [values, setValues] = useState(() => {
    const restored = restoredDraft?.values || {};
    return {
      ...emptyAnswers(),
      meatType: null, name: '', price: '', weight: '', comment: '',
      ...restored,
      // the rating answers are checked one by one (answers.js), the rest is text
      ...restoreAnswers(restored),
      // File objects cannot be serialized by Web Storage; all actual answers do.
      photos: [],
    };
  });
  const [draftStep, setDraftStep] = useState(() => restoredDraft?.step || 0);
  const [status, setStatus] = useState({ saving: false, sent: false, error: '', stage: '' });
  const [xpTotal, setXpTotal] = useState(null);
  // A venue picked from our own catalogue (the bowl's «Інший Борщ») comes
  // with its id, so the place step neither searches nor creates anything.
  const progress = useRef({
    ...emptyProgress(),
    ...(flowContext?.placeId ? { placeId: flowContext.placeId } : {}),
    ...(restoredDraft?.progress || {}),
  });

  // The venue's country (best-effort guess from the Google address, see
  // AddBorsch.jsx) decides which currency's quick-tap values the price
  // question offers — ₴120-300 means nothing next to a Berlin bill in euros.
  const priceChips = getPriceChipsForCountry(flowContext?.country);

  const steps = useMemo(() => buildAddSteps({ needsSignIn, priceChips }), [needsSignIn, priceChips]);

  const onChange = useCallback((key, value) => {
    setValues((prev) => ({
      ...prev,
      [key]: value,
      // «Нема» мʼяса: its taste is not asked, and not kept either
      ...(key === 'meat_amount' && value === 0 ? { meat_taste: null } : {}),
    }));
  }, []);

  useEffect(() => {
    if (status.sent || !flowContext?.place) return;
    const { photos, ...serializableValues } = values;
    writeSessionDraft(DRAFT_KEY, {
      step: draftStep,
      values: serializableValues,
      context: flowContext,
      progress: progress.current,
    });
  }, [draftStep, flowContext, status.sent, values]);

  const onSignIn = useCallback(
    async (credentialResponse) => {
      const data = await googleAuth(credentialResponse.credential);
      completeGoogleSignIn(data);
    },
    [completeGoogleSignIn]
  );

  const runSubmit = useCallback(async () => {
    if (!claimSessionDraftSubmission(DRAFT_KEY)) return;
    setStatus({ saving: true, sent: false, error: '', stage: STAGES.place });
    try {
      await submitAddBorsch({
        place: flowContext.place,
        street: flowContext.street,
        city: flowContext.city,
        country: flowContext.country || '',
        values,
        progress: progress.current,
        apis: { placesAPI, borschAPI, commentsAPI },
        onStage: (stage) => setStatus((s) => ({ ...s, stage })),
        onProgress: (nextProgress) => writeSessionDraft(DRAFT_KEY, { progress: nextProgress }),
      });

      // БорщКоіни and the "already rated" mark, same bookkeeping the rating flow does
      // a second rating of the same borshch updates the first and pays nothing
      const updated = progress.current.reviewUpdated === true;
      const earned = updated ? 0 : coinsEarned(steps, values, XP_PER_STEP) * XP_MULTIPLIER;
      try {
        const total = (Number(localStorage.getItem('nb_xp')) || 0) + earned;
        localStorage.setItem('nb_xp', String(total));
        setXpTotal(total);
        const rated = JSON.parse(localStorage.getItem('ratedBorsch') || '[]');
        if (!rated.includes(progress.current.borschId)) {
          localStorage.setItem('ratedBorsch', JSON.stringify([...rated, progress.current.borschId]));
        }
      } catch (e) { /* private mode — the borsch is saved either way */ }

      window.dispatchEvent(new Event('borschDataUpdated'));
      // came by a link from the app's browser: the funnel's last step (NAV-249)
      trackHandoffSaved(DRAFT_KEY, track, { borsch_id: progress.current.borschId || null, updated });
      clearSessionDraft(DRAFT_KEY);
      setStatus({
        saving: false, sent: true, error: '', stage: '',
        photosFailed: progress.current.photosFailed || 0,
        photosPending: (progress.current.photosPending || []).length,
        photosTotal: (values.photos || []).length,
        updated,
      });
    } catch (err) {
      releaseSessionDraftSubmission(DRAFT_KEY);
      // the third new borshch of the day (raced the check at the start): the
      // draft and what was already created stay, nothing «не вдалося»
      if (isDailyLimitError(err)) {
        setStatus({ saving: false, sent: false, error: '', stage: '' });
        blockForToday(err.data || null);
        return;
      }
      // 401 here means the token expired between signing in and saving; say so
      // instead of showing a bare "failed".
      const unauthorized = /AUTH_REQUIRED|401|credentials|unauthor|temp_user_id|Device ID/i.test(err?.message || '');
      setStatus({
        saving: false,
        sent: false,
        error: unauthorized ? t('flow.signinRequired') : err?.message || t('rate.saveError'),
        stage: '',
      });
    }
  }, [flowContext, values, steps, t, blockForToday]);

  // Only the photos that did not land; the borsch and the rating are already
  // saved, so this must not run the whole submit (and its XP) a second time.
  const retryPhotos = useCallback(async () => {
    if (!progress.current.borschId) return;
    setStatus((s) => ({ ...s, photoRetrying: true }));
    await uploadPendingPhotos({ photos: values.photos || [], progress: progress.current, borschAPI });
    window.dispatchEvent(new Event('borschDataUpdated'));
    setStatus((s) => ({
      ...s,
      photoRetrying: false,
      photosFailed: progress.current.photosFailed || 0,
      photosPending: (progress.current.photosPending || []).length,
    }));
  }, [values.photos]);

  const onExit = useCallback(() => {
    const started = Object.entries(values).some(
      ([k, v]) => v !== null && v !== '' && k !== 'photos'
    );
    if (status.sent || !started || window.confirm(t('flow.quitConfirm'))) {
      navigate(status.sent && progress.current.borschId ? `/borsch/${progress.current.borschId}` : '/');
    }
  }, [values, status.sent, navigate, t]);

  if (dailyLimit.state === 'blocked' && !status.sent) {
    return <DailyLimitStop keeps={restoredDraft ? 'draft' : null} />;
  }
  if (flowContext?.place && dailyLimit.state === 'checking') {
    return (
      <div className={style.fallback}>
        <EmptyState loading title={t('rate.loading')} />
      </div>
    );
  }

  // Deep-linked or reloaded: the picked place lives in router state, so without
  // it there is nothing to attach a borsch to.
  if (!flowContext?.place) {
    return (
      <div className={style.fallback}>
        <EmptyState
          art="find"
          title={t('flow.noPlace')}
          action={{ onClick: () => navigate('/add-borsch'), label: t('flow.pickPlace') }}
        />
      </div>
    );
  }

  return (
    <QuestFlow
      steps={steps}
      values={values}
      onChange={onChange}
      title={flowContext.place.name}
      xp={{ perStep: XP_PER_STEP, multiplier: XP_MULTIPLIER, total: xpTotal }}
      status={status}
      done={{ title: t('flow.addedTitle'), text: t('flow.addedText'), cta: t('flow.toBorsch') }}
      onSubmit={runSubmit}
      onRetry={runSubmit}
      onRetryPhotos={retryPhotos}
      onExit={onExit}
      onSignIn={onSignIn}
      initialStep={draftStep}
      onStepChange={setDraftStep}
      analytics={{
        flow: 'add',
        offset: ADD_PLACE_STEPS.length,
        context: { entry: flowContext.placeId ? 'bowl' : 'map' },
      }}
      carried={restoredDraft?.handoff === true}
    />
  );
};
