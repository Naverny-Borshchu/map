import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { FcGoogle } from "react-icons/fc";
import style from "./GoogleAuth.module.css";
import { useI18n } from "../../i18n";
import { distinctId, onFeatureFlags, track } from "../../analytics";
import { browserExit, detectInAppBrowser } from "../../utils/inAppBrowser";
import { canHandoff, handoffKind, handoffUrl } from "../../services/handoff";
import { withoutHandoff } from "../../utils/handoffParam";
import { inAppMode } from "../../utils/inAppMode";

// After this long without Google's script the person is told why nothing is
// there (blocker, network). The wait itself goes on: a slow script that turns
// up later still gets its button.
const SLOW_MS = 8000;
// How long the in-app panel waits for PostHog flags before logging its mode
const FLAGS_WAIT_MS = 3000;
// After a tap on «Відкрити в Safari»: someone still on this page this long
// after it is shown the copy route. Leaving for Safari takes well under a
// second; the person from Kraków (13.12.2026) took 4 s by copy and paste.
const EXIT_WAIT_MS = 2500;
// A timer this late has been held while the app was in the background:
// another app (Safari) came up in between
const EXIT_LATE_MS = 1500;

const gsi = () => (typeof window !== "undefined" ? window.google?.accounts?.id : undefined);

// one per panel: the click, the arrival and the save of one handover share it
const newHandoffId = () => {
    try {
        const bytes = window.crypto.getRandomValues(new Uint8Array(9));
        return Array.from(bytes, (b) => b.toString(36).padStart(2, "0")).join("").slice(0, 16);
    } catch (e) {
        return `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 10)}`;
    }
};

const copyText = async (text) => {
    try {
        await navigator.clipboard.writeText(text);
        return true;
    } catch (e) {
        // in-app browsers often have no clipboard API: the old way
        try {
            const area = document.createElement("textarea");
            area.value = text;
            area.setAttribute("readonly", "");
            area.style.position = "fixed";
            area.style.opacity = "0";
            document.body.appendChild(area);
            area.select();
            const ok = document.execCommand("copy");
            document.body.removeChild(area);
            return ok;
        } catch (err) {
            return false;
        }
    }
};

/**
 * «Продовжити з Google».
 *
 * This used to be our own button calling google.accounts.id.prompt() — One
 * Tap. Google shows One Tap only when it wants to: not to someone signed out
 * of Google in this browser, not for a while after it was once closed, not in
 * Safari with cross-site cookies blocked, never in an in-app browser — and it
 * says nothing when it declines. In the week of 15–22.11.2026 ten people
 * finished a whole rating and reached this button; two got in, five tapped it
 * again and again (12, 11, 4, 1, 1 times) and left with nothing saved.
 *
 * Now it is Google's own rendered button, which opens the real sign-in window
 * on every tap, whatever One Tap thinks. Where Google will not sign anybody in
 * at all — the browser inside Threads, Instagram, Facebook — the step says so
 * first and opens the page in a real browser, answers included
 * (services/handoff). A sign-in that fails after Google is said out loud
 * instead of leaving a button that seems dead.
 *
 * onSuccess(credentialResponse) may be async; whatever it throws is shown.
 */
