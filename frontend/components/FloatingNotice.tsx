"use client";

import { cloneElement, useState, type ReactElement, type ReactNode } from "react";
import { X } from "lucide-react";

import { useOptionalLanguage } from "@/lib/i18n/LanguageProvider";

const CLOSE: Record<string, string> = { es: "Cerrar", en: "Close", fr: "Fermer", it: "Chiudi", pt: "Fechar" };

/** X común de 44×44 para avisos; no detiene descargas ni cambia preferencias. */
export function NoticeCloseButton({ onClose, label, testId }: { onClose: () => void; label?: string; testId?: string }) {
  const language = useOptionalLanguage()?.language ?? "es";
  const text = label ?? CLOSE[language] ?? CLOSE.es;
  return (
    <button
      type="button"
      className="dx-modal-close dx-notice-close"
      data-dx-close=""
      data-testid={testId}
      aria-label={text}
      title={text}
      onPointerDown={(event) => event.stopPropagation()}
      onClick={(event) => {
        event.stopPropagation();
        onClose();
      }}
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          event.stopPropagation();
          onClose();
        }
      }}
    >
      <X size={20} aria-hidden />
    </button>
  );
}

type NoticeElement = ReactElement<{ children?: ReactNode; className?: string }>;

/**
 * Agrega una X al aviso sin cambiar su elemento raíz. Se oculta solo en esta
 * pantalla; vuelve a aparecer si cambia resetKey (un aviso distinto).
 */
export function DismissibleNotice({
  children,
  resetKey = "",
  label,
  testId,
  onDismiss,
}: {
  children: NoticeElement;
  resetKey?: string;
  label?: string;
  testId?: string;
  onDismiss?: () => void;
}) {
  const [dismissed, setDismissed] = useState<string | null>(null);
  const [previous, setPrevious] = useState(resetKey);
  if (previous !== resetKey) {
    setPrevious(resetKey);
    setDismissed(null);
  }
  if (dismissed !== null && dismissed === resetKey) return null;
  return cloneElement(
    children,
    { className: `${children.props.className ?? ""} dx-dismissible`.trim() },
    children.props.children,
    <NoticeCloseButton
      key="dx-notice-close"
      label={label}
      testId={testId}
      onClose={() => {
        setDismissed(resetKey);
        onDismiss?.();
      }}
    />,
  );
}
