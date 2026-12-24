"use client";

// 9.15 Plan B sin contraseñas de app: tarjeta de reenvío inbound en Configuración › Correo.
// Usa exclusivamente clases y variables CSS del tema existente (themeGuard en verde).
import { useEffect, useState } from "react";
import { Check, Copy, Mail } from "lucide-react";

import { hmsJson } from "@/lib/hmsApi";
import {
  INBOUND_FORWARD_PATH,
  paqueteFCopy,
  type InboundForwardConfig,
} from "@/lib/nucleo/paqueteF";

export function InboundForwardCard(props: { language: string }) {
  const copy = paqueteFCopy(props.language);
  const [cfg, setCfg] = useState<InboundForwardConfig | null>(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    let alive = true;
    hmsJson<InboundForwardConfig>(INBOUND_FORWARD_PATH, { cache: "no-store" })
      .then((data) => {
        if (alive && data?.address) setCfg(data);
      })
      .catch(() => {
        // Si no hay sesión o el endpoint no está disponible, se oculta sin error.
      });
    return () => {
      alive = false;
    };
  }, []);

  if (!cfg) return null;

  const onCopy = async () => {
    try {
      await navigator.clipboard.writeText(cfg.address);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  };

  return (
    <section className="card set-card" data-help-key="inbound-forward-915">
      <div className="set-row">
        <span className="ic"><Mail className="i" /></span>
        <div>
          <div className="t">{copy.inboundTitle}</div>
          <div className="d">{copy.inboundDesc}</div>
        </div>
        <span className="meta">
          {cfg.enabled ? copy.inboundEnabledBadge : copy.inboundDisabledBadge}
        </span>
      </div>
      <div className="field" style={{ paddingTop: 0 }}>
        <label htmlFor="nx-inbound-addr">{copy.inboundAddressLabel}</label>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
          <input
            id="nx-inbound-addr"
            readOnly
            value={cfg.address}
            style={{ flex: "1 1 240px" }}
          />
          <button type="button" className="btn sm" onClick={() => void onCopy()}>
            {copied ? <Check className="i sm" aria-hidden /> : <Copy className="i sm" aria-hidden />}
            {copied ? copy.inboundCopied : copy.inboundCopy}
          </button>
        </div>
        <p style={{ margin: "8px 0 0", fontSize: 13, color: "var(--text-3)" }}>
          {copy.inboundOnlyNew}
        </p>
      </div>
      {cfg.instructions.length > 0 ? (
        <div style={{ padding: "0 20px 16px", display: "grid", gap: 8 }}>
          {cfg.instructions.map((item) => (
            <div key={item.provider} style={{ fontSize: 13, color: "var(--text-2)" }}>
              <strong>{item.title}:</strong> {item.steps}
            </div>
          ))}
        </div>
      ) : null}
    </section>
  );
}
