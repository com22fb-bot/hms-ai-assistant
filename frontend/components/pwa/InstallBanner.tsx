"use client";

import { Download, Share, X } from "lucide-react";

import { useInstallPrompt } from "@/hooks/useInstallPrompt";

type Props = {
  title: string;
  text: string;
  installLabel: string;
  iosSteps: string;
  dismissLabel: string;
};

/** Aviso discreto y descartable (por dispositivo). Solo si hay algo concreto que hacer. */
export function InstallBanner({ title, text, installLabel, iosSteps, dismissLabel }: Props) {
  const { mode, showBanner, install, dismiss } = useInstallPrompt();
  if (!showBanner) return null;
  return (
    <aside className="pwa-banner" role="complementary" aria-label={title} data-testid="pwa-install-banner">
      <span className="pwa-banner-ic" aria-hidden="true">
        {mode === "ios" ? <Share className="i" /> : <Download className="i" />}
      </span>
      <div className="pwa-banner-tx">
        <strong>{title}</strong>
        <span>{mode === "ios" ? iosSteps : text}</span>
      </div>
      {mode === "prompt" ? (
        <button type="button" className="btn primary sm" onClick={() => void install()} data-testid="pwa-install-button">
          {installLabel}
        </button>
      ) : null}
      <button type="button" className="x" aria-label={dismissLabel} title={dismissLabel} onClick={dismiss} data-testid="pwa-install-dismiss">
        <X className="i sm" />
      </button>
    </aside>
  );
}
