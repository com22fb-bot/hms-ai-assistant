"use client";

import { useEffect } from "react";

/** DON-105: un solo aviso a la vez, sin tapar la descarga, Nexto ni la navegación. */
const NOTICE_SELECTOR = [
  ".nx .flash",
  ".nx .caption-bar",
  ".nx .sync-toast",
  ".nx-external-notice",
  ".dx-passkey-prompt",
  ".nx .pwa-banner",
  ".nx .preview-pill",
].join(",");

const CLOSE_SELECTOR = ".dx-notice-close, [data-dx-close], [data-testid='pwa-install-dismiss'], button.x[aria-label]";

type Entry = { order: number; elapsed: number; signature: string; leaving: boolean };

const lowPriority = (el: HTMLElement) => el.matches(".pwa-banner, .preview-pill");

function signatureOf(el: HTMLElement): string {
  if (el.matches(".dx-apple-sync")) {
    return [el.getAttribute("data-running") ?? "", el.getAttribute("role") ?? "", el.className].join("|");
  }
  return el.textContent ?? "";
}

function durationOf(el: HTMLElement): number {
  if (el.matches(".dx-passkey-prompt, .nx-reauth, .pwa-banner")) return 10000;
  if (el.querySelector("button:not(.dx-notice-close):not(.x)")) return 8000;
  return 6000;
}

function shown(el: Element | null): el is HTMLElement {
  if (!(el instanceof HTMLElement) || !el.isConnected) return false;
  const cs = getComputedStyle(el);
  if (cs.display === "none" || cs.visibility === "hidden") return false;
  const r = el.getBoundingClientRect();
  return r.width > 0 && r.height > 0;
}

function setStyle(el: HTMLElement, name: string, value: string) {
  if (el.style.getPropertyValue(name) !== value || el.style.getPropertyPriority(name) !== "important") {
    el.style.setProperty(name, value, "important");
  }
}

function setAttr(el: Element, name: string, value: string | null) {
  if (value === null) {
    if (el.hasAttribute(name)) el.removeAttribute(name);
  } else if (el.getAttribute(name) !== value) {
    el.setAttribute(name, value);
  }
}

