import { useState } from "react";
import { createRoot } from "react-dom/client";
import { GuidedImportWizard } from "@/components/GuidedImportWizard";
import { ImportStatusPanel } from "@/components/ImportStatusPanel";
import { LanguageProvider } from "@/lib/i18n/LanguageProvider";

const params = new URLSearchParams(window.location.search);

function Harness() {
  const [open, setOpen] = useState(params.get("panel") !== "1");
  return (
    <LanguageProvider>
      {params.get("devices") === "1" ? (
        <div className="nx" data-theme="nucleo">
          <style>{'@media (min-width: 961px) { [data-testid="e2e-sidebar"] { position: fixed; inset: 0 auto 0 0; width: 232px; height: 100vh; } }'}</style>
          <div className="app">
            <aside className="sidebar" data-testid="e2e-sidebar">Donexto</aside>
            <main className="main" />
          </div>
          <nav className="tabbar" data-testid="e2e-tabbar" aria-label="Menú">Inicio</nav>
        </div>
      ) : null}
      <ImportStatusPanel />
      {open ? <GuidedImportWizard onClose={() => setOpen(false)} onComplete={() => setOpen(false)} /> : <p data-testid="wizard-closed">cerrado</p>}
    </LanguageProvider>
  );
}

createRoot(document.getElementById("root")!).render(<Harness />);
