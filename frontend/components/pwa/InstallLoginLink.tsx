"use client";

import { Download } from "lucide-react";
import { useState } from "react";

import { InstallDialog } from "@/components/pwa/InstallInstructions";
import { installTextsFrom } from "@/components/pwa/installTexts";
import { useInstallPrompt } from "@/hooks/useInstallPrompt";
import { useLanguage } from "@/lib/i18n/LanguageProvider";
import { nx, type NxKey } from "@/lib/nucleo/copy";

/** Pantalla de inicio de sesión: enlace visible "Instalar la app" con instrucciones (siempre, salvo que ya esté instalada). */
export function InstallLoginLink() {
  const { language } = useLanguage();
  const t = (key: NxKey) => nx(language, key);
  const { mode, ready, install, checking } = useInstallPrompt();
  const [open, setOpen] = useState(false);
  if (!ready || mode === "installed" || (checking && mode !== "prompt")) return null;
  return (
    <>
      <button type="button" className="pwa-login-link" data-testid="pwa-install-login-link" onClick={() => {
          // Si el navegador ofrece instalar con un clic, se abre su aviso; si no, las instrucciones.
          if (mode === "prompt") void install();
          else setOpen(true);
        }}>
        <Download className="i sm" aria-hidden="true" /> {t("installHowTo")}
      </button>
      {open ? <InstallDialog texts={installTextsFrom(t as never)} onClose={() => setOpen(false)} /> : null}
    </>
  );
}
