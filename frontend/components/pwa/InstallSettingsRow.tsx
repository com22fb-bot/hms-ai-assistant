"use client";

import { InstallBody, type InstallTexts } from "@/components/pwa/InstallInstructions";

/** Configuración › Apariencia: SIEMPRE visible (aunque se haya descartado el aviso o el navegador no ofrezca instalar). */
export function InstallSettingsRow({ texts }: { texts: InstallTexts }) {
  return (
    <section className="card set-card" data-help-key="install" data-testid="pwa-install-settings" id="instalar">
      <div className="set-row">
        <InstallBody texts={texts} />
      </div>
    </section>
  );
}
