"use client";

import { useState, useSyncExternalStore, type ReactNode } from "react";
import {
  Bell,
  Captions,
  Contrast,
  Eye,
  Globe,
  Keyboard,
  Lock,
  LogOut,
  Mail,
  Palette,
  Pause,
  RefreshCw,
  RotateCcw,
  Shield,
  Type,
  Volume2,
  Waves,
} from "lucide-react";

import { LANGUAGE_OPTIONS, type AppLanguage } from "@/lib/i18n/languages";
import type { NxKey } from "@/lib/nucleo/copy";
import type { NucleoPrefs, NucleoTheme, AlertRuleKind } from "@/lib/nucleo/prefs";
import { AUTO_REFRESH_CHOICES } from "@/lib/nucleo/autoMailRefresh";
import { NUCLEO_THEMES } from "@/lib/nucleo/prefs";
import type { PushDevice } from "@/lib/nucleo/pushClient";
import {
  DEFAULT_NOTIFICATION_TONE_ID,
  NOTIFICATION_TONES,
  NOTIFICATION_TONE_GROUPS,
  getNotificationToneId,
  setNotificationToneId,
  type NotificationToneId,
} from "@/lib/nucleo/notificationTones";

import { installTextsFrom } from "@/components/pwa/installTexts";
import { InstallSettingsRow } from "@/components/pwa/InstallSettingsRow";
import { Nexto } from "@/components/nucleo/Nexto";
import { ReturningMailboxCard } from "@/components/nucleo/ReturningMailboxCard";
import { AccountDeletionNotice } from "@/components/nucleo/AccountDeletionNotice";
import { DeleteAccountSection } from "@/components/nucleo/DeleteAccountModal";
import { InboundForwardCard } from "@/components/nucleo/InboundForwardCard";

type T = (key: NxKey, vars?: Record<string, string | number>) => string;

const TONE_CHANGE_EVENT = "donexto-notification-tone";

function subscribeToneStorage(onChange: () => void): () => void {
  window.addEventListener("storage", onChange);
  window.addEventListener(TONE_CHANGE_EVENT, onChange);
  return () => {
    window.removeEventListener("storage", onChange);
    window.removeEventListener(TONE_CHANGE_EVENT, onChange);
  };
}

const THEME_COPY: Record<NucleoTheme, { name: NxKey; hint: NxKey }> = {
  nucleo: { name: "themeNucleo", hint: "themeNucleoHint" },
  "nucleo-claro": { name: "themeClaro", hint: "themeClaroHint" },
  command: { name: "themeCommand", hint: "themeCommandHint" },
  day: { name: "themeDay", hint: "themeDayHint" },
};

const SCALES = [0.9, 1, 1.25, 1.5];

export type SettingsTab =
  | "account"
  | "mail"
  | "notifications"
  | "appearance"
  | "privacy"
  | "alerts";

