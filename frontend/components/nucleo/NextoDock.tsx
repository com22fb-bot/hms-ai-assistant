"use client";

import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type PointerEvent as ReactPointerEvent,
  type ReactNode,
} from "react";

import {
  APPROACH_PX,
  NEXTO_POS_KEY,
  bubbleSide,
  distanceToRect,
  clampPosToBounds,
  dockCorrection,
  isDrag,
  nudge,
  parsePos,
  type DockPos,
  type DockSize,
} from "@/lib/nucleo/nextoDock";

type Props = {
  label: string;
  /** Short how-to (drag / arrows / Home), read by screen readers. */
  hint: string;
  bubble: ReactNode | null;
  robot: ReactNode;
  onActivate: () => void;
  /** Element under the robot after a drag or keyboard move (null = nothing to explain). */
  onExplain: (target: HTMLElement | null) => void;
  /** The pointer hovered or came close to the robot, or a drag started. */
  onApproach?: () => void;
  /** Watch pointer proximity (only while the guide is muted, to save work). */
  watchApproach?: boolean;
  /** Si se pasa, muestra una "×" para ocultar el robot en este dispositivo. */
  onHide?: () => void;
  hideLabel?: string;
};

const HELP_SELECTOR = "[data-help-key],[data-help]";

function viewport() {
  return { w: window.innerWidth, h: window.innerHeight };
}

/** Area that does not cover the desktop sidebar (account, sign out) or the mobile tab bar. */
function safeBounds() {
  const margin = 14;
  let left = margin;
  let bottom = window.innerHeight - margin;
  const mobile = window.innerWidth <= 960;
  if (!mobile) {
    const sidebar = document.querySelector<HTMLElement>(".nx .sidebar");
    const rect = sidebar?.getBoundingClientRect();
    if (rect && rect.width > 0) left = Math.max(left, rect.right + margin);
  } else {
    const tabbar = document.querySelector<HTMLElement>(".nx .tabbar");
    const rect = tabbar?.getBoundingClientRect();
    if (rect && rect.height > 0) bottom = Math.min(bottom, rect.top - margin);
  }
  return { left, top: margin, right: window.innerWidth - margin, bottom };
}

/** Nearest element with help under (x, y), ignoring the robot and its bubble. */
export function helpTargetAt(x: number, y: number, dock: HTMLElement | null): HTMLElement | null {
  if (typeof document === "undefined" || !document.elementsFromPoint) return null;
  for (const element of document.elementsFromPoint(x, y)) {
    if (dock && dock.contains(element)) continue;
    const hit = (element as HTMLElement).closest?.<HTMLElement>(HELP_SELECTOR) ?? null;
    if (hit && !(dock && dock.contains(hit))) return hit;
    if (element.classList?.contains("nx")) break;
  }
  return null;
}

/**
 * Nexto, draggable with mouse/touch (pointer events) and movable with the
 * arrow keys while focused. The position is remembered in localStorage and
 * kept inside the viewport. Only the robot and its bubble take pointer events.
 */