export function FloatingStack() {
  useEffect(() => {
    const entries = new Map<HTMLElement, Entry>();
    const savedPadding = new Map<HTMLElement, { value: string; priority: string; original: number }>();
    let order = 0;
    let active: HTMLElement | null = null;
    let frame = 0;
    let lastTick = Date.now();
    let hovered: HTMLElement | null = null;
    let disposed = false;

    const probe = document.createElement("div");
    probe.setAttribute("aria-hidden", "true");
    probe.className = "dx-safe-probe";
    document.body.appendChild(probe);

    const all = (selector: string) => Array.from(document.querySelectorAll<HTMLElement>(selector));

    function schedule() {
      if (!frame && !disposed) frame = window.requestAnimationFrame(layout);
    }

    function dismiss(el: HTMLElement) {
      const button = el.querySelector<HTMLButtonElement>(CLOSE_SELECTOR);
      // La invitación de instalación y la vista previa solo se ocultan durante esta visita.
      if (button && !lowPriority(el)) button.click();
      setAttr(el, "data-dx-floating", "dismissed");
      setAttr(el, "aria-hidden", "true");
      const entry = entries.get(el);
      if (entry) entry.leaving = false;
      if (active === el) active = null;
      schedule();
    }

    function restorePadding(el: HTMLElement) {
      const saved = savedPadding.get(el);
      if (!saved) return;
      if (el.matches(".nx > .app > .main")) {
        setAttr(el.parentElement!, "data-dx-floating-layout", null);
        el.style.removeProperty("max-height");
        el.style.removeProperty("box-sizing");
      }
      if (saved.value) el.style.setProperty("padding-bottom", saved.value, saved.priority);
      else el.style.removeProperty("padding-bottom");
      savedPadding.delete(el);
    }

    function reserve(el: HTMLElement, top: number) {
      if (el.matches(".nx > .app > .main")) {
        setAttr(el.parentElement!, "data-dx-floating-layout", "true");
        const topEdge = Math.max(0, el.getBoundingClientRect().top);
        setStyle(el, "max-height", Math.max(0, Math.floor(window.innerHeight - topEdge)) + "px");
        setStyle(el, "box-sizing", "border-box");
      }
      let saved = savedPadding.get(el);
      if (!saved) {
        saved = {
          value: el.style.getPropertyValue("padding-bottom"),
          priority: el.style.getPropertyPriority("padding-bottom"),
          original: parseFloat(getComputedStyle(el).paddingBottom) || 0,
        };
        savedPadding.set(el, saved);
      }
      const r = el.getBoundingClientRect();
      const overlap = Math.max(0, Math.min(r.bottom, window.innerHeight) - top);
      const needed = Math.ceil(Math.max(saved.original, overlap > 0 ? overlap + 12 : 0));
      setStyle(el, "padding-bottom", needed + "px");
    }

    function layout() {
      frame = 0;
      if (disposed) return;
      const notices = all(NOTICE_SELECTOR);
      for (const el of Array.from(entries.keys())) {
        if (!el.isConnected || !notices.includes(el)) {
          entries.delete(el);
          if (active === el) active = null;
        }
      }

      const candidates: HTMLElement[] = [];
      for (const el of notices) {
        const signature = signatureOf(el);
        let entry = entries.get(el);
        if (!entry) {
          entry = { order: ++order, elapsed: 0, signature, leaving: false };
          entries.set(el, entry);
        } else if (entry.signature !== signature) {
          const dismissed = el.getAttribute("data-dx-floating") === "dismissed";
          entry.signature = signature;
          entry.elapsed = 0;
          entry.leaving = false;
          setAttr(el, "data-dx-leaving", null);
          if (dismissed) {
            entry.order = ++order;
            setAttr(el, "data-dx-floating", null);
            setAttr(el, "aria-hidden", null);
          }
        }
        if (el.getAttribute("data-dx-floating") === "dismissed") continue;

        // Conserva las reglas que ocultan avisos con el menú abierto o durante una descarga.
        const previous = el.getAttribute("data-dx-floating");
        if (previous === "queued") setAttr(el, "data-dx-floating", "checking");
        const hidden = getComputedStyle(el).display === "none";
        if (previous === "queued") setAttr(el, "data-dx-floating", "queued");
        if (!hidden) candidates.push(el);
      }

      candidates.sort((a, b) => {
        const pa = lowPriority(a) ? 1 : 0;
        const pb = lowPriority(b) ? 1 : 0;
        return pa - pb || entries.get(a)!.order - entries.get(b)!.order;
      });

      // El mismo texto mostrado como aviso y como subtítulo solo aparece una vez.
      if (!active || !candidates.includes(active)) {
        active = candidates[0] ?? null;
      } else if (lowPriority(active) && candidates.some((el) => !lowPriority(el))) {
        active = candidates[0] ?? null;
      }

      for (const el of notices) {
        if (el.getAttribute("data-dx-floating") === "dismissed") continue;
        if (el === active) {
          setAttr(el, "data-dx-floating", "active");
          setAttr(el, "aria-hidden", null);
        } else if (candidates.includes(el)) {
          setAttr(el, "data-dx-floating", "queued");
          setAttr(el, "aria-hidden", "true");
        } else {
          setAttr(el, "data-dx-floating", null);
          setAttr(el, "aria-hidden", null);
        }
        for (const text of Array.from(el.querySelectorAll<HTMLElement>(":scope > span, :scope > strong, .dx-apple-sync-body > span"))) {
          const full = text.textContent?.trim() ?? "";
          if (full && text.getAttribute("title") !== full) text.setAttribute("title", full);
        }
      }

      const vw = window.innerWidth;
      const vh = window.innerHeight;
      const pc = getComputedStyle(probe);
      const safe = {
        top: parseFloat(pc.paddingTop) || 0,
        right: parseFloat(pc.paddingRight) || 0,
        bottom: parseFloat(pc.paddingBottom) || 0,
        left: parseFloat(pc.paddingLeft) || 0,
      };
      const mobile = vw <= 960;
      const margin = mobile ? 12 : 16;
      const nav = all(".nx .tabbar, .app-mobile-nav").find(shown) ?? null;
      let base = Math.max(margin, safe.bottom + 8);
      if (nav) base = Math.max(base, vh - nav.getBoundingClientRect().top + 8);
      const sidebar = !mobile ? all(".nx .sidebar").find(shown) ?? null : null;
      const left = Math.max(safe.left, sidebar ? sidebar.getBoundingClientRect().right : 0) + margin;
      const right = safe.right + margin;

      let stackTop = vh - base;
      const placed: HTMLElement[] = [];
      const downloads = all(".hms-import-pill-group, .hms-import-status-panel:not(.is-minimized)");
      for (const el of downloads) {
        if (!shown(el)) continue;
        const bottom = placed.length ? vh - stackTop + 8 : base;
        setStyle(el, "top", "auto");
        setStyle(el, "bottom", Math.round(bottom) + "px");
        setStyle(el, "right", Math.round(right) + "px");
        if (el.matches(".hms-import-pill-group")) {
          setStyle(el, "left", "auto");
          setStyle(el, "max-width", Math.max(0, Math.round(vw - left - right)) + "px");
        } else {
          if (mobile) setStyle(el, "left", Math.round(left) + "px");
          // En horizontal, deja espacio arriba para un aviso compacto.
          const reserveNotice = active && shown(active) ? Math.min(active.getBoundingClientRect().height, 110) + 8 : 0;
          const contentSpace = vh <= 500 ? 56 : 0;
          setStyle(el, "max-height", Math.max(100, Math.round(vh - bottom - safe.top - 12 - reserveNotice - contentSpace)) + "px");
        }
        stackTop = Math.min(stackTop, el.getBoundingClientRect().top);
        placed.push(el);
        observe(el);
      }

      if (active && shown(active)) {
        const el = active;
        const offset = placed.length ? vh - stackTop + 8 : base;
        const available = Math.max(0, vw - left - right);
        const width = Math.min(mobile ? available : 520, available);
        setStyle(el, "top", "auto");
        setStyle(el, "bottom", Math.round(offset) + "px");
        setStyle(el, "left", Math.round(left + (available - width) / 2) + "px");
        setStyle(el, "right", "auto");
        setStyle(el, "width", Math.round(width) + "px");
        setStyle(el, "max-width", Math.round(width) + "px");
        setStyle(el, "transform", "none");
        setStyle(el, "max-height", Math.max(56, Math.round(vh - offset - safe.top - 8)) + "px");
        stackTop = Math.min(stackTop, el.getBoundingClientRect().top);
        placed.push(el);
        observe(el);
      }
      if (nav) observe(nav);

      // Nexto se aparta únicamente si coincide con la descarga, un aviso o la navegación.
      const assistants = all(".nx .bot-dock, .nx .nexto-restore");
      for (const el of assistants) {
        if (el.classList.contains("is-dragging")) {
          el.style.removeProperty("--dx-nexto-x");
          el.style.removeProperty("--dx-nexto-y");
          setAttr(el, "data-dx-nexto-shift", null);
          continue;
        }
        // Desplazamiento independiente: Nexto conserva su propio ajuste de posición.
        setAttr(el, "data-dx-nexto-shift", null);
        setAttr(el, "data-dx-floating-hidden", null);
        if (!shown(el)) continue;
        const rects = [el.getBoundingClientRect()];
        for (const child of Array.from(el.querySelectorAll<HTMLElement>(".bubble, .bot-hide"))) {
          if (shown(child)) rects.push(child.getBoundingClientRect());
        }
        const b = {
          left: Math.min(...rects.map((x) => x.left)),
          right: Math.max(...rects.map((x) => x.right)),
          top: Math.min(...rects.map((x) => x.top)),
          bottom: Math.max(...rects.map((x) => x.bottom)),
        };
        let dx = 0;
        let dy = 0;
        if (b.left < safe.left + 4) dx = safe.left + 4 - b.left;
        if (b.right > vw - safe.right - 4) dx = vw - safe.right - 4 - b.right;
        const bottomLimit = Math.min(nav ? nav.getBoundingClientRect().top : vh, vh - safe.bottom);
        if (b.bottom > bottomLimit - 4) {
          dy = bottomLimit - 8 - b.bottom;
        }
        if (b.top + dy < safe.top + 4 && dy === 0) dy = safe.top + 4 - b.top;
        if (b.right + dx > vw - safe.right - 4) dx = vw - safe.right - 4 - b.right;
        const hit = placed.some((p) => {
          const q = p.getBoundingClientRect();
          return Math.min(b.right + dx, q.right) - Math.max(b.left + dx, q.left) > 1 &&
            Math.min(b.bottom + dy, q.bottom) - Math.max(b.top + dy, q.top) > 1;
        });
        if (hit) dy = Math.min(dy, stackTop - 8 - b.bottom);
        if (dy < 0 && b.top + dy < safe.top + 4) setAttr(el, "data-dx-floating-hidden", "true");
        if (dx || dy) {
          el.style.setProperty("--dx-nexto-x", Math.round(dx) + "px");
          el.style.setProperty("--dx-nexto-y", Math.round(dy) + "px");
          setAttr(el, "data-dx-nexto-shift", "true");
        }
      }

      let reserveTop = stackTop;
      for (const el of assistants) {
        if (!shown(el)) continue;
        const r = el.getBoundingClientRect();
        if (r.top < reserveTop && r.bottom >= reserveTop - 24) reserveTop = r.top;
      }

      const reserved = new Set<HTMLElement>();
      if (placed.length > 0) {
        for (const main of all(".nx .main")) {
          if (main.matches(".main.is-reading")) continue;
          reserve(main, reserveTop);
          reserved.add(main);
          for (const child of Array.from(main.querySelectorAll<HTMLElement>("div, section, ul, ol, aside"))) {
            if (child.closest(".hms-import-backdrop, .hms-mail-detail, .dx-sheet, [role='dialog']")) continue;
            const cs = getComputedStyle(child);
            if ((cs.overflowY === "auto" || cs.overflowY === "scroll") && child.clientHeight > 80) {
              if (child.getBoundingClientRect().bottom > reserveTop &&
                  (savedPadding.has(child) || child.scrollHeight > child.clientHeight)) {
                reserve(child, reserveTop);
                reserved.add(child);
              }
            }
          }
        }
      }
      for (const el of Array.from(savedPadding.keys())) {
        if (!reserved.has(el)) restorePadding(el);
      }
    }

    const sizes = new WeakMap<Element, string>();
    const observed = new Set<Element>();
    const resize = new ResizeObserver((list) => {
      let changed = false;
      for (const item of list) {
        const key = Math.round(item.contentRect.width) + "x" + Math.round(item.contentRect.height);
        if (sizes.get(item.target) !== key) {
          sizes.set(item.target, key);
          changed = true;
        }
      }
      if (changed) schedule();
    });
    function observe(el: Element) {
      if (!observed.has(el)) {
        observed.add(el);
        resize.observe(el);
      }
      for (const old of Array.from(observed)) {
        if (!old.isConnected) {
          observed.delete(old);
          resize.unobserve(old);
        }
      }
    }

    // Coordinar los avisos nuevos antes de que el navegador los dibuje.
    const observer = new MutationObserver(() => {
      const fresh = all(NOTICE_SELECTOR).some((el) => !entries.has(el));
      const removed = Array.from(entries.keys()).some((el) => !el.isConnected);
      if (fresh || removed) {
        if (frame) window.cancelAnimationFrame(frame);
        layout();
      } else schedule();
    });
    window.addEventListener("donexto:floating-layout", schedule);
    observer.observe(document.body, {
      childList: true,
      subtree: true,
      characterData: true,
      attributes: true,
      attributeFilter: ["class", "hidden", "open", "aria-modal", "data-drawer", "data-nexto-blocked"],
    });

    const onPointerOver = (event: PointerEvent) => {
      if (event.pointerType !== "mouse") return;
      hovered = event.target instanceof Element ? event.target.closest<HTMLElement>(NOTICE_SELECTOR) : null;
    };
    const onPointerOut = (event: PointerEvent) => {
      if (!hovered) return;
      const next = event.relatedTarget;
      if (!(next instanceof Node) || !hovered.contains(next)) hovered = null;
    };
    document.addEventListener("pointerover", onPointerOver);
    document.addEventListener("pointerout", onPointerOut);
    window.addEventListener("resize", schedule);
    window.addEventListener("orientationchange", schedule);

    const timer = window.setInterval(() => {
      const now = Date.now();
      const delta = Math.min(1000, Math.max(0, now - lastTick));
      lastTick = now;
      if (!active || !active.isConnected) return;
      const el = active;
      const entry = entries.get(el);
      if (!entry || entry.leaving || document.hidden || !shown(el)) return;
      const focused = el.contains(document.activeElement) && Boolean(document.activeElement?.matches(":focus-visible"));
      if (hovered === el || focused) return;
      entry.elapsed += delta;
      if (entry.elapsed >= durationOf(el)) {
        entry.leaving = true;
        setAttr(el, "data-dx-leaving", "true");
        const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        window.setTimeout(() => {
          if (disposed) return;
          if (entries.get(el) === entry && entry.leaving) {
            dismiss(el);
            setAttr(el, "data-dx-leaving", null);
          }
        }, reduced ? 0 : 250);
      }
    }, 250);

    layout();
    return () => {
      disposed = true;
      observer.disconnect();
      resize.disconnect();
      window.clearInterval(timer);
      if (frame) window.cancelAnimationFrame(frame);
      document.removeEventListener("pointerover", onPointerOver);
      document.removeEventListener("pointerout", onPointerOut);
      window.removeEventListener("donexto:floating-layout", schedule);
    window.removeEventListener("resize", schedule);
      window.removeEventListener("orientationchange", schedule);
      for (const el of Array.from(savedPadding.keys())) restorePadding(el);
      probe.remove();
    };
  }, []);

  return null;
}