export const GoogleAuth = ({ onSuccess, disabled = false }) => {
    const { t, lang } = useI18n();
    const slot = useRef(null);
    const mounted = useRef(true);
    // the latest handler without re-initialising Google on every render
    // (initialize() twice is what the console warned about)
    const onSuccessRef = useRef(onSuccess);
    onSuccessRef.current = onSuccess;
    // Google's button lives in its own frame and cannot be disabled. The cover
    // below stops a tap and `inert` stops Tab, but whatever still gets through
    // (terms not accepted on /login, a claim already in flight) stops here.
    const blockedRef = useRef(disabled);
    blockedRef.current = disabled;

    const inApp = useMemo(() => detectInAppBrowser(), []);
    // A completed add flow or a rating of a borshch on the map (or a bowl of
    // one) travels with the link; everywhere else the panel says to start over.
    const carry = useMemo(() => Boolean(inApp) && canHandoff(), [inApp]);
    // The funnel in PostHog (NAV-249): tap here → arrival in the real browser
    // → the carried rating or borshch saved. The id and the app travel in
    // the link (services/handoff `meta`), so the other browser can say which
    // tap it came from.
    const funnel = useMemo(() => (inApp ? {
        id: newHandoffId(),
        source: (inApp.app || "webview").toLowerCase(),
        kind: handoffKind(),
    } : null), [inApp]);
    const linkFor = useCallback(
        (via) => handoffUrl(undefined, {
            meta: funnel ? { ...funnel, via, ph: distinctId() || undefined, at: Math.round(Date.now() / 1000) } : null,
        }),
        [funnel]
    );
    // Somewhere (an iPad app with a desktop address, say) there is no way to
    // hand the page over by a link: no button that would do nothing.
    // Each app lets a different kind of tap out (utils/inAppBrowser).
    const exitMethod = useMemo(
        () => (inApp ? browserExit(handoffUrl(), inApp)?.method || null : null),
        [inApp]
    );
    const canOpen = Boolean(exitMethod);
    // `open` leads with «Відкрити в Safari», `copy` with «Скопіювати
    // посилання» and the ⋯ menu (utils/inAppMode); flags may load later
    const [mode, setMode] = useState(() => (inApp ? inAppMode() : null));
    // Someone straight from Threads has no flags cached yet: until they
    // arrive (or FLAGS_WAIT_MS pass, PostHog blocked) the mode is a guess,
    // and the panel event would log `open` for a panel that turns to `copy`
    const [flags, setFlags] = useState(null);
    useEffect(() => {
        if (!inApp) return undefined;
        const off = onFeatureFlags(() => {
            setMode(inAppMode());
            setFlags((known) => known || "loaded");
        });
        const timer = setTimeout(() => setFlags((known) => known || "timeout"), FLAGS_WAIT_MS);
        return () => {
            off();
            clearTimeout(timer);
        };
    }, [inApp]);
    // The tap on «Відкрити в Safari» was made and this page is still in front
    // of the person: whatever the app did with it, the copy route is next
    const [openTried, setOpenTried] = useState(false);
    const exitWatch = useRef(null);
    useEffect(() => () => exitWatch.current?.(), []);
    const copyMode = mode === "copy" || openTried;
    const trackClick = (via, extra) => {
        if (!funnel) return;
        track("handoff_click", {
            handoff_id: funnel.id,
            handoff_source: funnel.source,
            handoff_kind: funnel.kind,
            handoff_via: via,
            carried: carry,
            os: inApp?.os,
            mode,
            ...extra,
        });
    };
    // the funnel's step zero: the panel was on screen, in this mode
    const shown = useRef(false);
    useEffect(() => {
        if (!funnel || !flags || shown.current) return;
        shown.current = true;
        track("handoff_panel_shown", {
            handoff_id: funnel.id,
            handoff_source: funnel.source,
            handoff_kind: funnel.kind,
            carried: carry,
            os: inApp?.os,
            mode,
            can_open: canOpen,
            flags,
        });
    }, [funnel, flags, carry, inApp, mode, canOpen]);
    const [ready, setReady] = useState(() => Boolean(gsi()));
    const [slow, setSlow] = useState(false);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState("");
    const [copied, setCopied] = useState(false);
    // the link, shown to select by hand when the clipboard refused it
    const [manualLink, setManualLink] = useState("");

    useEffect(() => {
        mounted.current = true;
        return () => { mounted.current = false; };
    }, []);

    // The app's own ⋯ «Open in browser» opens whatever address the page has.
    // While this panel is up, that address carries the answers too; once it
    // is gone (signed in, another screen) the address is clean again.
    useEffect(() => {
        if (!inApp || !carry) return undefined;
        const put = (href) => {
            try {
                const u = new URL(href);
                window.history.replaceState(window.history.state, "", `${u.pathname}${u.search}${u.hash}`);
            } catch (e) { /* the buttons below still carry them */ }
        };
        put(linkFor("address"));
        return () => {
            const href = window.location.href;
            const clean = withoutHandoff(href);
            if (clean !== href) put(clean);
        };
    }, [inApp, carry, linkFor]);

    // Google's script is loaded `async defer` in index.html: often not there
    // yet when this mounts. Touching `google` directly once threw and blanked
    // the whole auth page, so wait for it.
    useEffect(() => {
        if (ready) return undefined;
        const started = Date.now();
        const timer = setInterval(() => {
            if (gsi()) {
                clearInterval(timer);
                setReady(true);
            } else if (Date.now() - started > SLOW_MS) {
                setSlow((was) => {
                    if (!was) track("auth_google_unavailable", { in_app: Boolean(inApp) });
                    return true;
                });
            }
        }, 200);
        return () => clearInterval(timer);
    }, [ready, inApp]);

    const handleCredential = useCallback(async (response) => {
        if (blockedRef.current) {
            track("auth_google_blocked", { in_app: Boolean(inApp) });
            return;
        }
        setError("");
        setBusy(true);
        try {
            await onSuccessRef.current?.(response);
        } catch (e) {
            console.error("Google sign-in failed:", e);
            track("auth_google_failed", { stage: "app", in_app: Boolean(inApp) });
            if (mounted.current) setError(t("auth.error"));
        } finally {
            if (mounted.current) setBusy(false);
        }
    }, [inApp, t]);

    useEffect(() => {
        const id = gsi();
        if (!ready || !id || !slot.current) return;
        id.initialize({
            client_id: process.env.REACT_APP_API_KEY_AUTH,
            callback: (response) => {
                if (!response?.credential) {
                    track("auth_google_failed", { stage: "google", in_app: Boolean(inApp) });
                    setError(t("auth.error"));
                    return;
                }
                handleCredential(response);
            },
            ux_mode: "popup",
            auto_select: false,
            cancel_on_tap_outside: true,
        });
        slot.current.innerHTML = "";
        // Google takes a width in pixels, 200…400
        const width = Math.round(Math.min(400, Math.max(200, slot.current.offsetWidth || 0)));
        id.renderButton(slot.current, {
            type: "standard",
            theme: "outline",
            size: "large",
            shape: "pill",
            text: "continue_with",
            logo_alignment: "center",
            width,
            locale: lang,
            // clicks inside Google's frame never reach our autocapture
            click_listener: () => track("auth_google_clicked", { in_app: Boolean(inApp) }),
        });
    }, [ready, lang, inApp, t, handleCredential]);

    // Did the tap leave the app? iOS never says (a custom scheme reports
    // nothing back), so: the page hidden, the window blurred by the app
    // switch, or a timer that only ran once the app came back. `signal` says
    // which one was seen first: `blur` alone is the weakest (a tap into
    // Google's frame blurs the window too), so the funnel can leave it out.
    // Either way the panel then leads with copying, because a person
    // looking at it again did not get what they came for.
    // One watch for the first tap: tapping again and again (five times, on
    // 13.12) does not push the copy route further away.
    const watchExit = (method) => {
        if (exitWatch.current) return;
        const started = Date.now();
        let signal = null;
        const saw = (what) => { signal = signal || what; };
        const pagehide = () => saw("pagehide");
        const blur = () => saw("blur");
        const hidden = () => { if (document.visibilityState === "hidden") saw("hidden"); };
        window.addEventListener("pagehide", pagehide);
        window.addEventListener("blur", blur);
        document.addEventListener("visibilitychange", hidden);
        const stop = () => {
            clearTimeout(timer);
            window.removeEventListener("pagehide", pagehide);
            window.removeEventListener("blur", blur);
            document.removeEventListener("visibilitychange", hidden);
            exitWatch.current = null;
        };
        const timer = setTimeout(() => {
            stop();
            const waited = Date.now() - started;
            if (document.visibilityState === "hidden") saw("hidden");
            if (waited > EXIT_WAIT_MS + EXIT_LATE_MS) saw("late");
            if (funnel) {
                track("handoff_open_result", {
                    handoff_id: funnel.id,
                    handoff_source: funnel.source,
                    handoff_kind: funnel.kind,
                    os: inApp?.os,
                    method,
                    result: signal ? "left" : "stayed",
                    signal,
                    waited_ms: waited,
                });
            }
            if (mounted.current) setOpenTried(true);
        }, EXIT_WAIT_MS);
        exitWatch.current = stop;
    };

    // Everything here runs inside the tap: the apps let a scheme out only
    // with the person's gesture behind it
    const openInBrowser = (event) => {
        const href = linkFor("open");
        const exit = browserExit(href, inApp);
        track("auth_open_in_browser", { app: inApp?.app || "webview", os: inApp?.os, scheme: Boolean(exit), method: exit?.method });
        trackClick("open", { scheme: Boolean(exit), method: exit?.method });
        if (!exit) {
            event.preventDefault();
            return;
        }
        if (exit.method === "link") {
            // the link itself is followed after this handler, to the fresh
            // address (the answers and the funnel's time as of this tap)
            event.currentTarget.setAttribute("href", exit.url);
        } else {
            event.preventDefault();
            if (exit.method === "window") window.open(exit.url, "_blank");
            else window.location.href = exit.url;
        }
        watchExit(exit.method);
    };

    const copyLink = async () => {
        const link = linkFor("copy");
        const ok = await copyText(link);
        track("auth_copy_link", { app: inApp?.app || "webview", ok });
        trackClick("copy", { ok, open_tried: openTried });
        if (!mounted.current) return;
        setCopied(ok);
        setManualLink(ok ? "" : link);
    };

    return (
        <div className={style.wrap}>
            {inApp && (
                <div className={style.inApp} role="note">
                    <p className={style.inAppTitle}>
                        {inApp.app ? t("auth.inAppTitle", { app: inApp.app }) : t("auth.inAppTitleGeneric")}
                    </p>
                    <p className={style.inAppText}>{t(carry ? "auth.inAppText" : "auth.inAppTextFresh")}</p>
                    {canOpen && !copyMode && (exitMethod === "link" ? (
                        // Instagram lets its own extbrowser link out only as a
                        // link the person taps, and opens the phone's default
                        // browser with it, so no «Safari» on it
                        <a
                            className={style.openBtn}
                            href={browserExit(handoffUrl(), inApp)?.url}
                            onClick={openInBrowser}
                        >
                            {t("auth.openInBrowser")}
                        </a>
                    ) : (
                        <button type="button" className={style.openBtn} onClick={openInBrowser}>
                            {t(inApp.os === "ios" ? "auth.openInSafari" : "auth.openInBrowser")}
                        </button>
                    ))}
                    {openTried && <p className={style.inAppStep} role="alert">{t("auth.openStuck")}</p>}
                    <button
                        type="button"
                        className={copyMode ? style.openBtn : style.copyBtn}
                        onClick={copyLink}
                    >
                        {copied ? t("auth.linkCopied") : t("auth.copyLink")}
                    </button>
                    {manualLink && (
                        <>
                            <p className={style.inAppText} role="alert">{t("auth.copyFailed")}</p>
                            <input
                                className={style.linkField}
                                type="text"
                                readOnly
                                value={manualLink}
                                aria-label={t("auth.linkLabel")}
                                onFocus={(e) => e.target.select()}
                                onClick={(e) => e.target.select()}
                            />
                        </>
                    )}
                    {copyMode
                        ? <p className={style.inAppStep}>{t("auth.inAppCopyThen")}</p>
                        : <p className={style.inAppManual}>{t(canOpen ? "auth.inAppManual" : "auth.inAppManualOnly")}</p>}
                </div>
            )}

            <div
                className={`${style.buttonBox} ${disabled || busy ? style.isDisabled : ""}`}
                title={disabled ? t("auth.consentHint") : ""}
            >
                {/* Google's button lands here once its script is in */}
                <div
                    ref={slot}
                    className={style.slot}
                    hidden={!ready}
                    inert={disabled || busy}
                    data-testid="google-button-slot"
                />
                {!ready && (
                    <button type="button" className={style.googleBtn} disabled aria-busy={!slow}>
                        <FcGoogle size={24} className={style.googleIcon} />
                        <span className={style.googleLabel}>{t("auth.google")}</span>
                    </button>
                )}
                {/* Google's frame cannot be disabled; a cover over it can */}
                {(disabled || busy) && <div className={style.blocker} aria-hidden="true" />}
            </div>

            {busy && <p className={style.status} role="status">{t("auth.signingIn")}</p>}
            {!ready && slow && <p className={style.error} role="alert">{t("auth.googleUnavailable")}</p>}
            {error && <p className={style.error} role="alert">{error}</p>}
        </div>
    );
};
