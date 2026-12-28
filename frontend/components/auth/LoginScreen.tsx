"use client";

import {
  AlertTriangle,
  CheckCircle2,
  LoaderCircle,
  Mail,
} from "lucide-react";
import { FormEvent, useEffect, useRef, useState } from "react";

import { EmailCodeLoginForm } from "@/components/auth/EmailCodeLoginForm";
import { PasskeyLoginButton } from "@/components/auth/PasskeyLoginButton";
import { GmailConnectNotice } from "@/components/auth/GmailConnectNotice";
import { GmailAppPasswordGuide } from "@/components/auth/GmailAppPasswordGuide";
import { GmailImapConnectForm } from "@/components/auth/GmailImapConnectForm";
import { gmailImapFailureText, gmailImapText } from "@/lib/i18n/gmailImapConnect";
import { IcloudConnectForm } from "@/components/auth/IcloudConnectForm";
import { AolConnectForm } from "@/components/auth/AolConnectForm";
import { aolFailureText, aolText } from "@/lib/i18n/aolConnect";
import { YahooConnectForm } from "@/components/auth/YahooConnectForm";
import { LanguageStrip } from "@/components/UserSettingsPanel";
import { ACCOUNT_VS_MAILBOX } from "@/lib/accountVsMailbox";
import { authReturnUrl } from "@/lib/adminCanonical";
import type { AuthOAuthProvider, YahooAuthIntent } from "@/hooks/useAppAuth";
import { useLanguage } from "@/lib/i18n/LanguageProvider";
import { rememberLoginLanguage } from "@/lib/i18n/languages";
import { loginText, loginTextReplace } from "@/lib/i18n/loginMessages";
import {
  accountExistsFromResolveNext,
  comingSoonProviderLabel,
  gateNextAfterResolve,
  isComingSoonGate,
  oauthFromResolveNext,
  type AuthGateNext,
} from "@/lib/loginGate";
import { consumeVerifyLinkError } from "@/lib/donextoVerifyLink";
import { emailCodeText, offersEmailCode } from "@/lib/emailCodeLogin";
import { verifyLinkErrorText } from "@/lib/i18n/messages";
import {
  isBrowserNetworkError,
  postPublicHms,
} from "@/lib/publicHms";
import {
  icloudErrorCode,
  icloudErrorMessage,
  icloudFailureText,
  icloudText,
} from "@/lib/i18n/icloudConnect";
import {
  gmailSetupText,
  mailboxNoticeText,
  missingGoogleEnvNames,
  noticeErrorCode,
  noticeErrorMessage,
  yahooFailureText,
} from "@/lib/i18n/mailboxNotices";
import {
  isValidSignupEmail,
  resolveMailboxProviderFromEmail,
  suggestKnownMailbox,
} from "@/lib/mailboxSignup";

import { InstallLoginLink } from "@/components/pwa/InstallLoginLink";
import "./login-screen.css";

export type GateThemeId =
  | "midnight"
  | "aurora"
  | "accessible"
  | "graphite";

const TERMS_URL = "https://www.donexto.com/terminos.html";
const PRIVACY_URL = "https://www.donexto.com/privacidad.html";

type LoginScreenProps = {
  theme: GateThemeId;
  setTheme: (theme: GateThemeId) => void;
  onSignIn: (email: string, password: string) => Promise<void>;
  onSignUp: (
    email: string,
    password: string,
    fullName: string,
  ) => Promise<unknown>;
  onSignInWithGoogle: (email?: string) => Promise<void>;
  onSignInWithYahoo: (
    intent?: YahooAuthIntent,
    email?: string,
  ) => Promise<void>;
  onSignInWithMicrosoft: (
    intent?: YahooAuthIntent,
    email?: string,
  ) => Promise<void>;
  onSignInWithProvider: (
    provider: AuthOAuthProvider,
    email?: string,
  ) => Promise<void>;
  onResendSignupEmail?: (email: string) => Promise<void>;
  onMagicLink: (email: string) => Promise<void>;
  onResetPassword: (email: string) => Promise<void>;
  onIcloudSession?: (accessToken: string, refreshToken: string) => Promise<void>;
  onYahooSession?: (accessToken: string, refreshToken: string) => Promise<void>;
};

type GateStep = "email" | "confirm" | "waitlist" | "icloud" | "aol" | "yahoo" | "gmail" | "code";

type ResolvePayload = {
  next?: string;
  provider?: string;
  message?: string;
  suggested_email?: string | null;
  /** Cuenta existente con buzón conectado: puede entrar con código por correo. */
  email_code_available?: boolean;
  detail?: { message?: string } | string;
};