export function SettingsView(props: {
  t: T;
  tab: SettingsTab;
  onTab: (tab: SettingsTab) => void;
  prefs: NucleoPrefs;
  onChange: (next: NucleoPrefs) => void;
  email: string;
  name: string;
  language: AppLanguage;
  onLanguage: (language: AppLanguage) => void;
  mailboxEmail: string | null;
  connected: boolean;
  devices: PushDevice[];
  localEndpoint: string | null;
  pushMessage: string | null;
  onEnablePush: () => void;
  onTestPush: () => void;
  onRemoveDevice: (endpoint: string) => void;
  onReopenGuide: () => void;
  onSignOut: () => void;
  onConnect: () => void;
  onRefresh: () => void;
  /** An incremental mail sync is running ("Traer correo nuevo"). */
  refreshBusy?: boolean;
  /** Progress/result line under the mail buttons. */
  refreshNote?: { text: string; error: boolean } | null;
  onInbox: () => void;
  onImport: () => void;
  showPlan: boolean;
  planBusy: boolean;
  planNotice: string | null;
  onPlan: () => void;
  ruleKind: AlertRuleKind;
  ruleValue: string;
  onRuleKind: (kind: AlertRuleKind) => void;
  onRuleValue: (value: string) => void;
  onAddRule: () => void;
  onDeleteRule: (id: string) => void;
  onPreviewVoice: () => void;
  onPreviewSound: (toneId?: NotificationToneId) => void;
  /** Robot guía oculto en este dispositivo (localStorage, no se envía al servidor). */
  nextoHiddenLocally?: boolean;
  onNextoHiddenLocally?: (hidden: boolean) => void;
}) {
  const { t, prefs, onChange } = props;
  const patch = (partial: Partial<NucleoPrefs>) => onChange({ ...prefs, ...partial });
  // Tono de aviso elegido en este dispositivo (localStorage). Se lee después de montar para evitar diferencias con el servidor.
  const storedToneId = useSyncExternalStore(subscribeToneStorage, getNotificationToneId, () => DEFAULT_NOTIFICATION_TONE_ID);
  // Si el almacenamiento no está disponible, la elección vive solo en esta sesión.
  const [sessionToneId, setSessionToneId] = useState<NotificationToneId | null>(null);
  const toneId = sessionToneId ?? storedToneId;
  const chooseTone = (next: string) => {
    const saved = setNotificationToneId(next);
    setSessionToneId(saved);
    if (typeof window !== "undefined") window.dispatchEvent(new Event(TONE_CHANGE_EVENT));
    props.onPreviewSound(saved);
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
      <div className="set-head">
        <div className="crumbs">
          <span>{t("settingsCrumb")}</span>
          <b>{tabTitle(t, props.tab)}</b>
        </div>
        <div style={{ display: "flex", justifyContent: "space-between", gap: 16, flexWrap: "wrap" }}>
          <div>
            <h1>{tabTitle(t, props.tab)}</h1>
            <p>{props.tab === "appearance" ? t("settingsHelp") : t("notifHelp")}</p>
          </div>
          <div className="tabs" role="tablist">
            {(["account", "mail", "notifications", "appearance", "privacy", "alerts"] as SettingsTab[]).map((tab) => (
              <button
                key={tab}
                type="button"
                role="tab"
                aria-selected={props.tab === tab}
                className={props.tab === tab ? "on" : undefined}
                onClick={() => props.onTab(tab)}
                data-help-key={`tab${tab.charAt(0).toUpperCase()}${tab.slice(1)}`}
                style={{ background: "transparent", border: 0, color: "inherit", font: "inherit" }}
              >
                {tabLabel(t, tab)}
              </button>
            ))}
          </div>
        </div>
      </div>

      {props.tab === "appearance" ? (
        <Appearance t={t} prefs={prefs} patch={patch} onPreviewVoice={props.onPreviewVoice} nextoHiddenLocally={props.nextoHiddenLocally} onNextoHiddenLocally={props.onNextoHiddenLocally} onReset={() => onChange({ ...prefs, theme: "nucleo", fontScale: 1, highContrast: false, reducedMotion: false, speechRate: 1, guide: true, readAloud: true, screenReader: true, visualAlerts: true, badges: true, flash: true, vibrate: true, captions: true, transcript: true, soundEnabled: true, volume: 0.8 })} />
      ) : null}

      {props.tab === "account" ? (
        <section className="card set-card">
          <div className="set-row">
            <span className="ic"><Globe className="i" /></span>
            <div>
              <div className="t">{t("accountEmail")}</div>
              <div className="d">{props.email}</div>
            </div>
          </div>
          <div className="field" data-help-key="language">
            <label htmlFor="nx-lang">{t("language")}</label>
            <select
              id="nx-lang"
              value={props.language}
              onChange={(event) => props.onLanguage(event.target.value as AppLanguage)}
            >
              {LANGUAGE_OPTIONS.map((option) => (
                <option key={option.code} value={option.code}>
                  {option.nativeName}
                </option>
              ))}
            </select>
          </div>
          {props.showPlan ? (
            <div className="set-row" data-help-key="plan">
              <span className="ic"><Shield className="i" /></span>
              <div>
                <div className="t">{t("planTitle")}</div>
                <div className="d">{props.planNotice || t("planBody")}</div>
              </div>
              <button type="button" className="btn primary sm" disabled={props.planBusy} onClick={props.onPlan}>
                {props.planBusy ? t("planBusy") : t("planCta")}
              </button>
            </div>
          ) : null}
          <div className="set-row">
            <span className="ic"><Lock className="i" /></span>
            <div>
              <div className="t">{props.name}</div>
              <div className="d">{t("personal")}</div>
            </div>
            <button type="button" className="btn logout-btn" data-help-key="logout" onClick={props.onSignOut}><LogOut className="i" />{t("signOut")}</button>
          </div>
          <DeleteAccountSection language={props.language} onDeleted={props.onSignOut} />
        </section>
      ) : null}

      {props.tab === "mail" ? (
        <ReturningMailboxCard language={props.language} onReconnect={props.onConnect} onReactivated={props.onRefresh} />
      ) : null}

      {props.tab === "mail" ? (
        <InboundForwardCard language={props.language} />
      ) : null}

      {props.tab === "mail" ? (
        <section className="card set-card" data-help-key="mail-card">
          <div className="set-row">
            <span className="ic"><Mail className="i" /></span>
            <div>
              <div className="t">{props.connected ? props.mailboxEmail : t("mailboxMissing")}</div>
              <div className="d">{t("mailReadOnly")}</div>
            </div>
          </div>
          <div className="onboard-actions" style={{ padding: "0 20px 16px" }}>
            {/* Quien ya tiene el buzón conectado no ve «Conectar buzón»: solo se
                conecta la primera vez. Para importar queda «Importar correo».
                Si el buzón pierde la autorización, el aviso «Vuelve a conectar» lo indica. */}
            {!props.connected ? (
              <button type="button" className="btn primary sm" data-help-key="connect-mail" onClick={props.onConnect}>{t("connect")}</button>
            ) : null}
            <button type="button" className="btn sm" data-help-key="refresh-mail" aria-busy={props.refreshBusy || undefined} disabled={props.refreshBusy} onClick={props.onRefresh}>
              {props.refreshBusy ? <RefreshCw className="i sm sync-spin" aria-hidden /> : <RefreshCw className="i sm" aria-hidden />}
              {props.refreshBusy ? t("mailSyncRunning") : t("refreshMail")}
            </button>
            <button type="button" className="btn sm" data-help-key="open-inbox" onClick={props.onInbox}>{t("openInbox")}</button>
            <button type="button" className="btn sm" data-help-key="importMail" onClick={props.onImport}>{t("importMail")}</button>
          </div>
          <div className="set-row" data-help-key="auto-refresh-mail">
            <span className="ic"><RefreshCw className="i" /></span>
            <div>
              <div className="t">{t("autoRefresh")}</div>
              <div className="d">{t("autoRefreshHelp")}</div>
            </div>
            <select
              aria-label={t("autoRefresh")}
              value={String(prefs.autoRefreshMinutes)}
              onChange={(event) => patch({ autoRefreshMinutes: Number(event.target.value) })}
            >
              {AUTO_REFRESH_CHOICES.map((minutes) => (
                <option key={minutes} value={String(minutes)}>{minutes} min</option>
              ))}
            </select>
          </div>
          {props.refreshNote ? (
            <p className={props.refreshNote.error ? "set-sync-note is-error" : "set-sync-note"} role={props.refreshNote.error ? "alert" : "status"} style={{ padding: "0 20px 16px", marginTop: 0 }}>{props.refreshNote.text}</p>
          ) : null}
        </section>
      ) : null}

      {props.tab === "notifications" ? (
        <section className="card set-card" data-help-key="push">
          <div className="card-h">
            <h3><Bell className="i" />{t("notifTitle")}</h3>
          </div>
          <p style={{ padding: "0 20px 12px", color: "var(--text-2)" }}>{t("notifHelp")}</p>
          {props.pushMessage ? <p className="error-line" style={{ padding: "0 20px 12px" }} role="status">{props.pushMessage}</p> : null}
          <div className="onboard-actions" style={{ padding: "0 20px 16px" }}>
            <button type="button" className="btn primary sm" onClick={props.onEnablePush}>{t("enable")}</button>
            <button type="button" className="btn sm" onClick={props.onTestPush}>{t("test")}</button>
            <button type="button" className="btn sm" onClick={props.onReopenGuide}>{t("reopenGuide")}</button>
          </div>
          <div className="set-row">
            <span className="ic"><Volume2 className="i" /></span>
            <div>
              <div className="t">{t("sound")}</div>
              <div className="d">{t("soundHelp")}</div>
            </div>
            <Switch on={prefs.soundEnabled} label={t("sound")} onToggle={() => patch({ soundEnabled: !prefs.soundEnabled })} t={t} />
          </div>
          <div className="field">
            <label htmlFor="nx-volume">{t("volume")} {Math.round(prefs.volume * 100)}%</label>
            <input
              id="nx-volume"
              type="range"
              min={0}
              max={1}
              step={0.05}
              value={prefs.volume}
              onChange={(event) => patch({ volume: Number(event.target.value) })}
            />
            <button type="button" className="listen" data-help-title={t("previewSound")} data-help={t("helpSound")} onClick={() => props.onPreviewSound()}>
              <Volume2 className="i" />{t("previewSound")}
            </button>
          </div>
          <div className="field" data-help-title={t("toneLabel")} data-help={t("toneHelp")}>
            <label htmlFor="nx-tone">{t("toneLabel")}</label>
            <select
              id="nx-tone"
              value={toneId}
              onChange={(event) => chooseTone(event.target.value)}
            >
              {NOTIFICATION_TONE_GROUPS.map((group) => (
                <optgroup key={group.group} label={t(group.labelKey)}>
                  {NOTIFICATION_TONES.filter((item) => item.group === group.group).map((item) => (
                    <option key={item.id} value={item.id}>{t(item.labelKey)}</option>
                  ))}
                </optgroup>
              ))}
            </select>
            <p className="d" style={{ color: "var(--text-2)", margin: 0 }}>{t("toneHelp")}</p>
            <button type="button" className="listen" data-help-title={t("previewSound")} data-help={t("helpSound")} onClick={() => props.onPreviewSound(toneId)}>
              <Volume2 className="i" />{t("previewSound")}
            </button>
          </div>
          <h3 style={{ padding: "8px 20px" }}>{t("devices")}</h3>
          {props.devices.filter((device) => device.is_active).length === 0 ? (
            <p style={{ padding: "0 20px 16px", color: "var(--text-3)" }}>{t("noDevices")}</p>
          ) : (
            props.devices.filter((device) => device.is_active).map((device) => (
              <div className="rule" key={device.id}>
                <div>
                  <b>{device.device_label || device.platform || t("thisDevice")}</b>
                  {device.endpoint && device.endpoint === props.localEndpoint ? (
                    <div className="d">{t("thisDevice")}</div>
                  ) : null}
                </div>
                {device.endpoint ? (
                  <button type="button" className="btn sm" onClick={() => props.onRemoveDevice(device.endpoint || "")}>
                    {t("removeDevice")}
                  </button>
                ) : null}
              </div>
            ))
          )}
        </section>
      ) : null}

      {props.tab === "privacy" ? (
        <section className="card set-card" data-help-key="privacy">
          <div className="card-h"><h3><Shield className="i" />{t("privacyTitle")}</h3></div>
          <p style={{ padding: "0 20px 18px", color: "var(--text-2)", lineHeight: 1.5 }}>{t("privacyBody")}</p>
        </section>
      ) : null}

      {props.tab === "privacy" ? (
        <AccountDeletionNotice language={props.language} onDeleted={(accountDeleted) => { if (accountDeleted) props.onSignOut(); }} />
      ) : null}

      {props.tab === "alerts" ? (
        <section className="card set-card" data-help-key="rules">
          <div className="card-h"><h3><Bell className="i" />{t("rulesTitle")}</h3></div>
          <p style={{ padding: "0 20px 12px", color: "var(--text-2)" }}>{t("rulesHelp")}</p>
          <div className="field">
            <label htmlFor="nx-rule-kind">{t("ruleCase")}</label>
            <select id="nx-rule-kind" value={props.ruleKind} onChange={(event) => props.onRuleKind(event.target.value as AlertRuleKind)}>
              <option value="sender">{t("ruleSender")}</option>
              <option value="case_type">{t("ruleCase")}</option>
              <option value="subject">{t("ruleSubject")}</option>
              <option value="concept">{t("ruleConcept")}</option>
            </select>
            <label htmlFor="nx-rule-value">{t("ruleValue")}</label>
            <input id="nx-rule-value" value={props.ruleValue} placeholder={t("rulePlaceholder")} onChange={(event) => props.onRuleValue(event.target.value)} />
            <button type="button" className="btn primary sm" onClick={props.onAddRule}>{t("ruleAdd")}</button>
          </div>
          {prefs.alertRules.length === 0 ? (
            <p style={{ padding: "0 20px 16px", color: "var(--text-3)" }}>{t("ruleEmpty")}</p>
          ) : (
            prefs.alertRules.map((rule) => (
              <div className="rule" key={rule.id}>
                <div>
                  <b>{ruleLabel(t, rule.kind)}</b>
                  <div className="d">{rule.value}</div>
                </div>
                <button type="button" className="btn sm" aria-label={t("ruleRemove")} onClick={() => props.onDeleteRule(rule.id)}>
                  {t("ruleRemove")}
                </button>
              </div>
            ))
          )}
        </section>
      ) : null}

      <div className="set-foot">
        <span><Keyboard className="i sm" />{t("keyboardNote")}</span>
        <span><Shield className="i sm" />{t("a11yNote")}</span>
      </div>
    </div>
  );
}