export function NextoDock({ label, hint, bubble, robot, onActivate, onExplain, onApproach, watchApproach, onHide, hideLabel }: Props) {
  const dockRef = useRef<HTMLDivElement>(null);
  const botRef = useRef<HTMLButtonElement>(null);
  const [placement, setPlacement] = useState<{ pos: DockPos; side: { h: "left" | "right"; v: "up" | "down" } } | null>(null);
  const pos = placement?.pos ?? null;
  const [dragging, setDragging] = useState(false);
  const drag = useRef<{ id: number; sx: number; sy: number; ox: number; oy: number; moved: boolean } | null>(null);
  const suppressClick = useRef(false);
  const keyTimer = useRef<number | null>(null);
  const liveTimer = useRef<number>(0);

  const size = useCallback((): DockSize => {
    const rect = botRef.current?.getBoundingClientRect();
    return { w: rect?.width || 96, h: rect?.height || 112 };
  }, []);

  /** Moves the robot (null = default corner) and picks the bubble side. */
  const setPos = useCallback((next: DockPos | null) => {
    if (!next) {
      setPlacement(null);
      return;
    }
    const box = size();
    const clamped = clampPosToBounds(next, box, safeBounds());
    setPlacement({ pos: clamped, side: bubbleSide(clamped, box, viewport()) });
  }, [size]);

  // Restore the saved position (client only) and keep it on screen on resize.
  const posRef = useRef<DockPos | null>(null);
  useEffect(() => {
    posRef.current = placement?.pos ?? null;
  }, [placement]);
  useEffect(() => {
    const frame = window.requestAnimationFrame(() => {
      let saved: DockPos | null = null;
      try {
        saved = parsePos(window.localStorage.getItem(NEXTO_POS_KEY));
      } catch {
        saved = null;
      }
      if (saved) setPos(saved);
    });
    function onResize() {
      if (posRef.current) setPos(posRef.current);
    }
    window.addEventListener("resize", onResize);
    return () => {
      window.cancelAnimationFrame(frame);
      window.removeEventListener("resize", onResize);
    };
  }, [setPos]);

  useEffect(() => () => {
    if (keyTimer.current !== null) window.clearTimeout(keyTimer.current);
  }, []);

  // "Approaching" the robot (within APPROACH_PX) counts like hovering it.
  const approachRef = useRef(onApproach);
  useEffect(() => {
    approachRef.current = onApproach;
  }, [onApproach]);
  useEffect(() => {
    if (!watchApproach) return;
    let last = 0;
    function onMove(event: PointerEvent) {
      if (event.pointerType && event.pointerType !== "mouse" && event.pointerType !== "pen") return;
      const now = Date.now();
      if (now - last < 120) return;
      last = now;
      const rect = botRef.current?.getBoundingClientRect();
      if (!rect || rect.width === 0) return;
      if (distanceToRect(event.clientX, event.clientY, rect) <= APPROACH_PX) approachRef.current?.();
    }
    window.addEventListener("pointermove", onMove, { passive: true });
    return () => window.removeEventListener("pointermove", onMove);
  }, [watchApproach]);

  // Keep the robot AND its bubble away from navigation, including saved positions.
  const correction = useRef<DockPos>({ x: 0, y: 0 });
  useEffect(() => {
    const dock = dockRef.current;
    if (!dock) return;
    let frame = 0;
    const adjust = () => {
      dock.style.translate = "";
      correction.current = { x: 0, y: 0 };
      if (window.getComputedStyle(dock).display === "none") return;
      const parts = Array.from(dock.querySelectorAll<HTMLElement>(":scope > .bot, :scope > .bubble, :scope > .bot-hide"))
        .map((el) => el.getBoundingClientRect())
        .filter((rect) => rect.width > 0 && rect.height > 0);
      if (parts.length === 0) return;
      const union = {
        left: Math.min(...parts.map((p) => p.left)),
        top: Math.min(...parts.map((p) => p.top)),
        right: Math.max(...parts.map((p) => p.right)),
        bottom: Math.max(...parts.map((p) => p.bottom)),
      };
      const next = dockCorrection(union, safeBounds());
      correction.current = next;
      if (next.x || next.y) dock.style.translate = next.x + "px " + next.y + "px";
      window.dispatchEvent(new Event("donexto:floating-layout"));
    };
    const schedule = () => {
      window.cancelAnimationFrame(frame);
      frame = window.requestAnimationFrame(adjust);
    };
    adjust();
    window.addEventListener("resize", schedule);
    const observer = typeof ResizeObserver !== "undefined" ? new ResizeObserver(schedule) : null;
    observer?.observe(dock);
    return () => {
      window.cancelAnimationFrame(frame);
      window.removeEventListener("resize", schedule);
      observer?.disconnect();
    };
  }, [bubble, placement]);

  const save = (next: DockPos | null) => {
    try {
      if (next) window.localStorage.setItem(NEXTO_POS_KEY, JSON.stringify(next));
      else window.localStorage.removeItem(NEXTO_POS_KEY);
    } catch {
      /* private mode: position just isn't remembered */
    }
  };

  const explainHere = (next: DockPos) => {
    const box = size();
    onExplain(helpTargetAt(next.x + box.w / 2, next.y + box.h / 2, dockRef.current));
  };

  function currentPos(): DockPos {
    if (pos) return { x: pos.x + correction.current.x, y: pos.y + correction.current.y };
    const rect = botRef.current?.getBoundingClientRect();
    return { x: rect?.left ?? window.innerWidth - 120, y: rect?.top ?? window.innerHeight - 140 };
  }

  function onPointerDown(event: ReactPointerEvent<HTMLButtonElement>) {
    if (event.button !== 0 && event.pointerType === "mouse") return;
    const start = currentPos();
    drag.current = { id: event.pointerId, sx: event.clientX, sy: event.clientY, ox: start.x, oy: start.y, moved: false };
    // Capture right away so fast drags keep reaching the robot.
    try {
      event.currentTarget.setPointerCapture(event.pointerId);
    } catch {
      /* capture is optional */
    }
  }

  function onPointerMove(event: ReactPointerEvent<HTMLButtonElement>) {
    const state = drag.current;
    if (!state || state.id !== event.pointerId) return;
    const dx = event.clientX - state.sx;
    const dy = event.clientY - state.sy;
    if (!state.moved) {
      if (!isDrag(dx, dy)) return;
      state.moved = true;
      setDragging(true);
      onApproach?.();
    }
    event.preventDefault();
    const next = clampPosToBounds({ x: state.ox + dx, y: state.oy + dy }, size(), safeBounds());
    setPos(next);
    // Live explanation while dragging, at most every 300 ms.
    const now = Date.now();
    if (now - liveTimer.current > 300) {
      liveTimer.current = now;
      explainHere(next);
    }
  }

  function endDrag(event: ReactPointerEvent<HTMLButtonElement>, cancelled: boolean) {
    const state = drag.current;
    if (!state || state.id !== event.pointerId) return;
    drag.current = null;
    if (!state.moved) return;
    setDragging(false);
    suppressClick.current = true;
    // Touch drags may not emit a click; never swallow the next real tap.
    window.setTimeout(() => {
      suppressClick.current = false;
    }, 250);
    const next = clampPosToBounds({ x: state.ox + event.clientX - state.sx, y: state.oy + event.clientY - state.sy }, size(), safeBounds());
    setPos(next);
    save(next);
    if (!cancelled) explainHere(next);
  }

  function onKeyDown(event: ReactKeyboardEvent<HTMLButtonElement>) {
    if (event.key === "Home") {
      event.preventDefault();
      setPos(null);
      save(null);
      return;
    }
    const moved = nudge(currentPos(), event.key, event.shiftKey);
    if (!moved) return;
    event.preventDefault();
    const next = clampPosToBounds(moved, size(), safeBounds());
    setPos(next);
    save(next);
    if (keyTimer.current !== null) window.clearTimeout(keyTimer.current);
    keyTimer.current = window.setTimeout(() => {
      keyTimer.current = null;
      explainHere(next);
    }, 350);
  }

  const side = placement?.side ?? null;
  const className = [
    "bot-dock",
    pos ? "is-placed" : "",
    dragging ? "is-dragging" : "",
    side ? `b-${side.h} b-${side.v}` : "",
  ].filter(Boolean).join(" ");

  return (
    <div ref={dockRef} className={className} style={pos ? { left: pos.x, top: pos.y, right: "auto", bottom: "auto" } : undefined}>
      {bubble}
      <button
        ref={botRef}
        type="button"
        className="bot"
        data-help-key="robot"
        aria-label={label}
        aria-describedby="nexto-drag-hint"
        title={hint}
        onPointerEnter={() => onApproach?.()}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={(event) => endDrag(event, false)}
        onPointerCancel={(event) => endDrag(event, true)}
        onKeyDown={onKeyDown}
        onClick={() => {
          if (suppressClick.current) {
            suppressClick.current = false;
            return;
          }
          onActivate();
        }}
      >
        {robot}
      </button>
      {onHide ? (
        <button
          type="button"
          className="bot-hide"
          aria-label={hideLabel}
          title={hideLabel}
          onPointerDown={(event) => event.stopPropagation()}
          onClick={(event) => {
            event.stopPropagation();
            onHide();
          }}
        >
          <svg viewBox="0 0 24 24" width="12" height="12" aria-hidden focusable="false"><path d="M6 6l12 12M18 6L6 18" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" /></svg>
        </button>
      ) : null}
      <span id="nexto-drag-hint" className="sr-only">{hint}</span>
    </div>
  );
}
