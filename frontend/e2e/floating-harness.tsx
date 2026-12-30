import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { NucleoApp, type MailSyncState } from "@/components/nucleo/NucleoApp";
import { ImportStatusPanel } from "@/components/ImportStatusPanel";
import { GuidedImportWizard } from "@/components/GuidedImportWizard";
import { FloatingStack } from "@/components/FloatingStack";
import { DismissibleNotice } from "@/components/FloatingNotice";
import { PasskeyEnrollPrompt } from "@/components/auth/PasskeyEnrollPrompt";
import { LanguageProvider } from "@/lib/i18n/LanguageProvider";

const noop = () => {};
const params = new URLSearchParams(location.search);

function Harness() {
  const [notice, setNotice] = useState<string | null>(null);
  const [reauth, setReauth] = useState(false);
  const [sync, setSync] = useState<MailSyncState>({ phase: "idle" });
  const [wizard, setWizard] = useState(false);
  const [passkey, setPasskey] = useState(false);

  useEffect(() => {
    (window as unknown as { floatingTest: unknown }).floatingTest = {
      notice: setNotice,
      reauth: setReauth,
      sync: setSync,
      wizard: setWizard,
      passkey: setPasskey,
    };
  }, []);

  return (
    <>
      {passkey ? <PasskeyEnrollPrompt userId="e2e-floating" /> : null}
      <NucleoApp
        userId="e2e-floating"
        email="usuario@correo.example"
        name="Creechihuahua"
        connected
        mailboxEmail="usuario@correo.example"
        provider="yahoo"
        syncing={false}
        yahooPending={false}
        gmailPending={false}
        showPlan={false}
        planBusy={false}
        planNotice={null}
        importPending={false}
        onSignOut={noop}
        onConnect={noop}
        onRefreshMail={noop}
        onOpenInbox={noop}
        onOpenImport={noop}
        onPlan={noop}
        mailSync={sync}
        onMailSyncDismiss={() => setSync({ phase: "idle" })}
        previewTheme={params.get("theme") === "light" ? "nucleo-claro" : undefined}
      />
      {notice ? (
        <DismissibleNotice resetKey={notice} onDismiss={() => setNotice(null)} testId="external-notice-close">
          <p className="nx-external-notice" role="status"><span>{notice}</span></p>
        </DismissibleNotice>
      ) : null}
      {reauth ? (
        <DismissibleNotice resetKey="reauth" testId="reauth-notice-close">
          <div className="nx-external-notice nx-reauth" role="alert">
            <strong>Vuelve a conectar tu correo para seguir recibiendo mensajes</strong>
            <span>La sesión de tu cuenta terminó. Tus correos descargados están a salvo.</span>
            <button type="button" className="nx-reauth-btn" onClick={() => setReauth(false)}>Reconectar</button>
          </div>
        </DismissibleNotice>
      ) : null}
      <ImportStatusPanel />
      {wizard ? (
        <GuidedImportWizard
          onClose={() => setWizard(false)}
          onComplete={noop}
          minimized
          onMinimize={noop}
          onRestore={noop}
        />
      ) : null}
      <FloatingStack />
    </>
  );
}

createRoot(document.getElementById("root")!).render(
  <LanguageProvider lockedLanguage="es"><Harness /></LanguageProvider>,
);
