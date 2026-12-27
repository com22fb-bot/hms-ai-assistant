"use client";

/**
 * Cierre común de modales, tarjetas y overlays de Donexto (DON-93).
 *
 * - Escape cierra solo el modal de hasta arriba (pila global), aunque haya varios abiertos.
 * - Tocar fuera del cuadro (el fondo) cierra; tocar dentro no.
 * - Los paneles flotantes sin fondo (ayuda, aviso de huella) se cierran al tocar fuera de ellos.
 *
 * La prueba guardiana lib/nucleo/modalCloseGuard.test.ts exige que cada overlay use este hook.
 */
import { useEffect, useRef, type MouseEvent as ReactMouseEvent, type RefObject } from "react";

type Closer = () => void;

const escapeStack: Closer[] = [];
/** Paneles flotantes no bloqueantes (descarga): solo reaccionan si ningún modal está abierto. */
const passiveStack: Closer[] = [];
let listening = false;

function onEscape(event: KeyboardEvent) {
  if (event.key !== "Escape" || event.defaultPrevented || escapeStack.length === 0) return;
  const top = escapeStack[escapeStack.length - 1];
  // Solo el modal superior reacciona; los de abajo y los atajos globales no se enteran.
  event.preventDefault();
  event.stopPropagation();
  top();
}

function onEscapePassive(event: KeyboardEvent) {
  if (event.key !== "Escape" || event.defaultPrevented || escapeStack.length > 0 || passiveStack.length === 0) return;
  passiveStack[passiveStack.length - 1]();
}

function ensureListener() {
  if (listening || typeof window === "undefined") return;
  window.addEventListener("keydown", onEscape, true);
  window.addEventListener("keydown", onEscapePassive, false);
  listening = true;
}

/** Registra `onClose` en la pila de Escape mientras `enabled` sea verdadero. */
export function useEscapeClose(onClose: Closer, enabled = true, passive = false) {
  const closeRef = useRef(onClose);
  useEffect(() => {
    closeRef.current = onClose;
  }, [onClose]);
  useEffect(() => {
    if (!enabled) return;
    ensureListener();
    const stack = passive ? passiveStack : escapeStack;
    const closer: Closer = () => closeRef.current();
    stack.push(closer);
    return () => {
      const index = stack.lastIndexOf(closer);
      if (index >= 0) stack.splice(index, 1);
    };
  }, [enabled, passive]);
}

export type ModalCloseOptions = {
  /** false mientras el modal no está visible (montado pero oculto) o no se puede cerrar. */
  enabled?: boolean;
  /** false si tocar fuera no debe cerrar (p. ej. conexión de buzón obligatoria). */
  closeOnBackdrop?: boolean;
  /** Para paneles sin fondo: referencia al cuadro; tocar fuera de él lo cierra. */
  outsideRef?: RefObject<HTMLElement | null>;
};

export function useModalClose(onClose: Closer, options: ModalCloseOptions = {}) {
  const { enabled = true, closeOnBackdrop = true, outsideRef } = options;
  useEscapeClose(onClose, enabled);
  const closeRef = useRef(onClose);
  useEffect(() => {
    closeRef.current = onClose;
  }, [onClose]);

  useEffect(() => {
    if (!enabled || !closeOnBackdrop || !outsideRef) return;
    const onPointer = (event: PointerEvent) => {
      const node = outsideRef.current;
      const target = event.target as Node | null;
      if (!node || !target || node.contains(target)) return;
      // Botones que abren/cierran el mismo panel manejan su propio clic.
      if (target instanceof Element && target.closest("[data-dx-modal-toggle]")) return;
      closeRef.current();
    };
    document.addEventListener("pointerdown", onPointer);
    return () => document.removeEventListener("pointerdown", onPointer);
  }, [enabled, closeOnBackdrop, outsideRef]);

  /** Para el fondo del modal: cierra solo si el toque fue directamente sobre el fondo. */
  const onBackdropClick = (event: ReactMouseEvent<HTMLElement>) => {
    if (!enabled || !closeOnBackdrop) return;
    if (event.target === event.currentTarget) closeRef.current();
  };

  return {
    onBackdropClick,
    /** Se esparce en el fondo: `<div {...backdropProps} role="dialog" …>`. */
    backdropProps: { "data-dx-backdrop": "", onClick: onBackdropClick },
  };
}
