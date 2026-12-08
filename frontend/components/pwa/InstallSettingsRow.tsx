"use client";

import { Check, Download, Share } from "lucide-react";

import { useInstallPrompt } from "@/hooks/useInstallPrompt";

type Props = {
  title: string;
  help: string;
  installLabel: string;
  iosSteps: string;
  manualHelp: string;
  installedText: string;
};

/** Configuración › Apariencia: siempre disponible (aunque se haya descartado el aviso). */
export function InstallSettingsRow({ title, help, installLabel, iosSteps, manualHelp, installedText }: Props) {
  const { mode, ready, install } = useInstallPrompt();
  if (!ready) return null;
  return (
    <section className="card set-card" data-help-key="install" data-testid="pwa-install-settings">
      <div className="set-row">
        <span className="ic">
          {mode === "installed" ? <Check className="i" /> : mode === "ios" ? <Share className="i" /> : <Download className="i" />}
        </span>
        <div>
          <div className="t">{title}</div>
          <div className="d">
            {mode === "installed" ? installedText : mode === "ios" ? iosSteps : mode === "prompt" ? help : manualHelp}
          </div>
        </div>
        {mode === "prompt" ? (
          <button
            type="button"
            className="btn primary sm"
            data-testid="pwa-install-settings-button"
            onClick={() => void install()}
          >
            {installLabel}
          </button>
        ) : null}
      </div>
    </section>
  );
}
