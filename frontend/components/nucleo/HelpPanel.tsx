"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { ChevronRight, CircleHelp, Search, X } from "lucide-react";

import { HELP_ENTRIES, helpEntry, type HelpEntry, type HelpLang, type HelpTarget } from "@/lib/nucleo/helpKb";
import { INSTALL_CHOICES, suggestionsForScreen, type HelpRoute } from "@/lib/nucleo/helpRouter";
import { tr } from "@/lib/nucleo/dashboardV3";
import type { AskResult } from "@/lib/nucleo/commandCenter";
import type { LifeItem } from "@/lib/nucleo/lifeAreas";
import { cleanDisplayText } from "@/lib/nucleo/cleanText";
import { useModalClose } from "@/hooks/useModalClose";

export type HelpAnswerProps = {
  lang: HelpLang;
  route: HelpRoute;
  hits: AskResult | null;
  onGo: (target: HelpTarget) => void;
  onSelect: (id: string) => void;
  onSearchMail: (query: string) => void;
  onOpenItem: (item: LifeItem) => void;
  areaLabel: (item: LifeItem) => string;
};

function isInstall(entry: HelpEntry): boolean {
  return entry.id === "install" || entry.id.startsWith("install");
}

export function HelpAnswer(props: HelpAnswerProps) {
  const { lang, route } = props;
  const platformLabel: Record<string, string> = {
    android: "Android",
    ios: "iPhone / iPad",
    windows: "Windows",
    mac: "Mac",
    inapp: tr(lang, "WhatsApp u otra app", "WhatsApp or another app"),
  };
  const showMail = route.kind === "mail" || (route.kind === "unknown" && Boolean(props.hits?.hits.length));
  return (
    <div className="hp-answer" data-testid="help-answer" data-kind={route.kind}>
      {route.entries.map((entry, index) => {
        const copy = entry.copy[lang] ?? entry.copy.es;
        return (
          <article key={entry.id} className="help-card hp-card" data-testid={"help-" + entry.id}>
            {index === 0 ? (
              <>
                <b>{copy.title}</b>
                <p>{copy.body}</p>
                {copy.steps?.length ? <ol>{copy.steps.map((step) => <li key={step}>{step}</li>)}</ol> : null}
                {isInstall(entry) ? (
                  <div className="hp-chips" role="group" aria-label={tr(lang, "Ver instalación en otro dispositivo", "See installation on another device")}>
                    {INSTALL_CHOICES.map((choice) => (
                      <button key={choice.id} type="button" className={choice.id === entry.id ? "btn primary sm" : "btn sm"} aria-pressed={choice.id === entry.id} onClick={() => props.onSelect(choice.id)}>
                        {platformLabel[choice.platform]}
                      </button>
                    ))}
                  </div>
                ) : null}
                <button type="button" className="btn primary sm help-go" data-testid="help-go" onClick={() => props.onGo(entry.target)}>
                  {tr(lang, "Llévame ahí", "Take me there")}<ChevronRight className="i sm" aria-hidden />
                </button>
              </>
            ) : (
              <details>
                <summary>{copy.title}</summary>
                <p>{copy.body}</p>
                {copy.steps?.length ? <ol>{copy.steps.map((step) => <li key={step}>{step}</li>)}</ol> : null}
                <button type="button" className="btn sm help-go" onClick={() => props.onGo(entry.target)}>
                  {tr(lang, "Llévame ahí", "Take me there")}<ChevronRight className="i sm" aria-hidden />
                </button>
              </details>
            )}
          </article>
        );
      })}

      {route.kind === "unknown" ? (
        <p className="hp-note" role="status">{tr(lang, "No estoy seguro de haber entendido. Prueba con uno de estos temas o busca en tus correos.", "I’m not sure I understood. Try one of these topics or search your emails.")}</p>
      ) : null}

      {route.kind === "unknown" && route.suggestions.length ? (
        <div className="hp-chips">
          {route.suggestions.map((entry) => (
            <button key={entry.id} type="button" className="btn sm" onClick={() => props.onSelect(entry.id)}>{(entry.copy[lang] ?? entry.copy.es).title}</button>
          ))}
        </div>
      ) : null}

      {showMail && props.hits ? (
        <section className="results-cases" aria-label={tr(lang, "En tus correos", "In your emails")}>
          {props.hits.hits.length ? props.hits.hits.slice(0, 8).map((item) => (
            <button key={item.id} type="button" className="result" data-help-key="openCase" onClick={() => props.onOpenItem(item)}>
              <span>{cleanDisplayText(item.line || item.title, item.sender || "—")}</span>
              <small>{props.areaLabel(item)}{item.sender ? " · " + item.sender : ""}{item.amountRaw ? " · " + item.amountRaw : ""}</small>
            </button>
          )) : route.kind === "mail" ? (
            <p className="hp-note">{tr(lang, "No encontré coincidencias entre los correos cargados. Puedes buscar en todos tus correos guardados.", "No matches among the loaded emails. You can search all your saved emails.")}</p>
          ) : null}
        </section>
      ) : null}

      {route.kind === "mail" && !props.hits?.hits.length && route.suggestions.length ? (
        <div>
          <p className="hp-note">{tr(lang, "¿Buscabas ayuda sobre la app?", "Were you looking for help with the app?")}</p>
          <div className="hp-chips">
            {route.suggestions.map((entry) => (
              <button key={entry.id} type="button" className="btn sm" onClick={() => props.onSelect(entry.id)}>{(entry.copy[lang] ?? entry.copy.es).title}</button>
            ))}
          </div>
        </div>
      ) : null}

      {route.kind !== "help" ? (
        <button type="button" className="btn sm hp-search" data-testid="help-search-mail" onClick={() => props.onSearchMail(route.mailQuery || route.query)}>
          <Search className="i sm" aria-hidden />
          {route.kind === "mail"
            ? tr(lang, "Buscar en todos mis correos", "Search all my emails")
            : tr(lang, "Buscar también en mis correos", "Also search my emails")}
        </button>
      ) : null}
    </div>
  );
}

