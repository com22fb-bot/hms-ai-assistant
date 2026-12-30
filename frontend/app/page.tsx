"use client";

import {
  AlertTriangle,
  Eye,
  EyeOff,
  KeyRound,
  ShieldCheck,
} from "lucide-react";
import { FormEvent, useCallback, useEffect, useRef, useState } from "react";

import { DonextoMark } from "@/components/brand/DonextoMark";
import { GuidedImportWizard } from "@/components/GuidedImportWizard";
import { ImportStatusPanel } from "@/components/ImportStatusPanel";
import { safeUserMessage } from "@/lib/importWizardView";
import { NOTICE_TEXT, progressLang } from "@/lib/importProgressView";
import { DismissibleNotice } from "@/components/FloatingNotice";
import type { DownloadIssue } from "@/lib/nucleo/dashboardV3";
import { ConfirmEmailGate } from "@/components/auth/ConfirmEmailGate";
import { LoginScreen } from "@/components/auth/LoginScreen";
import { PasskeyEnrollPrompt } from "@/components/auth/PasskeyEnrollPrompt";
import { OAuthReturnNotice } from "@/components/auth/OAuthReturnNotice";
import { MailboxConnectModal } from "@/components/MailboxConnectModal";
import "@/components/hms-mobile-shell.css";
import "@/components/guided-import.css";
import { MailInbox, type MailAppearance } from "@/components/MailInbox";
import { NucleoApp, type MailSyncState } from "@/components/nucleo/NucleoApp";
import {
  canOpenInitialImport,
  ONBOARDING_DECISION_TIMEOUT_MS,
  type PushOnboardingState,
} from "@/lib/nucleo/onboardingGate";
import { LanguageProvider, useLanguage } from "@/lib/i18n/LanguageProvider";
import { shellText, type ShellKey } from "@/lib/i18n/appShell";
import "@/components/mail-inbox.css";
import { useCases } from "@/hooks/useCases";
import { useGoogleStatus } from "@/hooks/useGoogleStatus";
import { reauthPrompt } from "@/lib/reauth";
import { useAppAuth } from "@/hooks/useAppAuth";
import { ACCOUNT_VS_MAILBOX } from "@/lib/accountVsMailbox";
import { mailboxConnectModeFromEmail } from "@/lib/mailboxSignup";
import { HmsApiError, hmsJson } from "@/lib/hmsApi";
import { DEFAULT_PREFS, readLocalPrefs } from "@/lib/nucleo/prefs";
import { mailOpenAction } from "@/lib/nucleo/importUiState";
import { createAutoRefreshLoop, runAutoRefreshCycle, type AutoLoop, type AutoRefreshResponse } from "@/lib/nucleo/autoMailRefresh";
import { isAuthError, refreshMailbox, type ImportStatusPayload } from "@/lib/nucleo/mailRefresh";
import { supabase } from "@/lib/supabase";

/** The reading view follows the Núcleo IA theme and accessibility prefs. */
function mailAppearance(userId: string): MailAppearance {
  const prefs = readLocalPrefs(userId) ?? DEFAULT_PREFS;
  return {
    theme: prefs.theme === "nucleo-claro" || prefs.theme === "day" ? "light" : "dark",
    highContrast: prefs.highContrast,
    reducedMotion: prefs.reducedMotion,
    fontScale: prefs.fontScale,
    readAloud: prefs.readAloud,
    speechRate: prefs.speechRate,
  };
}

type ThemeId =
  | "midnight"
  | "aurora"
  | "accessible"
  | "graphite";

type AppSession = {
  id: string;
  email: string;
  name: string;
};

type ImportFlowStatus = {
  needs_initial_import: boolean;
  initial_import_complete: boolean;
  phase: "initial_review" | "downloading" | "classifying" | "ready" | "failed";
  active: Record<string, unknown> | null;
};


const THEMES: Array<{
  id: ThemeId;
  label: ShellKey;
}> = [
  { id: "accessible", label: "themeAccessible" },
  { id: "aurora", label: "themeAurora" },
  { id: "graphite", label: "themeGraphite" },
  { id: "midnight", label: "themeMidnight" },
];

function CheckingSessionLabel() {
  const { language } = useLanguage();
  return <span>{shellText(language, "checkingSession")}</span>;
}

