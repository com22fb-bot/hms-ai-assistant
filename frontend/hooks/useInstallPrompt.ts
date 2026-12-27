"use client";

import { useCallback, useEffect, useState } from "react";

import { detectDevice } from "@/lib/nucleo/platform";
import {
  bannerEligible,
  installPlatform,
  type InstallPlatform,
  clearInstallDismissed,
  installMode,
  installStore,
  readInstallDismissed,
  PROMPT_WAIT_MS,
  detectInstalledElsewhere,
  isNativeAndroidApp,
  heuristicProbablyInstalled,
  isChromiumBrowser,
  startInstallCapture,
  writeInstallDismissed,
  type InstallMode,
} from "@/lib/nucleo/pwaInstall";

function safeStorage(): Storage | null {
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

export function useInstallPrompt() {
  const [mode, setMode] = useState<InstallMode>("manual");
  const [ready, setReady] = useState(false);
  const [dismissed, setDismissed] = useState(true);
  const [platform, setPlatform] = useState<InstallPlatform>("desktop");
  const [knownInstalled, setKnownInstalled] = useState(false);
  const [waited, setWaited] = useState(false);
  const [relatedChecked, setRelatedChecked] = useState(false);

  useEffect(() => {
    startInstallCapture(window);
    const media = window.matchMedia("(display-mode: standalone)");
    const recompute = () => {
      const device = detectDevice();
      setPlatform(installPlatform({ ios: device.ios, android: device.android }));
      const heuristic = heuristicProbablyInstalled({
        chromium: isChromiumBrowser(navigator.userAgent),
        ios: device.ios,
        hasPrompt: installStore.hasPrompt(),
        waited,
      });
      setMode(
        installMode({
          standalone: device.standalone || installStore.isInstalled() || isNativeAndroidApp(navigator.userAgent),
          knownInstalled: knownInstalled || heuristic,
          hasPrompt: installStore.hasPrompt(),
          ios: device.ios,
        }),
      );
    };
    const frame = window.requestAnimationFrame(() => {
      setDismissed(readInstallDismissed(safeStorage()));
      recompute();
      setReady(true);
    });
    const unsubscribe = installStore.subscribe(recompute);
    let cancelled = false;
    void detectInstalledElsewhere(window).then((installed) => {
      if (cancelled) return;
      if (installed) setKnownInstalled(true);
      setRelatedChecked(true);
    });
    const timer = window.setTimeout(() => setWaited(true), PROMPT_WAIT_MS);
    media.addEventListener?.("change", recompute);
    return () => {
      window.cancelAnimationFrame(frame);
      unsubscribe();
      media.removeEventListener?.("change", recompute);
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [knownInstalled, waited]);

  const install = useCallback(async () => {
    const outcome = await installStore.prompt();
    if (outcome === "accepted") {
      // El evento appinstalled actualiza el modo; por si el navegador no lo emite:
      installStore.markInstalled();
    }
    return outcome;
  }, []);

  const dismiss = useCallback(() => {
    writeInstallDismissed(safeStorage());
    setDismissed(true);
  }, []);

  const reset = useCallback(() => {
    clearInstallDismissed(safeStorage());
    setDismissed(false);
  }, []);

  return {
    mode,
    platform,
    ready,
    install,
    dismiss,
    reset,
    // Todavía no se sabe si ya está instalada (se espera el aviso del navegador o la consulta de apps relacionadas).
    checking: !knownInstalled && (!waited || !relatedChecked),
    showBanner: ready && !dismissed && bannerEligible(mode),
  };
}