function Appearance({
  t,
  prefs,
  patch,
  onPreviewVoice,
  onReset,
  nextoHiddenLocally = false,
  onNextoHiddenLocally,
}: {
  nextoHiddenLocally?: boolean;
  onNextoHiddenLocally?: (hidden: boolean) => void;
  t: T;
  prefs: NucleoPrefs;
  patch: (partial: Partial<NucleoPrefs>) => void;
  onPreviewVoice: () => void;
  onReset: () => void;
}) {
  const installTexts = installTextsFrom(t);
  const scaleIndex = Math.max(0, SCALES.indexOf(prefs.fontScale));
  return (
    <>
      <div className="set-grid">
        <section className="card set-card" style={{ gridColumn: "1 / span 2" }} data-help-key="theme">
          <div className="card-h"><h3><Palette className="i" />{t("themeTitle")}</h3><span className="meta">{t("themeDefault")}: {t("themeNucleo")}</span></div>
          <div className="themes four" role="radiogroup" aria-label={t("themeTitle")}>
            {NUCLEO_THEMES.map((theme) => (
              <button
                key={theme}
                type="button"
                className={prefs.theme === theme ? "theme sel" : "theme"}
                role="radio"
                aria-checked={prefs.theme === theme}
                onClick={() => patch({ theme })}
              >
                <span className="nm">
                  <b>{t(THEME_COPY[theme].name)}</b>
                  <span>{t(THEME_COPY[theme].hint)}</span>
                </span>
                {prefs.theme === theme ? <span className="ck" aria-hidden><span>✓</span></span> : null}
              </button>
            ))}
          </div>
        </section>
        <aside className="card preview">
          <div className="lbl"><span>{t("captionsLive")}</span><span>{Math.round(prefs.fontScale * 100)}%</span></div>
          <article className="card dn lead">
            <div className="dn-top"><span className="urg u-med">{t("urgentMed")}</span></div>
            <h3>{t("voiceSample")}</h3>
          </article>
        </aside>
        <section className="card set-card">
          <div className="card-h"><h3><Eye className="i" />{t("reading")}</h3></div>
          <div className="set-row" data-help-key="text-size">
            <span className="ic"><Type className="i" /></span>
            <div>
              <div className="t">{t("textSize")}</div>
              <div className="d">{t("textSizeHelp")}</div>
            </div>
            <span className="valtag">{Math.round(prefs.fontScale * 100)}%</span>
          </div>
          <div className="slider" data-help-key="textSize">
            <span className="a1">A</span>
            <input
              aria-label={t("textSize")}
              type="range"
              min={0}
              max={3}
              step={1}
              value={scaleIndex}
              onChange={(event) => patch({ fontScale: SCALES[Number(event.target.value)] ?? 1 })}
            />
            <span className="a2">A</span>
          </div>
          <ToggleRow icon={<Contrast className="i" />} helpKey="contrast" title={t("contrast")} help={t("contrastHelp")} on={prefs.highContrast} t={t} onToggle={() => patch({ highContrast: !prefs.highContrast })} />
          <ToggleRow icon={<Pause className="i" />} helpKey="motion" title={t("motion")} help={t("motionHelp")} on={prefs.reducedMotion} t={t} onToggle={() => patch({ reducedMotion: !prefs.reducedMotion })} />
        </section>
        <section className="card set-card">
          <div className="card-h"><h3><Waves className="i" />{t("voiceTitle")}</h3></div>
          <ToggleRow icon={<Eye className="i" />} helpKey="accessibility" title={t("screenReader")} help={t("screenReaderHelp")} on={prefs.screenReader} t={t} onToggle={() => patch({ screenReader: !prefs.screenReader })} />
          <ToggleRow icon={<Volume2 className="i" />} helpKey="read-aloud" title={t("readAloud")} help={t("readAloudHelp")} on={prefs.readAloud} t={t} onToggle={() => patch({ readAloud: !prefs.readAloud })} />
          <div className="voice">
            <label className="select">
              {t("volume")}
              <select aria-label={t("voicePreview")} value={String(prefs.speechRate)} onChange={(event) => patch({ speechRate: Number(event.target.value) })}>
                <option value="0.8">0.8×</option>
                <option value="1">1.0×</option>
                <option value="1.2">1.2×</option>
              </select>
            </label>
            <button type="button" className="listen" onClick={onPreviewVoice}><Volume2 className="i" />{t("voicePreview")}</button>
          </div>
        </section>
        <section className="card set-card" style={{ gridColumn: "1 / span 2" }}>
          <div className="card-h"><h3><Bell className="i" />{t("alertsAudio")}</h3><span className="meta">{t("soundNote")}</span></div>
          <ToggleRow icon={<Bell className="i" />} helpKey="accessibility" title={t("visualAlerts")} help={t("visualHelp")} on={prefs.visualAlerts} t={t} onToggle={() => patch({ visualAlerts: !prefs.visualAlerts })} />
          <div className="subopts" style={{ padding: "0 20px 12px 68px" }}>
            <Opt on={prefs.badges} label={t("badges")} onClick={() => patch({ badges: !prefs.badges })} />
            <Opt on={prefs.flash} label={t("flash")} onClick={() => patch({ flash: !prefs.flash })} />
            <Opt on={prefs.vibrate} label={t("vibrateOpt")} onClick={() => patch({ vibrate: !prefs.vibrate })} />
          </div>
          <ToggleRow icon={<Captions className="i" />} helpKey="accessibility" title={t("captions")} help={t("captionsHelp")} on={prefs.captions} t={t} onToggle={() => patch({ captions: !prefs.captions })} />
          <div className="subopts" style={{ padding: "0 20px 12px 68px" }}>
            <Opt on={prefs.captions} label={t("subtitles")} onClick={() => patch({ captions: !prefs.captions })} />
            <Opt on={prefs.transcript} label={t("transcript")} onClick={() => patch({ transcript: !prefs.transcript })} />
          </div>
        </section>
        <section className="card set-card" data-help-key="guide">
          <div className="set-row">
            <span style={{ width: 64, height: 72, display: "block" }}>
              <Nexto pose="idle" label="Nexto" />
            </span>
            <div>
              <div className="t">{t("guideTitle")}</div>
              <div className="d">{t("guideHelp")}</div>
            </div>
            <Switch
              on={prefs.guide && !nextoHiddenLocally}
              label={t("guideTitle")}
              t={t}
              onToggle={() => {
                const visible = prefs.guide && !nextoHiddenLocally;
                if (visible) {
                  // Ocultar: solo en este dispositivo, sin escribir en el servidor.
                  if (onNextoHiddenLocally) onNextoHiddenLocally(true);
                  else patch({ guide: false });
                } else {
                  onNextoHiddenLocally?.(false);
                  if (!prefs.guide) patch({ guide: true });
                }
              }}
            />
          </div>
          {nextoHiddenLocally && prefs.guide ? (
            <p className="set-sync-note" role="status" style={{ padding: "0 20px 14px", marginTop: 0 }}>{t("guideHiddenLocal")}</p>
          ) : null}
        </section>
        <InstallSettingsRow texts={installTexts} />
      </div>
      <button type="button" className="btn sm" data-help-key="reset-prefs" onClick={onReset}><RotateCcw className="i" />{t("reset")}</button>
    </>
  );
}