function PasswordRecoveryScreen({
  theme,
  setTheme,
  onUpdatePassword,
  onCancel,
}: {
  theme: ThemeId;
  setTheme: (theme: ThemeId) => void;
  onUpdatePassword: (password: string) => Promise<void>;
  onCancel: () => Promise<void>;
}) {
  const { language } = useLanguage();
  const S = (key: ShellKey) => shellText(language, key);
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);

    if (password.length < 8) {
      setError(S("errShort"));
      return;
    }

    if (password !== confirmation) {
      setError(S("errMismatch"));
      return;
    }

    setBusy(true);

    try {
      await onUpdatePassword(password);
    } catch (requestError) {
      setError(
        requestError instanceof Error
          ? requestError.message
          : S("errUpdate"),
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="auth-screen" data-theme={theme}>
      <div className="auth-backdrop" />

      <section className="auth-recovery-shell">
        <div className="auth-panel-top">
          <div className="auth-panel-brand">
            <DonextoMark className="auth-logo" size={72} />
            <div>
              <strong>Donexto</strong>
              <small>{S("recoveryKicker")}</small>
            </div>
          </div>

          <label className="auth-theme">
            <span>{S("theme")}</span>
            <select
              value={theme}
              onChange={(event) =>
                setTheme(event.target.value as ThemeId)
              }
            >
              {THEMES.map((item) => (
                <option key={item.id} value={item.id}>
                  {S(item.label)}
                </option>
              ))}
            </select>
          </label>
        </div>

        <section className="auth-card auth-recovery-card">
          <div className="auth-card-heading">
            <span>{S("newPwdKicker")}</span>
            <h2>{S("protectTitle")}</h2>
            <p>
{S("protectBody")}
            </p>
          </div>

          <form onSubmit={submit}>
            <label className="auth-field">
              <span>{S("newPwd")}</span>
              <div>
                <KeyRound size={18} />
                <input
                  type={showPassword ? "text" : "password"}
                  value={password}
                  autoComplete="new-password"
                  autoCapitalize="none"
                  autoCorrect="off"
                  spellCheck={false}
                  placeholder={S("minChars")}
                  onChange={(event) =>
                    setPassword(event.target.value)
                  }
                />
                <button
                  type="button"
                  aria-label={
                    showPassword
                      ? S("hidePwd")
                      : S("showPwd")
                  }
                  onClick={() =>
                    setShowPassword((current) => !current)
                  }
                >
                  {showPassword ? (
                    <EyeOff size={18} />
                  ) : (
                    <Eye size={18} />
                  )}
                </button>
              </div>
            </label>

            <label className="auth-field">
              <span>{S("confirmPwd")}</span>
              <div>
                <ShieldCheck size={18} />
                <input
                  type={showPassword ? "text" : "password"}
                  value={confirmation}
                  autoComplete="new-password"
                  autoCapitalize="none"
                  autoCorrect="off"
                  spellCheck={false}
                  placeholder={S("typeAgain")}
                  onChange={(event) =>
                    setConfirmation(event.target.value)
                  }
                />
              </div>
            </label>

            {error ? (
              <div className="auth-error">
                <AlertTriangle size={17} />
                {error}
              </div>
            ) : null}

            <button
              type="submit"
              className="auth-submit"
              disabled={busy}
            >
              {busy
                ? S("updating")
                : S("savePwd")}
            </button>

            <button
              type="button"
              className="auth-cancel-recovery"
              disabled={busy}
              onClick={() => {
                void onCancel();
              }}
            >
{S("cancelRecovery")}
            </button>
          </form>
        </section>
      </section>
    </main>
  );
}

