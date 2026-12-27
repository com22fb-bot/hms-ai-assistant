"use client";

import { Download, Share, X } from "lucide-react";

import { useInstallPrompt } from "@/hooks/useInstallPrompt";
import { AndroidApkLink, installStatusText, type InstallTexts } from "@/components/pwa/InstallInstructions";

/** Aviso discreto y descartable (por dispositivo). Aparece siempre que la app no esté instalada, con botón o con instrucciones. */
export function InstallBanner({ texts, dismissLabel }: { texts: InstallTexts; dismissLabel: string }) {
  const { mode, platform, showBanner, install, dismiss, checking } = useInstallPrompt();
  const androidApk = platform === "android" && mode !== "installed";
  if (!showBanner || (checking && mode !== "prompt" && !androidApk)) return null;
  const title = texts.title;
  const installLabel = texts.installLabel;
  return (
    <aside className="pwa-banner" role="complementary" aria-label={title} data-testid="pwa-install-banner">
      <span className="pwa-banner-ic" aria-hidden="true">
        {platform === "ios" ? <Share className="i" /> : <Download className="i" />}
      </span>
      <div className="pwa-banner-tx">
        <strong>{title}</strong>
        <span>{installStatusText(mode, platform, texts)}</span>
      </div>
      {androidApk ? <AndroidApkLink texts={texts} testId="android-apk-banner-button" /> : null}
      {!androidApk && mode === "prompt" ? (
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
