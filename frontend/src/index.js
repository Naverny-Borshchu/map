import React from 'react';
import ReactDOM from 'react-dom/client';
import App from './App';
import { GoogleOAuthProvider } from '@react-oauth/google';
import { applyVariant } from './variant';
import { applyTimeTheme } from './theme';
import { getLanguage } from './i18n';
import { initAnalytics, linkHandoffVisitor, track } from './analytics';
import { applyHandoff, handoffAge, HANDOFF_FRESH_S } from './services/handoff';
import { borschAPI } from './api';
import './index.scss';

initAnalytics();
applyVariant();
applyTimeTheme();
document.documentElement.setAttribute('lang', getLanguage());

// The app used HashRouter, so every link shared before the move to
// BrowserRouter looks like https://…/#/borsch/<id>. Rewrite those to a real
// path before React Router reads the location, so old links keep resolving.
if (window.location.hash.startsWith('#/')) {
  const target = window.location.hash.slice(1);
  window.history.replaceState(null, '', target + window.location.search);
}

// A rating carried over from the browser inside Threads/Instagram, which
// cannot sign in with Google (services/handoff): its answers go back into
// this tab before any page reads its draft. A carried bowl takes the names of
// its venue and borshch from the map, not from the link.
const handoff = applyHandoff({ lookupBorsch: (id) => borschAPI.getById(id) });
if (handoff) {
  const { meta, ...restored } = handoff;
  track('auth_handoff_restored', restored);
  // The middle step of the funnel (NAV-249): the person really got here
  // from the app's browser. A fresh link also joins the two browsers into
  // one person in PostHog, so the funnel does not break between them; an
  // old one (copied from the address and passed on) is only counted.
  if (meta) {
    const age = handoffAge(meta);
    const fresh = age !== null && age >= -300 && age <= HANDOFF_FRESH_S;
    const linked = fresh && meta.ph ? linkHandoffVisitor(meta.ph) : false;
    track('handoff_arrived', {
      handoff_id: meta.id,
      handoff_source: meta.source,
      handoff_kind: meta.kind,
      handoff_via: meta.via,
      restored: restored.drafts > 0,
      age_s: age,
      linked,
    });
  }
}

const root = ReactDOM.createRoot(document.getElementById('root'));
root.render(
  <React.StrictMode>
    <GoogleOAuthProvider clientId={process.env.REACT_APP_API_KEY_AUTH}>
      <App />
    </GoogleOAuthProvider>    
  </React.StrictMode>
);



