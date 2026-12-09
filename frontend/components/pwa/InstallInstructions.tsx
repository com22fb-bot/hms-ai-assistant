"use client";

import { Check, Download, Share } from "lucide-react";
import { useEffect, useRef } from "react";

import { useInstallPrompt } from "@/hooks/useInstallPrompt";
import type { InstallPlatform } from "@/lib/nucleo/pwaInstall";

export type InstallTexts = {
  title: string;
  help: string;
  installLabel: string;
  iosSteps: string;
  androidSteps: string;
  desktopSteps: string;
  installedText: string;
  note: string;
  closeLabel: string;
  howTo: string;
};

export function stepsFor(platform: InstallPlatform, t: InstallTexts): string {
  if (platform === "ios") return t.iosSteps;
  if (platform === "android") return t.androidSteps;
  return t.desktopSteps;
}

/** Texto que corresponde al estado actual. */
export function installStatusText(mode: string, platform: InstallPlatform, t: InstallTexts): string {
  if (mode === "installed") return t.installedText;
  if (mode === "prompt") return t.help;
  return stepsFor(platform, t);
}

/** Contenido común: ícono, título, texto según estado y botón si el navegador ofrece instalar. */
export function InstallBody({ texts }: { texts: InstallTexts }) {
  const { mode, platform, install } = useInstallPrompt();
  const icon = mode === "installed" ? <Check className="i" /> : platform === "ios" ? <Share className="i" /> : <Download className="i" />;
  return (
    <>
      <span className="ic" aria-hidden="true">{icon}</span>
      <div>
        <div className="t">{texts.title}</div>
        <div className="d" data-testid="pwa-install-text">{installStatusText(mode, platform, texts)}</div>
        {mode !== "installed" ? <div className="d pwa-install-note">{texts.note}</div> : null}
      </div>
      {mode === "prompt" ? (
        <button type="button" className="btn primary sm" data-testid="pwa-install-settings-button" onClick={() => void install()}>
          {texts.installLabel}
        </button>
      ) : null}
    </>
  );
}

/** Diálogo con las instrucciones (se abre desde ?instalar=1, el enlace de la landing o la pantalla de inicio de sesión). */
export function InstallDialog({ texts, onClose }: { texts: InstallTexts; onClose: () => void }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    ref.current?.focus();
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="pwa-dialog-wrap" onClick={onClose}>
      <div
        ref={ref}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-label={texts.title}
        className="pwa-dialog card"
        data-testid="pwa-install-dialog"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="set-row pwa-dialog-row">
          <InstallBody texts={texts} />
        </div>
        <div className="pwa-dialog-foot">
          <button type="button" className="btn sm" onClick={onClose} data-testid="pwa-install-dialog-close">
            {texts.closeLabel}
          </button>
        </div>
      </div>
    </div>
  );
}
