"use client";

import { Check, Download, Share } from "lucide-react";
import { useEffect, useRef } from "react";

import { useInstallPrompt } from "@/hooks/useInstallPrompt";
import { ANDROID_APK_URL, type InstallPlatform } from "@/lib/nucleo/pwaInstall";
import { useModalClose } from "@/hooks/useModalClose";
import { ModalCloseButton } from "@/components/ModalCloseButton";

export type InstallTexts = {
  title: string;
  help: string;
  installLabel: string;
  iosSteps: string;
  /** Android: descarga directa del APK nativo (Android y Huawei). */
  androidSteps: string;
  androidDownload: string;
  desktopSteps: string;
  installedText: string;
  /** "Ya instalada" con indicación de dónde abrirla (escritorio / Android). */
  installedDesktop: string;
  installedMobile: string;
  closeLabel: string;
  checking: string;
  howTo: string;
};

export function stepsFor(platform: InstallPlatform, t: InstallTexts): string {
  if (platform === "ios") return t.iosSteps;
  if (platform === "android") return t.androidSteps;
  return t.desktopSteps;
}

/** Texto que corresponde al estado actual. */
export function installStatusText(mode: string, platform: InstallPlatform, t: InstallTexts): string {
  if (mode === "installed") {
    if (platform === "desktop") return t.installedDesktop;
    if (platform === "android") return t.installedMobile;
    return t.installedText;
  }
  // Android: siempre el APK nativo, aunque el navegador ofrezca instalar la versión web.
  if (platform === "android") return t.androidSteps;
  if (mode === "prompt") return t.help;
  return stepsFor(platform, t);
}

/** Botón de descarga directa del APK nativo de Android. Usa las clases de botón existentes. */
export function AndroidApkLink({ texts, testId, small = true }: { texts: InstallTexts; testId: string; small?: boolean }) {
  return (
    <a
      className={small ? "btn primary sm" : "btn primary"}
      href={ANDROID_APK_URL}
      download="donexto-android.apk"
      data-testid={testId}
    >
      <Download className="i sm" aria-hidden="true" /> {texts.androidDownload}
    </a>
  );
}

/** Contenido común: ícono, título, texto según estado y botón de instalar o de descarga del APK. */
export function InstallBody({ texts }: { texts: InstallTexts }) {
  const { mode, platform, install, checking } = useInstallPrompt();
  const installed = mode === "installed";
  const androidApk = platform === "android" && !installed;
  const pending = checking && !installed && mode !== "prompt" && !androidApk;
  const icon = installed ? <Check className="i" /> : platform === "ios" ? <Share className="i" /> : <Download className="i" />;
  return (
    <>
      <span className="ic" aria-hidden="true">{icon}</span>
      <div>
        <div className="t">{texts.title}</div>
        <div className="d" data-testid="pwa-install-text">{pending ? texts.checking : installStatusText(mode, platform, texts)}</div>
      </div>
      {androidApk && !pending ? <AndroidApkLink texts={texts} testId="android-apk-settings-button" /> : null}
      {!androidApk && mode === "prompt" ? (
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
    ref.current?.focus();
  }, []);
  const { backdropProps } = useModalClose(onClose);
  return (
    <div className="pwa-dialog-wrap" {...backdropProps}>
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
        <ModalCloseButton onClose={onClose} label={texts.closeLabel} />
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