export function HelpPanel(props: {
  lang: HelpLang;
  view: string;
  settingsTab: string;
  route: HelpRoute | null;
  answer: (route: HelpRoute) => ReactNode;
  onAsk: (text: string) => void;
  onSelect: (id: string) => void;
  onClose: () => void;
  nextoVisible: boolean;
  onToggleNexto: () => void;
}) {
  const { lang } = props;
  const [text, setText] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const panelRef = useRef<HTMLElement>(null);
  // DON-93: Escape (aunque el foco esté fuera) y tocar fuera del panel lo cierran.
  useModalClose(props.onClose, { outsideRef: panelRef });
  useEffect(() => {
    const timer = window.setTimeout(() => input.current?.focus({ preventScroll: true }), 0);
    return () => window.clearTimeout(timer);
  }, []);
  const suggested = suggestionsForScreen(props.view, props.settingsTab)
    .map((id) => helpEntry(id))
    .filter((entry): entry is HelpEntry => Boolean(entry));
  const all = HELP_ENTRIES.filter((entry) => !entry.hoverOnly)
    .slice()
    .sort((a, b) => (a.copy[lang] ?? a.copy.es).title.localeCompare((b.copy[lang] ?? b.copy.es).title, lang));
  return (
    <section ref={panelRef} className="hp-panel card" role="dialog" aria-modal="false" aria-labelledby="hp-title" data-testid="help-panel" data-dx-outside=""
      onKeyDown={(event) => { if (event.key === "Escape") { event.stopPropagation(); props.onClose(); } }}>
      <header className="dx-modal-sticky-head">
        <h2 id="hp-title"><CircleHelp className="i" aria-hidden />{tr(lang, "Ayuda e instalación", "Help and installation")}</h2>
        <button type="button" className="x dx-modal-close" data-dx-close="" aria-label={tr(lang, "Cerrar ayuda", "Close help")} onClick={props.onClose}><X className="i sm" /></button>
      </header>
      <form className="hp-form" onSubmit={(event) => {
        event.preventDefault();
        if (!text.trim()) return;
        props.onAsk(text);
        setText("");
      }}>
        <input ref={input} type="text" value={text} onChange={(event) => setText(event.target.value)}
          aria-label={tr(lang, "Escribe tu pregunta", "Type your question")}
          placeholder={tr(lang, "¿En qué te ayudo? Por ejemplo: cómo instalo la app", "How can I help? For example: how do I install the app")} />
        <button type="submit" className="btn primary sm">{tr(lang, "Preguntar", "Ask")}</button>
      </form>
      <div className="hp-body" aria-live="polite">
        {props.route ? props.answer(props.route) : null}
        <div>
          <h3>{tr(lang, "Preguntas para esta pantalla", "Questions for this screen")}</h3>
          <div className="hp-chips">
            {suggested.map((entry) => (
              <button key={entry.id} type="button" className="btn sm" onClick={() => props.onSelect(entry.id)}>
                {(entry.copy[lang] ?? entry.copy.es).title}
              </button>
            ))}
          </div>
        </div>
        <details className="hp-all">
          <summary>{tr(lang, "Ver todos los temas de ayuda", "See all help topics")} ({all.length})</summary>
          <ul>
            {all.map((entry) => (
              <li key={entry.id}><button type="button" className="result" onClick={() => props.onSelect(entry.id)}>{(entry.copy[lang] ?? entry.copy.es).title}</button></li>
            ))}
          </ul>
        </details>
      </div>
      <footer>
        <label className="nx-switch">
          <button type="button" className={props.nextoVisible ? "switch on" : "switch"} role="switch" aria-checked={props.nextoVisible}
            aria-label={tr(lang, "Mostrar Nexto", "Show Nexto")} data-testid="help-nexto-switch" onClick={props.onToggleNexto} />
          {tr(lang, "Mostrar Nexto", "Show Nexto")}
        </label>
      </footer>
    </section>
  );
}