function ToggleRow({
  icon,
  helpKey,
  title,
  help,
  on,
  onToggle,
  t,
}: {
  icon: ReactNode;
  helpKey?: string;
  title: string;
  help: string;
  on: boolean;
  onToggle: () => void;
  t: T;
}) {
  return (
    <div className="set-row" data-help-key={helpKey}>
      <span className="ic">{icon}</span>
      <div>
        <div className="t">{title}</div>
        <div className="d">{help}</div>
      </div>
      <Switch on={on} label={title} onToggle={onToggle} t={t} />
    </div>
  );
}

function Switch({ on, label, onToggle, t }: { on: boolean; label: string; onToggle: () => void; t: T }) {
  return (
    <span className="ctl">
      <span className={on ? "state on" : "state"}>{on ? t("yes") : t("no")}</span>
      <button type="button" className={on ? "switch on" : "switch"} role="switch" aria-checked={on} aria-label={label} onClick={onToggle} />
    </span>
  );
}

function Opt({ on, label, onClick }: { on: boolean; label: string; onClick: () => void }) {
  return (
    <button type="button" className={on ? "opt" : "opt off"} aria-pressed={on} onClick={onClick}>
      {label}
    </button>
  );
}

function tabLabel(t: T, tab: SettingsTab): string {
  const map: Record<SettingsTab, NxKey> = {
    account: "tabAccount",
    mail: "tabMail",
    notifications: "tabNotifications",
    appearance: "tabAppearance",
    privacy: "tabPrivacy",
    alerts: "tabAlerts",
  };
  return t(map[tab]);
}

function tabTitle(t: T, tab: SettingsTab): string {
  if (tab === "appearance") return t("settingsTitle");
  return tabLabel(t, tab);
}

function ruleLabel(t: T, kind: AlertRuleKind): string {
  if (kind === "sender") return t("ruleSender");
  if (kind === "case_type") return t("ruleCase");
  if (kind === "subject") return t("ruleSubject");
  return t("ruleConcept");
}
