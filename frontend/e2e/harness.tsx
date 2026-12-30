import { useState } from "react";
import { createRoot } from "react-dom/client";
import { GuidedImportWizard } from "@/components/GuidedImportWizard";
import { ImportStatusPanel } from "@/components/ImportStatusPanel";
import { LanguageProvider } from "@/lib/i18n/LanguageProvider";

function Harness() {
  const [open, setOpen] = useState(true);
  return (
    <LanguageProvider>
      <ImportStatusPanel />
      {open ? <GuidedImportWizard onClose={() => setOpen(false)} onComplete={() => setOpen(false)} /> : <p data-testid="wizard-closed">cerrado</p>}
    </LanguageProvider>
  );
}

createRoot(document.getElementById("root")!).render(<Harness />);