/**
 * Acceso Donexto: un correo (el buzón) y un Continuar.
 * Outlook, Gmail, Yahoo e iCloud se leen en solo lectura.
 * Gmail avisa que Google no verificó la app. Yahoo e iCloud usan contraseña de app.
 */
export function LoginScreen({
  onSignInWithGoogle,
  onSignInWithYahoo,
  onSignInWithMicrosoft,
  onSignInWithProvider,
  onIcloudSession,
  onYahooSession,
}: LoginScreenProps) {
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [oauthBusy, setOauthBusy] = useState<AuthOAuthProvider | null>(null);
  const [step, setStep] = useState<GateStep>("email");
  // Gmail: contraseña de aplicación primero; OAuth solo si el usuario lo elige.
  const [gmailUseOauth, setGmailUseOauth] = useState(false);
  if (step !== "gmail" && gmailUseOauth) {
    setGmailUseOauth(false);
  }
  const [suggestedEmail, setSuggestedEmail] = useState<string | null>(null);
  const [waitlistProvider, setWaitlistProvider] = useState("Gmail");
  const [waitlistKind, setWaitlistKind] = useState<"coming_soon" | "company">(
    "coming_soon",
  );
  const emailRef = useRef<HTMLInputElement>(null);
  const { language, languageLocked } = useLanguage();
  const L = (key: Parameters<typeof loginText>[1]) => loginText(language, key);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const flag = params.get("donexto");
    if (!flag) {
      return;
    }
    // Los fallos de Google los muestra OAuthReturnNotice con texto traducido.
    if (flag === "oauth_error" && params.get("provider") === "google") {
      return;
    }
    const hinted = (params.get("email") || "").trim().toLowerCase();
    const reason = params.get("reason");
    const url = new URL(window.location.href);
    url.searchParams.delete("donexto");
    url.searchParams.delete("reason");
    url.searchParams.delete("email");
    const cleaned = `${url.pathname}${url.search}${url.hash}`;
    window.history.replaceState({}, "", cleaned || "/");
    const frame = window.requestAnimationFrame(() => {
      if (flag === "microsoft_error" || flag === "oauth_error") {
        setError(reason || loginText(language, "microsoftOpenFailed"));
      }
      if (flag === "signup" && isValidSignupEmail(hinted)) {
        setEmail(hinted);
        setStep("confirm");
      }
    });
    return () => window.cancelAnimationFrame(frame);
  }, [language]);

  useEffect(() => {
    let frame = 0;
    try {
      const verifyCode = consumeVerifyLinkError(sessionStorage);
      if (verifyCode) {
        const text = verifyLinkErrorText(language, verifyCode);
        frame = window.requestAnimationFrame(() => {
          setError(text);
        });
      }
    } catch {
      // sessionStorage puede fallar en modo restringido
    }
    return () => {
      if (frame) window.cancelAnimationFrame(frame);
    };
  }, [language]);

  useEffect(() => {
    const desktop = window.matchMedia("(min-width: 1024px)").matches;
    if (desktop) {
      document.querySelector<HTMLElement>(".dx-login__panel")?.scrollTo(0, 0);
      return;
    }
    if (step === "email") {
      return;
    }
    document.getElementById("dx-login-title")?.scrollIntoView({
      block: "nearest",
      behavior: "smooth",
    });
  }, [step]);

  useEffect(() => {
    const viewport = window.visualViewport;
    if (!viewport) {
      return;
    }
    const syncKeyboardGap = () => {
      const covered = Math.max(
        0,
        window.innerHeight - viewport.height - viewport.offsetTop,
      );
      document.documentElement.style.setProperty(
        "--dx-keyboard-gap",
        `${covered}px`,
      );
    };
    syncKeyboardGap();
    viewport.addEventListener("resize", syncKeyboardGap);
    viewport.addEventListener("scroll", syncKeyboardGap);
    return () => {
      viewport.removeEventListener("resize", syncKeyboardGap);
      viewport.removeEventListener("scroll", syncKeyboardGap);
      document.documentElement.style.removeProperty("--dx-keyboard-gap");
    };
  }, []);

  function friendlyError(requestError: unknown, fallback: string): string {
    if (isBrowserNetworkError(requestError)) {
      return L("networkFailed");
    }
    return requestError instanceof Error ? requestError.message : fallback;
  }

  function resetAlerts() {
    setError(null);
    setMessage(null);
    setSuggestedEmail(null);
  }

  function focusEmail() {
    window.requestAnimationFrame(() => {
      emailRef.current?.focus();
      emailRef.current?.select();
    });
  }

  function showStayOnEmail(text: string, asError: boolean) {
    setStep("email");
    setBusy(false);
    setOauthBusy(null);
    if (asError) {
      setMessage(null);
      setError(text);
    } else {
      setError(null);
      setMessage(text);
    }
    focusEmail();
  }

  function openWaitlist(kind: "coming_soon" | "company", providerLabel: string) {
    setWaitlistKind(kind);
    setWaitlistProvider(providerLabel);
    setBusy(false);
    setOauthBusy(null);
    setError(null);
    setMessage(null);
    setStep("waitlist");
  }

  function handleComingSoonGate(gate: AuthGateNext, payload: ResolvePayload) {
    if (gate === "unsupported_imap_domain" || gate === "waitlist") {
      openWaitlist("company", "Microsoft 365");
      return true;
    }
    if (isComingSoonGate(gate) || gate === "icloud_unavailable") {
      openWaitlist(
        "coming_soon",
        comingSoonProviderLabel(payload.next, payload.provider),
      );
      return true;
    }
    return false;
  }

  function blockUnknownMailbox(address: string): boolean {
    if (resolveMailboxProviderFromEmail(address) !== "other") {
      return false;
    }
    const suggested = suggestKnownMailbox(address);
    if (!suggested) {
      return false;
    }
    setSuggestedEmail(suggested);
    setStep("email");
    setError(
      `${L("wantedToSay")} ${suggested}? ${ACCOUNT_VS_MAILBOX.domainFixFallback}`,
    );
    setMessage(null);
    focusEmail();
    return true;
  }

  async function startOAuth(
    provider: AuthOAuthProvider,
    address: string,
    yahooIntent: YahooAuthIntent = "login",
  ) {
    if (provider === "apple") {
      setStep("icloud");
      setBusy(false);
      setOauthBusy(null);
      return;
    }
    // Persist the language on this screen before leaving for Microsoft/Yahoo.
    // The verify email after the redirect must use this, not account metadata.
    // /admin is locked to Spanish and must not overwrite the home preference.
    if (!languageLocked) {
      rememberLoginLanguage(language);
    }
    resetAlerts();
    setBusy(true);
    setOauthBusy(provider);
    try {
      if (provider === "google") {
        await onSignInWithGoogle(address);
      } else if (provider === "yahoo") {
        await onSignInWithYahoo(yahooIntent, address);
      } else if (provider === "azure") {
        await onSignInWithMicrosoft(yahooIntent, address);
      } else {
        await onSignInWithProvider(provider, address);
      }
    } catch (requestError) {
      const fallback =
        provider === "azure"
          ? L("microsoftOpenFailed")
          : provider === "yahoo"
            ? L("yahooOpenFailed")
            : L("googleOpenFailed");
      setError(friendlyError(requestError, fallback));
      setBusy(false);
      setOauthBusy(null);
    }
  }

  function stopWithDomain(payload: ResolvePayload, asError: boolean) {
    const text =
      payload.message
      || (asError
        ? ACCOUNT_VS_MAILBOX.domainFixFallback
        : ACCOUNT_VS_MAILBOX.domainPendingFallback);
    setSuggestedEmail(payload.suggested_email || null);
    showStayOnEmail(text, asError);
  }

  async function continueWithProvider(
    address: string,
    yahooIntent: YahooAuthIntent,
  ) {
    const provider = resolveMailboxProviderFromEmail(address);
    if (provider === "hotmail") {
      await startOAuth("azure", address, yahooIntent);
      return;
    }
    if (provider === "gmail") {
      setStep("gmail");
      setBusy(false);
      setOauthBusy(null);
      return;
    }
    if (provider === "yahoo") {
      setStep("yahoo");
      setBusy(false);
      setOauthBusy(null);
      return;
    }
    if (provider === "apple") {
      setStep("icloud");
      setBusy(false);
      setOauthBusy(null);
      return;
    }
    if (provider === "aol") {
      setStep("aol");
      setBusy(false);
      setOauthBusy(null);
      return;
    }
    openWaitlist("company", "Microsoft 365");
  }

  async function resolvePayload(address: string): Promise<ResolvePayload> {
    const resolved = await postPublicHms("/auth/login/resolve", {
      email: address,
    });
    const payload = (resolved.payload || {}) as ResolvePayload;
    if (!resolved.ok) {
      const detail = payload.detail;
      throw new Error(
        typeof detail === "string"
          ? detail
          : detail?.message || L("reviewFailed"),
      );
    }
    return payload;
  }

  async function resolveAndContinue(address: string) {
    setBusy(true);
    resetAlerts();
    try {
      const payload = await resolvePayload(address);
      if (offersEmailCode(payload)) {
        // Cuenta ya confirmada y con buzón conectado: entrar con código por
        // correo es el único camino. No se ofrece volver a conectar el buzón:
        // la cuenta ya tiene un buzón activo (si perdiera la autorización, el
        // aviso «Vuelve a conectar» aparece dentro de la app).
        setBusy(false);
        setOauthBusy(null);
        setError(null);
        setMessage(null);
        setStep("code");
        return;
      }
      await routeResolved(address, payload);
    } catch (requestError) {
      setError(friendlyError(requestError, L("continueFailed")));
      setBusy(false);
      setOauthBusy(null);
      setStep("email");
    }
  }

  async function routeResolved(address: string, payload: ResolvePayload) {
    const exists = accountExistsFromResolveNext(payload.next);
    const gate = gateNextAfterResolve(
      exists ? "login" : "signup",
      exists,
      payload.next,
      payload.provider,
    );
    if (gate === "aol_connect" || gate === "icloud_connect" || gate === "yahoo_connect" || gate === "gmail_notice") {
      setStep(
        gate === "aol_connect"
          ? "aol"
          : gate === "icloud_connect" ? "icloud" : gate === "yahoo_connect" ? "yahoo" : "gmail",
      );
      setBusy(false);
      setOauthBusy(null);
      setError(null);
      setMessage(null);
      return;
    }
    if (handleComingSoonGate(gate, payload)) {
      return;
    }
    if (gate === "fix_domain") {
      stopWithDomain(payload, true);
      return;
    }
    if (gate === "confirm_first_time") {
      setBusy(false);
      setOauthBusy(null);
      setError(null);
      setMessage(null);
      setStep("confirm");
      return;
    }
    const oauth = oauthFromResolveNext(payload.next);
    if (oauth) {
      await startOAuth(oauth, address, "login");
      return;
    }
    showStayOnEmail(L("noActiveService"), true);
  }

  async function continueWithEmail(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) {
      return;
    }
    const clean = email.trim().toLowerCase();
    if (!isValidSignupEmail(clean)) {
      setError(L("invalidEmail"));
      focusEmail();
      return;
    }
    if (email !== clean) {
      setEmail(clean);
    }
    if (blockUnknownMailbox(clean)) {
      return;
    }
    await resolveAndContinue(clean);
  }

  async function confirmFirstTime() {
    if (busy) {
      return;
    }
    const clean = email.trim().toLowerCase();
    if (!isValidSignupEmail(clean)) {
      setError(L("invalidEmail"));
      setStep("email");
      focusEmail();
      return;
    }
    if (blockUnknownMailbox(clean)) {
      return;
    }
    setBusy(true);
    resetAlerts();
    try {
      const payload = await resolvePayload(clean);
      const exists = accountExistsFromResolveNext(payload.next);
      const gate = gateNextAfterResolve(
        "signup",
        exists,
        payload.next,
        payload.provider,
      );
      if (gate === "aol_connect" || gate === "icloud_connect" || gate === "yahoo_connect" || gate === "gmail_notice") {
        setStep(
          gate === "aol_connect"
            ? "aol"
            : gate === "icloud_connect" ? "icloud" : gate === "yahoo_connect" ? "yahoo" : "gmail",
        );
        setBusy(false);
        setOauthBusy(null);
        setError(null);
        setMessage(null);
        return;
      }
      if (handleComingSoonGate(gate, payload)) {
        return;
      }
      if (gate === "fix_domain") {
        stopWithDomain(payload, true);
        return;
      }
      if (exists) {
        setStep("email");
        await resolveAndContinue(clean);
        return;
      }
      await continueWithProvider(clean, "signup");
    } catch (requestError) {
      setError(friendlyError(requestError, L("confirmFailed")));
      setBusy(false);
      setOauthBusy(null);
    }
  }

  async function submitIcloud(address: string, appPassword: string) {
    setBusy(true);
    resetAlerts();
    try {
      const resolved = await postPublicHms("/auth/icloud/connect", {
        email: address,
        app_password: appPassword,
      });
      const payload = resolved.payload as {
        access_token?: string;
        refresh_token?: string;
        detail?: { message?: string; code?: string };
      };
      if (!resolved.ok) {
        const code = icloudErrorCode(resolved.payload);
        const fallback = icloudErrorMessage(resolved.payload) || L("appleOpenFailed");
        const message = icloudFailureText(language, code, fallback);
        setError(message);
        setBusy(false);
        throw new Error(message);
      }
      const access = payload.access_token || "";
      const refresh = payload.refresh_token || "";
      if (!access || !refresh || !onIcloudSession) {
        const message = L("appleOpenFailed");
        setError(message);
        setBusy(false);
        throw new Error(message);
      }
      await onIcloudSession(access, refresh);
    } catch (requestError) {
      setError(friendlyError(requestError, L("networkFailed")));
      setBusy(false);
      throw requestError instanceof Error
        ? requestError
        : new Error(L("networkFailed"));
    }
  }

  async function submitGmailImap(address: string, appPassword: string) {
    setBusy(true);
    resetAlerts();
    const resolved = await postPublicHms("/auth/gmail-imap/connect", {
      email: address,
      app_password: appPassword,
    }).catch(() => null);
    if (!resolved) {
      const message = L("networkFailed");
      setError(message);
      setBusy(false);
      throw new Error(message);
    }
    const payload = resolved.payload as { access_token?: string; refresh_token?: string };
    if (!resolved.ok) {
      const message = gmailImapFailureText(language, icloudErrorCode(resolved.payload));
      setError(message);
      setBusy(false);
      throw new Error(message);
    }
    const access = payload.access_token || "";
    const refresh = payload.refresh_token || "";
    if (!access || !refresh || !onIcloudSession) {
      const message = gmailImapText(language, "imap_failed");
      setError(message);
      setBusy(false);
      throw new Error(message);
    }
    try {
      await onIcloudSession(access, refresh);
    } catch (requestError) {
      setError(friendlyError(requestError, L("networkFailed")));
      setBusy(false);
      throw requestError instanceof Error ? requestError : new Error(L("networkFailed"));
    }
  }

  async function submitAol(address: string, appPassword: string) {
    setBusy(true);
    resetAlerts();
    try {
      const resolved = await postPublicHms("/auth/aol/connect", {
        email: address,
        app_password: appPassword,
      });
      const payload = resolved.payload as {
        access_token?: string;
        refresh_token?: string;
        detail?: { message?: string; code?: string };
      };
      if (!resolved.ok) {
        const code = icloudErrorCode(resolved.payload);
        const fallback = icloudErrorMessage(resolved.payload) || aolText(language, "imap_failed");
        const message = aolFailureText(language, code, fallback);
        setError(message);
        setBusy(false);
        throw new Error(message);
      }
      const access = payload.access_token || "";
      const refresh = payload.refresh_token || "";
      if (!access || !refresh || !onIcloudSession) {
        const message = aolText(language, "imap_failed");
        setError(message);
        setBusy(false);
        throw new Error(message);
      }
      await onIcloudSession(access, refresh);
    } catch (requestError) {
      setError(friendlyError(requestError, L("networkFailed")));
      setBusy(false);
      throw requestError instanceof Error
        ? requestError
        : new Error(L("networkFailed"));
    }
  }

  async function submitYahoo(address: string, appPassword: string) {
    setBusy(true);
    resetAlerts();
    try {
      const resolved = await postPublicHms("/auth/yahoo/imap/connect", {
        email: address,
        app_password: appPassword,
      });
      const payload = resolved.payload as {
        access_token?: string;
        refresh_token?: string;
      };
      if (!resolved.ok) {
        const code = noticeErrorCode(resolved.payload);
        const fallback = noticeErrorMessage(resolved.payload) || L("yahooOpenFailed");
        const message = yahooFailureText(language, code, fallback);
        setError(message);
        setBusy(false);
        throw new Error(message);
      }
      const access = payload.access_token || "";
      const refresh = payload.refresh_token || "";
      if (!access || !refresh || !onYahooSession) {
        const message = L("yahooOpenFailed");
        setError(message);
        setBusy(false);
        throw new Error(message);
      }
      await onYahooSession(access, refresh);
    } catch (requestError) {
      setError(friendlyError(requestError, L("networkFailed")));
      setBusy(false);
      throw requestError instanceof Error
        ? requestError
        : new Error(L("networkFailed"));
    }
  }

  async function submitGmail() {
    setBusy(true);
    resetAlerts();
    try {
      const ready = await postPublicHms("/auth/google/ready", {});
      const readyPayload = ready.payload as { configured?: boolean; missing_variables?: string[] };
      const configured = ready.ok && readyPayload.configured === true;
      if (!configured) {
        const message = gmailSetupText(
          language,
          missingGoogleEnvNames(ready.payload),
        );
        setError(message);
        setBusy(false);
        throw new Error(message);
      }
      const started = await postPublicHms("/auth/google/login", {
        login_hint: email.trim().toLowerCase(),
        // Keep /admin: on www.donexto.com the bare origin is the marketing landing.
        return_to: authReturnUrl(window.location),
      });
      const payload = started.payload as {
        authorization_url?: string;
      };
      if (!started.ok || !payload.authorization_url) {
        const message = gmailSetupText(
          language,
          missingGoogleEnvNames(started.payload),
        );
        setError(noticeErrorMessage(started.payload) || message);
        setBusy(false);
        throw new Error(message);
      }
      window.location.assign(payload.authorization_url);
    } catch (requestError) {
      setError(friendlyError(requestError, L("googleOpenFailed")));
      setBusy(false);
    }
  }

  async function joinWaitlist() {
    if (busy) {
      return;
    }
    const clean = email.trim().toLowerCase();
    const provider = resolveMailboxProviderFromEmail(clean);
    setBusy(true);
    resetAlerts();
    try {
      const resolved = await postPublicHms("/auth/login/waitlist", {
        email: clean,
        provider: waitlistKind === "company" ? "other" : provider,
      });
      const payload = (resolved.payload || {}) as { message?: string };
      setBusy(false);
      setStep("email");
      setMessage(payload.message || L("waitlistThanks"));
      focusEmail();
    } catch (requestError) {
      setError(friendlyError(requestError, L("continueFailed")));
      setBusy(false);
    }
  }

  function goChangeEmail() {
    resetAlerts();
    setStep("email");
    setError(L("changeEmailExplain"));
    focusEmail();
  }

  function goLater() {
    resetAlerts();
    setStep("email");
    focusEmail();
  }

  const confirming = step === "confirm";
  const waiting = step === "waitlist";
  const connectingIcloud = step === "icloud";
  const connectingAol = step === "aol";
  const connectingYahoo = step === "yahoo";
  const connectingGmail = step === "gmail";
  const showGmailImap = connectingGmail && !gmailUseOauth;
  const enteringWithCode = step === "code";
  const connectingMailbox =
    connectingIcloud || connectingAol || connectingYahoo || connectingGmail || enteringWithCode;
  const displayEmail = email.trim().toLowerCase();
  const waitlistBody =
    waitlistKind === "company"
      ? L("companyImapWaitlist")
      : loginTextReplace(language, "waitlistBody", {
          provider: waitlistProvider,
        });

  return (
    <main
      className={
        confirming || waiting
          ? "dx-login dx-login--confirm"
          : showGmailImap
            ? "dx-login dx-login--gmail-guide"
            : "dx-login"
      }
    >
      {showGmailImap ? null : (
        <aside className="dx-login__hero dx-login__hero--studio" aria-label="Donexto">
          <div className="dx-login__hero-media" aria-hidden="true">
            <picture>
              <source
                type="image/webp"
                srcSet="/brand/donexto-login-hero-studio-1280.webp 1280w, /brand/donexto-login-hero-studio-1920.webp 1920w, /brand/donexto-login-hero-studio-2560.webp 2560w"
                sizes="(min-width: 1264px) 672px, (min-width: 900px) 54vw, (min-width: 600px) 540px, 100vw"
              />
              <img
                src="/brand/donexto-login-hero-studio.jpg"
                srcSet="/brand/donexto-login-hero-studio-1280.jpg 1280w, /brand/donexto-login-hero-studio.jpg 1920w, /brand/donexto-login-hero-studio-2560.jpg 2560w"
                sizes="(min-width: 1264px) 672px, (min-width: 900px) 54vw, (min-width: 600px) 540px, 100vw"
                width={2560}
                height={1428}
                alt=""
                decoding="async"
                fetchPriority="high"
              />
            </picture>
          </div>
          <div className="dx-login__hero-inner">
            <h1 className="dx-login__sr">Donexto</h1>
            <p className="dx-login__hero-headline">{L("heroHeadline")}</p>
            <p className="dx-login__hero-subline">{L("heroSubline")}</p>
          </div>
        </aside>
      )}

      <section className="dx-login__panel">
        <div className="dx-login__card" aria-labelledby="dx-login-title">
          <div className="dx-login__topbar">
            <span className="dx-login__brand">Donexto<span aria-hidden="true">.</span></span>
            <LanguageStrip compact className="dx-login__language" />
          </div>

          <header className="dx-login__heading">
            <h2 id="dx-login-title" className="dx-login__title">
              {enteringWithCode
                ? emailCodeText(language, "title")
                : connectingIcloud
                ? icloudText(language, "title")
                : connectingAol
                ? aolText(language, "title")
                : connectingYahoo
                  ? mailboxNoticeText(language, "yahooTitle")
                  : showGmailImap
                    ? gmailImapText(language, "title")
                  : connectingGmail
                    ? mailboxNoticeText(language, "gmailTitle")
                : waiting
                  ? L("waitlistTitle")
                  : confirming
                    ? L("confirmTitle")
                    : L("title")}
            </h2>
            {showGmailImap || enteringWithCode ? null : connectingIcloud || connectingAol || connectingYahoo || connectingGmail ? (
              <p className="dx-login__slogan">
                {connectingIcloud
                  ? icloudText(language, "intro")
                  : connectingAol
                  ? aolText(language, "intro")
                  : connectingYahoo
                    ? mailboxNoticeText(language, "yahooIntro")
                    : mailboxNoticeText(language, "gmailIntro")}
              </p>
            ) : waiting ? (
              <p className="dx-login__slogan">{waitlistBody}</p>
            ) : confirming ? (
              <p className="dx-login__slogan">{L("confirmHelper")}</p>
            ) : (
              <>
                <p className="dx-login__slogan">{L("body")}</p>
                <p className="dx-login__note">{L("noPasswordNote")}</p>
              </>
            )}
          </header>

          {error && !connectingMailbox ? (
            <div className="dx-login__alert is-error" role="alert">
              <AlertTriangle size={18} />
              <span>{error}</span>
            </div>
          ) : null}
          {suggestedEmail ? (
            <button
              type="button"
              className="dx-login__secondary"
              disabled={busy}
              onClick={() => {
                setEmail(suggestedEmail);
                setStep("email");
                resetAlerts();
                focusEmail();
              }}
            >
              {L("useSuggested")}: {suggestedEmail}
            </button>
          ) : null}
          {message ? (
            <div className="dx-login__alert is-ok" role="status">
              <CheckCircle2 size={18} />
              <span>{message}</span>
            </div>
          ) : null}

          {enteringWithCode ? (
            <EmailCodeLoginForm
              email={displayEmail}
              onSession={async (access, refresh) => {
                const adopt = onYahooSession || onIcloudSession;
                if (!adopt) {
                  throw new Error(L("continueFailed"));
                }
                await adopt(access, refresh);
              }}
              onChangeEmail={() => {
                goChangeEmail();
              }}
            />
          ) : null}

          {connectingIcloud ? (
            <IcloudConnectForm
              email={email}
              emailLocked
              busy={busy}
              error={error}
              variant="login"
              onSubmit={submitIcloud}
              onBack={() => {
                setStep("email");
                resetAlerts();
                focusEmail();
              }}
            />
          ) : null}

          {connectingAol ? (
            <AolConnectForm
              email={email}
              emailLocked
              busy={busy}
              error={error}
              variant="login"
              onSubmit={submitAol}
              onBack={() => {
                setStep("email");
                resetAlerts();
                focusEmail();
              }}
            />
          ) : null}

          {connectingYahoo ? (
            <YahooConnectForm
              email={email}
              emailLocked
              busy={busy}
              error={error}
              variant="login"
              onSubmit={submitYahoo}
              onBack={() => {
                setStep("email");
                resetAlerts();
                focusEmail();
              }}
            />
          ) : null}

          {showGmailImap ? (
            <GmailImapConnectForm
              email={email.trim().toLowerCase()}
              emailLocked
              busy={busy}
              error={error}
              variant="login"
              onSubmit={submitGmailImap}
              onUseOauth={() => {
                resetAlerts();
                setGmailUseOauth(true);
              }}
              onBack={() => {
                setStep("email");
                resetAlerts();
                focusEmail();
              }}
            />
          ) : null}

          {connectingGmail && !showGmailImap ? (
            <GmailConnectNotice
              email={email.trim().toLowerCase()}
              busy={busy}
              error={error}
              variant="login"
              onContinue={submitGmail}
              onBack={() => {
                setGmailUseOauth(false);
                resetAlerts();
              }}
            />
          ) : null}

          {step === "email" ? (
            // Huella o cara (passkey): solo si el navegador lo soporta y
            // LOGIN_PASSKEY_ENABLED está encendido. El correo sigue debajo.
            <PasskeyLoginButton
              onSession={async (access, refresh) => {
                const adopt = onYahooSession || onIcloudSession;
                if (!adopt) {
                  throw new Error(L("continueFailed"));
                }
                await adopt(access, refresh);
              }}
            />
          ) : null}

          {connectingMailbox ? null : (
          <form
            className="dx-login__form"
            onSubmit={(event) => {
              event.preventDefault();
              if (waiting) {
                void joinWaitlist();
                return;
              }
              if (confirming) {
                void confirmFirstTime();
                return;
              }
              void continueWithEmail(event);
            }}
            noValidate
          >
            {confirming || waiting ? (
              <p className="dx-login__confirm-email">{displayEmail}</p>
            ) : (
              <label className="dx-login__field">
                <span>{L("emailLabel")}</span>
                <div className="dx-login__control">
                  <Mail size={18} aria-hidden />
                  <input
                    ref={emailRef}
                    type="email"
                    name="email"
                    value={email}
                    inputMode="email"
                    autoComplete="email"
                    autoCapitalize="none"
                    autoCorrect="off"
                    spellCheck={false}
                    placeholder={L("emailPlaceholder")}
                    disabled={busy}
                    onChange={(event) => setEmail(event.target.value)}
                  />
                </div>
              </label>
            )}

            {waiting ? (
              <div className="dx-login__actions">
                <button type="submit" className="dx-login__submit" disabled={busy}>
                  {busy ? (
                    <>
                      <LoaderCircle className="dx-login__spin" size={18} />
                      {L("continuing")}
                    </>
                  ) : (
                    L("waitlistNotify")
                  )}
                </button>
                <button
                  type="button"
                  className="dx-login__later"
                  disabled={busy}
                  onClick={goLater}
                >
                  {L("waitlistLater")}
                </button>
              </div>
            ) : confirming ? (
              <div className="dx-login__actions">
                <button type="submit" className="dx-login__submit" disabled={busy}>
                  {busy ? (
                    <>
                      <LoaderCircle className="dx-login__spin" size={18} />
                      {oauthBusy ? L("openingMailbox") : L("confirming")}
                    </>
                  ) : (
                    L("yesContinue")
                  )}
                </button>
                <button
                  type="button"
                  className="dx-login__secondary"
                  disabled={busy}
                  onClick={goChangeEmail}
                >
                  {L("changeEmail")}
                </button>
                <button
                  type="button"
                  className="dx-login__later"
                  disabled={busy}
                  onClick={goLater}
                >
                  {L("later")}
                </button>
              </div>
            ) : (
              <button type="submit" className="dx-login__submit" disabled={busy}>
                {busy && oauthBusy === null ? (
                  <>
                    <LoaderCircle className="dx-login__spin" size={18} />
                    {L("continuing")}
                  </>
                ) : oauthBusy ? (
                  <>
                    <LoaderCircle className="dx-login__spin" size={18} />
                    {L("openingMailbox")}
                  </>
                ) : (
                  L("continueCta")
                )}
              </button>
            )}
          </form>
          )}

          {step === "email" ? (
            <div className="dx-login__availability" aria-label={L("servicesKicker")}>
              <p className="dx-login__services-kicker">
                {L("availableNow")}
              </p>
              <p className="dx-login__providers">{L("serviceMicrosoftTitle")}</p>
              <p className="dx-login__providers">{L("chipIcloud")}</p>
              <p className="dx-login__providers">AOL Mail</p>
              <p className="dx-login__providers">{L("chipGmail")} / {L("chipWorkspace")}</p>
              <p className="dx-login__providers">{L("chipYahoo")}</p>
            </div>
          ) : null}

          <p className="dx-login__legal-agree">
            {L("legalBefore")}{" "}
            <a href={TERMS_URL} target="_blank" rel="noopener noreferrer">
              {L("terms")}
            </a>{" "}
            {L("legalAnd")}{" "}
            <a href={PRIVACY_URL} target="_blank" rel="noopener noreferrer">
              {L("privacy")}
            </a>{" "}
            {L("legalAfter")}
          </p>
        </div>

        <InstallLoginLink />
        <footer className="dx-login__footer">
          <p className="dx-login__legal">
            <span>© HMSR · MR</span>
            <span>Héctor M. Salcido Roacho</span>
          </p>
        </footer>
      </section>
      {showGmailImap ? <GmailAppPasswordGuide email={email.trim().toLowerCase()} /> : null}
    </main>
  );
}