function Dashboard({
  session,
  onLogout,
}: {
  session: AppSession;
  onLogout: () => void;
}) {
  const { language: shellLanguage } = useLanguage();
  const shellLanguageRef = useRef(shellLanguage);
  useEffect(() => {
    shellLanguageRef.current = shellLanguage;
  }, [shellLanguage]);
  const {
    connection,
    loadingConnection,
    connectingYahoo,
    connectingMicrosoft,
    connectingIcloud,
    connectingAol,
    connectingYahooImap,
    connectingGmailImap,
    loadGoogleStatus,
    startGoogleConnection,
    startYahooConnection,
    startMicrosoftConnection,
    connectIcloud,
    connectAol,
    connectYahooImap,
    connectGmailImap,
  } = useGoogleStatus();

  const isGoogleMailbox =
    connection?.connected &&
    (connection.provider == null || connection.provider === "google");
  const isYahooMailbox =
    connection?.connected && connection.provider === "yahoo";
  const isMicrosoftMailbox =
    connection?.connected && connection.provider === "microsoft";
  const isGmailImapMailbox =
    connection?.connected && connection.provider === "gmail_imap";
  const yahooIdentityReady =
    connection?.provider === "yahoo" && Boolean(connection.has_access_token);
  const microsoftIdentityReady =
    connection?.provider === "microsoft" && Boolean(connection.has_access_token);
  const yahooMailPending = yahooIdentityReady && !Boolean(connection?.connected);
  const microsoftMailPending =
    microsoftIdentityReady && !Boolean(connection?.connected);
  const yahooMailReadAvailable = Boolean(connection?.mail_read_available);
  const gmailIdentityWithoutRead =
    Boolean(session.email) &&
    mailboxConnectModeFromEmail(session.email) === "gmail" &&
    !isGoogleMailbox &&
    !isGmailImapMailbox &&
    !isMicrosoftMailbox;
  const yahooIdentityWithoutRead =
    mailboxConnectModeFromEmail(session.email) === "yahoo" &&
    !isYahooMailbox &&
    !isMicrosoftMailbox;
  const isIcloudMailbox =
    connection?.connected && connection.provider === "icloud";
  const isAolMailbox =
    connection?.connected && connection.provider === "aol";
  const usesGuidedImport = Boolean(
    isGoogleMailbox || isYahooMailbox || isMicrosoftMailbox || isIcloudMailbox || isGmailImapMailbox || isAolMailbox,
  );

  const { syncing, syncAllMessages, loadDashboard } = useCases(
    Boolean(connection?.connected),
  );

  const [notice, setNotice] = useState<string | null>(null);
  const [guidedImportOpen, setGuidedImportOpen] = useState(false);
  // DON-93: el asistente de descarga se puede minimizar a una píldora sin detener la descarga.
  const [guidedImportMinimized, setGuidedImportMinimized] = useState(false);
  const [mailboxPickerOpen, setMailboxPickerOpen] = useState(false);
  const [mailOpen, setMailOpen] = useState(false);
  const [downloadIssue, setDownloadIssue] = useState<DownloadIssue>(null);
  const updateDownloadIssue = useCallback((next: DownloadIssue) => {
    setDownloadIssue((current) => current?.kind === next?.kind && current?.errors === next?.errors ? current : next);
  }, []);
  const [mailInitialMessageId, setMailInitialMessageId] = useState<string | null>(null);
  const [mailCategory, setMailCategory] = useState<string | null>(null);
  const [importFlowStatus, setImportFlowStatus] =
    useState<ImportFlowStatus | null>(null);
  const syncImportFlowStatus = useCallback((next: {
    needs_initial_import?: boolean;
    initial_import_complete?: boolean;
    phase?: string;
  }) => {
    const completed = next.initial_import_complete;
    const needs = next.needs_initial_import;
    if (typeof completed !== "boolean" || typeof needs !== "boolean") return;
    setImportFlowStatus((current) => {
      if (!current) return current;
      if (current.initial_import_complete === completed && current.needs_initial_import === needs) return current;
      return {
        ...current,
        initial_import_complete: completed,
        needs_initial_import: needs,
        phase: (next.phase ?? current.phase) as ImportFlowStatus["phase"],
        active: completed ? null : current.active,
      };
    });
  }, []);
  const [initialFlowOpened, setInitialFlowOpened] = useState(false);
  // La importación inicial espera a que el paso de notificaciones termine o se omita.
  const [wantsInitialImport, setWantsInitialImport] = useState(false);
  const [pushOnboarding, setPushOnboarding] = useState<PushOnboardingState>("pending");
  useEffect(() => {
    if (pushOnboarding !== "pending") return;
    const timer = window.setTimeout(() => {
      setPushOnboarding((current) => (current === "pending" ? "done" : current));
    }, ONBOARDING_DECISION_TIMEOUT_MS);
    return () => window.clearTimeout(timer);
  }, [pushOnboarding]);
  useEffect(() => {
    if (!canOpenInitialImport(wantsInitialImport, pushOnboarding)) return;
    const timer = window.setTimeout(() => {
      setWantsInitialImport(false);
      setGuidedImportMinimized(false);
      setGuidedImportOpen(true);
    }, 0);
    return () => window.clearTimeout(timer);
  }, [wantsInitialImport, pushOnboarding]);
  const [billingBusy, setBillingBusy] = useState(false);
  const [planNotice, setPlanNotice] = useState<string | null>(null);
  const [mailSync, setMailSync] = useState<MailSyncState>({ phase: "idle" });
  const mailSyncBusy = useRef(false);

  /**
   * "Traer correo nuevo": a real incremental import through the guided
   * import (read-only), with progress and a result the user can see.
   */
  const refreshMailNow = useCallback(async () => {
    if (!connection?.connected) {
      setMailboxPickerOpen(true);
      return;
    }
    if (!usesGuidedImport) {
      await syncAllMessages();
      return;
    }
    if (mailSyncBusy.current) return;
    mailSyncBusy.current = true;
    setMailSync({ phase: "running", downloaded: 0 });
    try {
      const result = await refreshMailbox({
        start: () => hmsJson("/api/hms/gmail/import/start", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ mode: "incremental" }),
        }),
        status: () => hmsJson<ImportStatusPayload>("/api/hms/gmail/import/status", { cache: "no-store" }),
        sleep: (ms) => new Promise((resolve) => window.setTimeout(resolve, ms)),
        now: () => Date.now(),
        onProgress: (downloaded) => setMailSync({ phase: "running", downloaded }),
      });
      if (result.ok) {
        setMailSync({ phase: "done", inserted: result.inserted, createdCases: result.createdCases });
        setImportFlowStatus((current) => current ? { ...current, phase: "ready", active: null } : current);
        void loadDashboard();
        window.dispatchEvent(new Event("hms:data-changed"));
      } else if (result.reason === "initial") {
        setMailSync({ phase: "idle" });
        setWantsInitialImport(true);
      } else {
        setMailSync({ phase: "error", reason: result.reason, message: result.message });
      }
    } catch (requestError) {
      const message = requestError instanceof Error ? requestError.message : "";
      setMailSync({
        phase: "error",
        reason: isAuthError(message) ? "auth" : "failed",
        message,
      });
    } finally {
      mailSyncBusy.current = false;
    }
  }, [connection?.connected, loadDashboard, syncAllMessages, usesGuidedImport]);

  /**
   * Correo automático: al abrir la app y cada N minutos (Configuración ›
   * Correo). El backend decide con POST /gmail/import/auto (interruptor
   * AUTO_MAIL_REFRESH_ENABLED, 1 por cuenta por minuto, sin apilar trabajos).
   * Si hay que reconectar, avisa una sola vez y se detiene.
   */
  const [autoRefreshMinutes, setAutoRefreshMinutes] = useState(
    () => (readLocalPrefs(session.id) ?? DEFAULT_PREFS).autoRefreshMinutes,
  );
  const autoLoopRef = useRef<AutoLoop | null>(null);
  const autoRefreshReady = Boolean(
    connection?.connected && usesGuidedImport && importFlowStatus?.initial_import_complete,
  );
  useEffect(() => {
    if (!autoRefreshReady) return;
    const loop = createAutoRefreshLoop({
      runCycle: () => mailSyncBusy.current
        ? Promise.resolve({ kind: "continue" as const })
        : runAutoRefreshCycle({
            auto: () => hmsJson<AutoRefreshResponse>("/api/hms/gmail/import/auto", { method: "POST" }),
            status: () => hmsJson<ImportStatusPayload>("/api/hms/gmail/import/status", { cache: "no-store" }),
            sleep: (ms) => new Promise((resolve) => window.setTimeout(resolve, ms)),
            now: () => Date.now(),
          }),
      setTimer: (fn, ms) => window.setTimeout(fn, ms),
      clearTimer: (handle) => window.clearTimeout(handle as number),
      isVisible: () => document.visibilityState !== "hidden",
      onReconnect: () => setMailSync({ phase: "error", reason: "auth", message: "" }),
      onNewMail: () => {
        void loadDashboard();
        window.dispatchEvent(new Event("hms:data-changed"));
      },
    });
    autoLoopRef.current = loop;
    loop.start(autoRefreshMinutes);
    const onVisible = () => {
      if (document.visibilityState === "visible") loop.kick();
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      document.removeEventListener("visibilitychange", onVisible);
      loop.stop();
      autoLoopRef.current = null;
    };
    // The interval change is applied by the effect below without restarting.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoRefreshReady, loadDashboard]);
  useEffect(() => {
    autoLoopRef.current?.setMinutes(autoRefreshMinutes);
  }, [autoRefreshMinutes]);

  useEffect(() => {
    if (loadingConnection) {
      return;
    }
    const timer = window.setTimeout(() => {
      if (connection?.connected || yahooIdentityReady || microsoftIdentityReady) {
        setMailboxPickerOpen(false);
        return;
      }
      setMailboxPickerOpen(true);
    }, 0);
    return () => window.clearTimeout(timer);
  }, [connection?.connected, loadingConnection, yahooIdentityReady, microsoftIdentityReady]);

  useEffect(() => {
    if (
      loadingConnection
      || !usesGuidedImport
      || initialFlowOpened
    ) {
      return;
    }

    let cancelled = false;

    void hmsJson<ImportFlowStatus>(
      "/api/hms/gmail/import/status",
      { cache: "no-store" },
    )
      .then((current) => {
        if (cancelled) {
          return;
        }

        setImportFlowStatus(current);

        // Con una descarga en curso se queda en el panel: el estado va en ImportStatusPanel.
        if (current.needs_initial_import && !current.active) {
          setWantsInitialImport(true);
        }

        setInitialFlowOpened(true);
      })
      .catch(() => {
        if (!cancelled) {
          setNotice(shellText(shellLanguageRef.current, "errPrepareImport"));
          setInitialFlowOpened(true);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [
    usesGuidedImport,
    initialFlowOpened,
    loadingConnection,
  ]);

  async function startNormalPlanCheckout() {
    setBillingBusy(true);
    setPlanNotice(null);
    try {
      const result = await hmsJson<{ checkout_url?: string; message?: string }>(
        "/api/hms/billing/checkout",
        { method: "POST" },
      );
      if (result.checkout_url) {
        window.location.assign(result.checkout_url);
        return;
      }
      setPlanNotice(result.message || ACCOUNT_VS_MAILBOX.planNormalMissingKey);
    } catch (requestError) {
      setPlanNotice(
        requestError instanceof HmsApiError
          ? requestError.message
          : ACCOUNT_VS_MAILBOX.planNormalMissingKey,
      );
    } finally {
      setBillingBusy(false);
    }
  }

  function openMailboxConnect() {
    setMailboxPickerOpen(true);
    setNotice(null);
  }

  useEffect(() => {
    const retry = () => {
      setMailboxPickerOpen(true);
      setNotice(null);
    };
    window.addEventListener("donexto:oauth-retry", retry);
    return () => window.removeEventListener("donexto:oauth-retry", retry);
  }, []);

  function stayOnYahooPending() {
    setGuidedImportOpen(false);
    setMailboxPickerOpen(true);
    setNotice(null);
  }

  const reauth = reauthPrompt(connection);

  function requestMailboxOrExplain() {
    if (connection?.connected) {
      setGuidedImportMinimized(false);
      setGuidedImportOpen(true);
      return;
    }
    if (yahooMailPending) {
      if (yahooMailReadAvailable) {
        void startYahooConnection({
          intent: "mailbox",
          loginHint: session.email,
        });
        return;
      }
      stayOnYahooPending();
      return;
    }
    if (microsoftMailPending) {
      void startMicrosoftConnection({
        intent: "mailbox",
        loginHint: session.email,
      });
      return;
    }
    openMailboxConnect();
  }

  function openMailView(messageId?: string | null) {
    setMailCategory(null);
    setMailInitialMessageId(messageId ?? null);
    if (!connection?.connected) {
      requestMailboxOrExplain();
      return;
    }
    if (
      mailOpenAction(
        importFlowStatus ? importFlowStatus.initial_import_complete : undefined,
        downloadIssue?.kind === "running",
      ) === "wizard"
    ) {
      setGuidedImportMinimized(false);
      setGuidedImportOpen(true);
      return;
    }
    setMailOpen(true);
  }

  useEffect(() => {
    const timer = window.setTimeout(() => {
      const params = new URLSearchParams(window.location.search);
      const messageId = params.get("mail");
      if (!messageId) return;
      setMailCategory(null);
      setMailInitialMessageId(messageId);
      setMailOpen(true);
      params.delete("mail");
      const next = params.toString();
      window.history.replaceState({}, "", next ? `/?${next}` : "/");
    }, 0);
    return () => window.clearTimeout(timer);
  }, []);

  return (
    <>
      <PasskeyEnrollPrompt userId={session.id} />
      <NucleoApp
        userId={session.id}
        email={session.email}
        name={session.name}
        connected={Boolean(connection?.connected)}
        mailboxEmail={connection?.email ?? null}
        provider={connection?.provider ?? null}
        syncing={syncing || mailSync.phase === "running"}
        yahooPending={yahooMailPending || yahooIdentityWithoutRead}
        gmailPending={gmailIdentityWithoutRead}
        showPlan={Boolean(isMicrosoftMailbox)}
        planBusy={billingBusy}
        planNotice={planNotice}
        downloadIssue={connection?.connected ? downloadIssue : null}
        importPending={Boolean(
          usesGuidedImport && importFlowStatus && !importFlowStatus.initial_import_complete,
        )}
        onSignOut={onLogout}
        onConnect={requestMailboxOrExplain}
        onRefreshMail={() => {
          void refreshMailNow();
        }}
        mailSync={mailSync}
        onMailSyncDismiss={() => setMailSync({ phase: "idle" })}
        onAutoRefreshMinutes={setAutoRefreshMinutes}
        overlayOpen={(guidedImportOpen && !guidedImportMinimized) || mailboxPickerOpen || mailOpen}
        onPushOnboardingState={setPushOnboarding}
        onOpenInbox={openMailView}
        onOpenImport={() => {
          setGuidedImportMinimized(false);
          setGuidedImportOpen(true);
        }}
        onPlan={() => {
          void startNormalPlanCheckout();
        }}
      />
      {notice ? (
        <DismissibleNotice resetKey={notice} onDismiss={() => setNotice(null)} testId="external-notice-close">
          <p className="nx-external-notice" role="status"><span>{safeUserMessage(notice, NOTICE_TEXT[progressLang(shellLanguage)].connectFailed)}</span></p>
        </DismissibleNotice>
      ) : null}
      {reauth && !notice ? (
        <DismissibleNotice resetKey={reauth.title + reauth.detail} testId="reauth-notice-close">
        <div className="nx-external-notice nx-reauth" role="alert">
          <strong>{reauth.title}</strong>
          <span>{reauth.detail}</span>
          <button type="button" className="nx-reauth-btn" onClick={requestMailboxOrExplain}>
            Reconectar
          </button>
        </div>
        </DismissibleNotice>
      ) : null}

        {usesGuidedImport ? (
          <ImportStatusPanel
            onStatus={updateDownloadIssue}
            onServerStatus={syncImportFlowStatus}
            onFinished={() => {
              void loadDashboard();
              window.dispatchEvent(new Event("hms:data-changed"));
            }}
          />
        ) : null}

        {mailboxPickerOpen ? (
          <MailboxConnectModal
            open={mailboxPickerOpen}
            connectingYahoo={connectingYahoo}
            connectingMicrosoft={connectingMicrosoft}
            connectingIcloud={connectingIcloud}
            connectingAol={connectingAol}
            connectingYahooImap={connectingYahooImap}
            connectingGmailImap={connectingGmailImap}
            required={!connection?.connected && !yahooIdentityReady && !microsoftIdentityReady}
            accountEmail={session.email}
            mode={mailboxConnectModeFromEmail(session.email)}
            onClose={() => {
              if (!connection?.connected && !yahooIdentityReady && !microsoftIdentityReady) {
                return;
              }
              setMailboxPickerOpen(false);
            }}
            onConnectGoogle={async () => {
              setNotice(
                shellText(shellLanguage, "toGoogle", { email: session.email }),
              );
              try {
                await startGoogleConnection();
              } catch (requestError) {
                const message =
                  requestError instanceof Error
                    ? requestError.message
                    : shellText(shellLanguage, "errGoogle");
                setNotice(message);
                throw requestError instanceof Error
                  ? requestError
                  : new Error(message);
              }
            }}
            onConnectIcloud={async (email, appPassword) => {
              await connectIcloud(email, appPassword);
              setMailboxPickerOpen(false);
              setNotice(null);
            }}
            onConnectAol={async (email, appPassword) => {
              await connectAol(email, appPassword);
              setMailboxPickerOpen(false);
              setNotice(null);
            }}
            onConnectGmailImap={async (email, appPassword) => {
              await connectGmailImap(email, appPassword);
              setMailboxPickerOpen(false);
              setNotice(null);
            }}
            onConnectYahooImap={async (email, appPassword) => {
              await connectYahooImap(email, appPassword);
              setMailboxPickerOpen(false);
              setNotice(null);
            }}
            onConnectMicrosoft={async () => {
              setNotice(shellText(shellLanguage, "toMicrosoft"));
              try {
                await startMicrosoftConnection({
                  intent: microsoftIdentityReady ? "mailbox" : "login",
                  loginHint: session.email,
                });
              } catch (requestError) {
                const message =
                  requestError instanceof Error
                    ? requestError.message
                    : shellText(shellLanguage, "errMicrosoft");
                setNotice(message);
                throw requestError instanceof Error
                  ? requestError
                  : new Error(message);
              }
            }}
            onSignOut={onLogout}
          />
        ) : null}

        {mailOpen ? (
          <MailInbox
            initialCategory={mailCategory}
            initialMessageId={mailInitialMessageId}
            appearance={mailAppearance(session.id)}
            onClose={() => {
              setMailOpen(false);
              setMailInitialMessageId(null);
              void loadDashboard();
              window.dispatchEvent(new Event("hms:data-changed"));
            }}
          />
        ) : null}

        {guidedImportOpen ? (
          <GuidedImportWizard
            onClose={() => setGuidedImportOpen(false)}
            minimized={guidedImportMinimized}
            onMinimize={() => setGuidedImportMinimized(true)}
            onRestore={() => setGuidedImportMinimized(false)}
            onReconnect={() => {
              setGuidedImportOpen(false);
              openMailboxConnect();
            }}
            onComplete={() => {
              setGuidedImportOpen(false);
              setImportFlowStatus({
                needs_initial_import: false,
                initial_import_complete: true,
                phase: "ready",
                active: null,
              });
              void Promise.all([
                loadDashboard(),
                loadGoogleStatus(),
              ]);
            }}
          />
        ) : null}

    </>
  );
}

export default function HomePage() {
  const [theme, setTheme] = useState<ThemeId>("accessible");
  const {
    session,
    loading,
    passwordRecovery,
    needsEmailConfirm,
    signIn,
    signInWithGoogle,
    signInWithYahoo,
    signInWithMicrosoft,
    signInWithProvider,
    adoptIcloudSession,
    signUp,
    resendSignupEmail,
    signInWithMagicLink,
    signOut,
    resetPassword,
    updatePassword,
    cancelPasswordRecovery,
    refreshSession,
    sendDonextoVerifyEmail,
  } = useAppAuth();

  useEffect(() => {
    window.localStorage.setItem("hms-approved-theme", theme);
  }, [theme]);

  return (
    <LanguageProvider userId={session?.id ?? null}>
      <OAuthReturnNotice
        onRetry={() => {
          // Con sesión: abre el selector de buzón. Sin sesión: el botón de Google queda a la vista.
          window.dispatchEvent(new Event("donexto:oauth-retry"));
        }}
      />
      {loading ? (
        <div className="app-loading-screen">
          <DonextoMark className="app-loading-mark" size={96} alt="Donexto — Do Next To…" />
          <CheckingSessionLabel />
        </div>
      ) : passwordRecovery ? (
        <PasswordRecoveryScreen
          theme={theme}
          setTheme={setTheme}
          onUpdatePassword={updatePassword}
          onCancel={cancelPasswordRecovery}
        />
      ) : !session ? (
        <LoginScreen
          theme={theme}
          setTheme={setTheme}
          onSignIn={signIn}
          onSignUp={signUp}
          onSignInWithGoogle={signInWithGoogle}
          onSignInWithYahoo={signInWithYahoo}
          onSignInWithMicrosoft={signInWithMicrosoft}
          onSignInWithProvider={signInWithProvider}
          onIcloudSession={adoptIcloudSession}
          onYahooSession={adoptIcloudSession}
          onResendSignupEmail={resendSignupEmail}
          onMagicLink={signInWithMagicLink}
          onResetPassword={resetPassword}
        />
      ) : needsEmailConfirm ? (
        <ConfirmEmailGate
          email={session.email}
          onResend={sendDonextoVerifyEmail}
          onRefresh={refreshSession}
          onSignOut={signOut}
        />
      ) : (
        <Dashboard
          session={session}
          onLogout={() => {
            // Sign out with Supabase; if the network call fails, still drop the
            // local session so the user is never stuck inside the app.
            void signOut()
              .catch(() => supabase.auth.signOut({ scope: "local" }).catch(() => undefined))
              .finally(() => window.location.replace("/"));
          }}
        />
      )}
    </LanguageProvider>
  );
}
