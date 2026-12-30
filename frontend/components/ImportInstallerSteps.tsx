"use client";

import { Check, LoaderCircle } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { useLanguage } from "@/lib/i18n/LanguageProvider";
import {
  formatEta,
  installerLang,
  installerView,
  INSTALLER_TEXT,
  NOTICES,
  stableEtaSeconds,
  STEP_COPY,
  type InstallerStatus,
  type RateSample,
} from "@/lib/importInstallerSteps";
import "./import-installer.css";

const NOTICE_ROTATE_MS = 9000;

export function ImportInstallerSteps({ status }: { status: InstallerStatus }) {
  const { language } = useLanguage();
  const lang = installerLang(language);
  const view = installerView(status);
  const [tick, setTick] = useState(0);
  const samples = useRef<RateSample[]>([]);

  useEffect(() => {
    const id = window.setInterval(() => setTick((v) => v + 1), NOTICE_ROTATE_MS);
    return () => window.clearInterval(id);
  }, []);

  const processed = view.downloaded;
  useEffect(() => {
    const list = samples.current;
    if (!list.length || list[list.length - 1].processed !== processed) {
      list.push({ at: Date.now(), processed });
      if (list.length > 6) list.shift();
    }
  }, [processed]);

  const t = INSTALLER_TEXT[lang];
  const notices = NOTICES[lang][view.current];
  const notice = notices[tick % notices.length];
  const eta = view.current === "download" ? stableEtaSeconds(samples.current, view.expected) : null;
  const errors = Number(status?.progress?.download_errors ?? 0);

  return (
    <div className="dx-installer" data-testid="import-installer">
      <ol className="dx-installer-steps" aria-label={t.stepsLabel} aria-live="polite">
        {view.steps.map(({ id, state }) => {
          const copy = STEP_COPY[lang][id];
          return (
            <li key={id} className={"dx-installer-step is-" + state} aria-current={state === "current" ? "step" : undefined} data-step={id} data-state={state}>
              <span className="dx-installer-marker" aria-hidden>
                {state === "done" ? <Check size={14} /> : state === "current" && !view.paused ? <LoaderCircle className="app-spin" size={14} /> : null}
              </span>
              <span className="dx-installer-copy">
                <strong>{copy.title}</strong>
                <small>{copy.detail}</small>
                {state === "current" && id === "download" ? (
                  <small className="dx-installer-count" data-testid="import-installer-count">
                    {view.downloaded.toLocaleString()} {t.of} {view.expected ? view.expected.toLocaleString() : "…"}
                    {" · "}{view.percent}%
                    {eta != null ? " · " + t.eta.replace("{t}", formatEta(eta, lang)) : ""}
                  </small>
                ) : null}
              </span>
            </li>
          );
        })}
      </ol>
      {view.paused ? <p className="dx-installer-note">{t.paused}</p> : null}
      {!view.paused && errors > 0 && view.current === "download" ? <p className="dx-installer-note">{t.retrying}</p> : null}
      {view.current !== "done" ? (
        <p className="dx-installer-notice" aria-live="polite" data-testid="import-installer-notice">{notice}</p>
      ) : null}
    </div>
  );
}
