"use client";

import { useCallback, useEffect, useState } from "react";

import { InstallDialog } from "@/components/pwa/InstallInstructions";
import { installTextsFrom } from "@/components/pwa/installTexts";
import { useLanguage } from "@/lib/i18n/LanguageProvider";
import { nx, type NxKey } from "@/lib/nucleo/copy";
import { wantsInstallInstructions } from "@/lib/nucleo/pwaInstall";

/**
 * Enlace "Instalar la app" de la landing: https://app.donexto.com/?instalar=1
 * Abre las instrucciones de instalación en cualquier pantalla (inicio de sesión o app).
 */
export function InstallDeepLink() {
  const { language } = useLanguage();
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const frame = window.requestAnimationFrame(() => {
      if (wantsInstallInstructions(window.location.search, window.location.hash)) setOpen(true);
    });
    return () => window.cancelAnimationFrame(frame);
  }, []);
  const close = useCallback(() => {
    setOpen(false);
    try {
      const url = new URL(window.location.href);
      url.searchParams.delete("instalar");
      if (url.hash === "#instalar") url.hash = "";
      window.history.replaceState(window.history.state, "", url.pathname + url.search + url.hash);
    } catch {
      /* sin historial: solo se cierra */
    }
  }, []);
  if (!open) return null;
  const t = (key: NxKey) => nx(language, key);
  return <InstallDialog texts={installTextsFrom(t as never)} onClose={close} />;
}
