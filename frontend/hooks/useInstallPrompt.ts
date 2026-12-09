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

  useEffect(() => {
    startInstallCapture(window);
    const media = window.matchMedia("(display-mode: standalone)");
    const recompute = () => {
      const device = detectDevice();
      setPlatform(installPlatform({ ios: device.ios, android: device.android }));
      setMode(
        installMode({
          standalone: device.standalone || installStore.isInstalled(),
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
    media.addEventListener?.("change", recompute);
    return () => {
      window.cancelAnimationFrame(frame);
      unsubscribe();
      media.removeEventListener?.("change", recompute);
    };
  }, []);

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
    showBanner: ready && !dismissed && bannerEligible(mode),
  };
}
