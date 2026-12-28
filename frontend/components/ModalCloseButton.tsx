"use client";

import { X } from "lucide-react";
import type { CSSProperties } from "react";

/**
 * Botón «X» común de cierre (DON-93). Siempre arriba y visible al hacer scroll
 * (sticky), con área táctil de 44×44 px. Estilos en app/modal-close.css.
 */
export function ModalCloseButton({
  onClose,
  label,
  className = "",
  disabled = false,
  testId,
  style,
}: {
  onClose: () => void;
  label: string;
  className?: string;
  disabled?: boolean;
  testId?: string;
  style?: CSSProperties;
}) {
  return (
    <button
      type="button"
      className={`dx-modal-close ${className}`.trim()}
      data-dx-close=""
      data-testid={testId}
      aria-label={label}
      title={label}
      disabled={disabled}
      onClick={onClose}
      style={style}
    >
      <X size={22} aria-hidden />
    </button>
  );
}
