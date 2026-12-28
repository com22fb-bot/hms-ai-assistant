"use client";

import { useCallback, useEffect, useState } from "react";

import { buildApiUrl } from "@/lib/apiBase";
import { hmsFetch } from "@/lib/hmsApi";
import {
  icloudErrorCode,
  icloudErrorMessage,
  icloudFailureText,
} from "@/lib/i18n/icloudConnect";
import { aolFailureText, aolText } from "@/lib/i18n/aolConnect";
import {
  noticeErrorCode,
  noticeErrorMessage,
  yahooFailureText,
} from "@/lib/i18n/mailboxNotices";
import { readRememberedLoginLanguage } from "@/lib/i18n/languages";
import { gmailImapFailureText } from "@/lib/i18n/gmailImapConnect";

import type { GoogleConnectionStatus } from "@/types/mail";

const API_BASE_URL = buildApiUrl("");

async function parseStatus(
  response: Response,
): Promise<GoogleConnectionStatus> {
  const raw = await response.text();
  let payload: unknown = null;

  if (raw) {
    try {
      payload = JSON.parse(raw);
    } catch {
      payload = null;
    }
  }

  if (!response.ok) {
    if (response.status === 502) {
      throw new Error(
        "No fue posible comunicar con el backend. Verifica el puerto 8000.",
      );
    }

    throw new Error(
      `No fue posible consultar el buzón. Código ${response.status}.`,
    );
  }

  if (!payload || typeof payload !== "object") {
    throw new Error(
      "El backend devolvió un estado de correo no válido.",
    );
  }

  return payload as GoogleConnectionStatus;
}

function detailMessage(payload: {
  detail?: { message?: string } | string;
}): string | undefined {
  const detail = payload.detail;
  if (typeof detail === "string") return detail;
  return detail?.message;
}

export function useGoogleStatus() {
  const [connection, setConnection] =
    useState<GoogleConnectionStatus | null>(null);
  const [loadingConnection, setLoadingConnection] = useState(true);
  const [connectionError, setConnectionError] =
    useState<string | null>(null);
  const [connectingYahoo, setConnectingYahoo] = useState(false);
  const [connectingMicrosoft, setConnectingMicrosoft] = useState(false);
  const [connectingIcloud, setConnectingIcloud] = useState(false);

  const loadGoogleStatus = useCallback(async () => {
    setLoadingConnection(true);
    setConnectionError(null);

    try {
      const response = await hmsFetch(
        `${API_BASE_URL}auth/google/status`,
        { cache: "no-store" },
      );

      setConnection(await parseStatus(response));
    } catch (requestError) {
      setConnection(null);
      setConnectionError(
        requestError instanceof Error
          ? requestError.message
          : "No fue posible consultar el buzón.",
      );
    } finally {
      setLoadingConnection(false);
    }
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void loadGoogleStatus();
    }, 0);

    return () => window.clearTimeout(timer);
  }, [loadGoogleStatus]);

  const startGoogleConnection = useCallback(async () => {
    setConnectionError(null);

    const response = await hmsFetch(
      `${API_BASE_URL}/auth/google/start`,
      {
        method: "POST",
        cache: "no-store",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          return_to: window.location.origin,
        }),
      },
    );

    let payload: {
      authorization_url?: string;
      detail?: { message?: string; status?: string } | string;
    } = {};

    try {
      payload = (await response.json()) as typeof payload;
    } catch {
      throw new Error(
        `No fue posible leer la respuesta de Google OAuth (HTTP ${response.status}).`,
      );
    }

    if (!response.ok || !payload.authorization_url) {
      const detail =
        typeof payload.detail === "string"
          ? payload.detail
          : payload.detail?.message;
      throw new Error(
        detail ??
          "No fue posible iniciar la conexión segura con Gmail. " +
            "Si Google dice access_denied, publica la app OAuth " +
            "en estado En producción (Google Cloud) y usa el nombre Donexto.",
      );
    }

    window.location.assign(payload.authorization_url);
  }, []);

  const startYahooConnection = useCallback(async (options?: {
    intent?: "login" | "signup" | "mailbox";
    loginHint?: string;
  }) => {
    setConnectingYahoo(true);
    setConnectionError(null);

    try {
      const hint = options?.loginHint?.trim().toLowerCase();
      const response = await fetch(`${API_BASE_URL}/auth/yahoo/login`, {
        method: "POST",
        cache: "no-store",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          return_to: window.location.origin,
          intent: options?.intent ?? "login",
          ...(hint ? { login_hint: hint } : {}),
        }),
      });

      let payload: {
        authorization_url?: string;
        detail?: { message?: string } | string;
      } = {};

      try {
        payload = (await response.json()) as typeof payload;
      } catch {
        throw new Error(
          `No fue posible abrir Yahoo (HTTP ${response.status}).`,
        );
      }

      if (!response.ok || !payload.authorization_url) {
        const detail =
          typeof payload.detail === "string"
            ? payload.detail
            : payload.detail?.message;
        throw new Error(
          detail ?? "No fue posible abrir el inicio de sesión de Yahoo.",
        );
      }

      window.location.assign(payload.authorization_url);
    } finally {
      setConnectingYahoo(false);
    }
  }, []);

  const startMicrosoftConnection = useCallback(async (options?: {
    intent?: "login" | "signup" | "mailbox";
    loginHint?: string;
  }) => {
    setConnectingMicrosoft(true);
    setConnectionError(null);

    try {
      const hint = options?.loginHint?.trim().toLowerCase();
      const response = await fetch(`${API_BASE_URL}/auth/microsoft/login`, {
        method: "POST",
        cache: "no-store",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          return_to: window.location.origin,
          intent: options?.intent ?? "login",
          ...(hint ? { login_hint: hint } : {}),
        }),
      });

      let payload: {
        authorization_url?: string;
        detail?: { message?: string } | string;
      } = {};

      try {
        payload = (await response.json()) as typeof payload;
      } catch {
        throw new Error(
          `No fue posible abrir Microsoft (HTTP ${response.status}).`,
        );
      }

      if (!response.ok || !payload.authorization_url) {
        const detail =
          typeof payload.detail === "string"
            ? payload.detail
            : payload.detail?.message;
        throw new Error(
          detail ?? "No fue posible abrir el inicio de sesión de Microsoft.",
        );
      }

      window.location.assign(payload.authorization_url);
    } finally {
      setConnectingMicrosoft(false);
    }
  }, []);

  const connectIcloud = useCallback(async (email: string, appPassword: string) => {
    setConnectingIcloud(true);
    setConnectionError(null);
    try {
      const response = await hmsFetch(`${API_BASE_URL}/auth/icloud/connect`, {
        method: "POST",
        cache: "no-store",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          email,
          app_password: appPassword,
        }),
      });
      let payload: unknown = {};
      try {
        payload = await response.json();
      } catch {
        payload = {};
      }
      if (!response.ok) {
        const code = icloudErrorCode(payload);
        const fallback =
          icloudErrorMessage(payload) || detailMessage(payload as { detail?: { message?: string } | string }) || "iCloud";
        const message = icloudFailureText(
          readRememberedLoginLanguage() || "es",
          code,
          fallback,
        );
        const error = new Error(message) as Error & { code?: string };
        error.code = code;
        throw error;
      }
      await loadGoogleStatus();
    } finally {
      setConnectingIcloud(false);
    }
  }, [loadGoogleStatus]);

  const [connectingGmailImap, setConnectingGmailImap] = useState(false);
  const connectGmailImap = useCallback(async (email: string, appPassword: string) => {
    setConnectingGmailImap(true);
    setConnectionError(null);
    try {
      const response = await hmsFetch(`${API_BASE_URL}/auth/gmail-imap/connect`, {
        method: "POST",
        cache: "no-store",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, app_password: appPassword }),
      });
      let payload: unknown = {};
      try {
        payload = await response.json();
      } catch {
        payload = {};
      }
      if (!response.ok) {
        const code = icloudErrorCode(payload);
        const error = new Error(
          gmailImapFailureText(readRememberedLoginLanguage() || "es", code),
        ) as Error & { code?: string };
        error.code = code;
        throw error;
      }
      await loadGoogleStatus();
    } finally {
      setConnectingGmailImap(false);
    }
  }, [loadGoogleStatus]);

  const [connectingAol, setConnectingAol] = useState(false);
  const connectAol = useCallback(async (email: string, appPassword: string) => {
    setConnectingAol(true);
    setConnectionError(null);
    try {
      const response = await hmsFetch(`${API_BASE_URL}/auth/aol/connect`, {
        method: "POST",
        cache: "no-store",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, app_password: appPassword }),
      });
      let payload: unknown = {};
      try {
        payload = await response.json();
      } catch {
        payload = {};
      }
      if (!response.ok) {
        const code = icloudErrorCode(payload);
        const fallback =
          icloudErrorMessage(payload) || detailMessage(payload as { detail?: { message?: string } | string }) || aolText("es", "imap_failed");
        const message = aolFailureText(
          readRememberedLoginLanguage() || "es",
          code,
          fallback,
        );
        const error = new Error(message) as Error & { code?: string };
        error.code = code;
        throw error;
      }
      await loadGoogleStatus();
    } finally {
      setConnectingAol(false);
    }
  }, [loadGoogleStatus]);

  const [connectingYahooImap, setConnectingYahooImap] = useState(false);
  const connectYahooImap = useCallback(async (email: string, appPassword: string) => {
    setConnectingYahooImap(true);
    setConnectionError(null);
    try {
      const response = await hmsFetch(`${API_BASE_URL}/auth/yahoo/imap/connect`, {
        method: "POST",
        cache: "no-store",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          email,
          app_password: appPassword,
        }),
      });
      let payload: unknown = {};
      try {
        payload = await response.json();
      } catch {
        payload = {};
      }
      if (!response.ok) {
        const code = noticeErrorCode(payload);
        const fallback = noticeErrorMessage(payload) || "Yahoo";
        const message = yahooFailureText(
          readRememberedLoginLanguage() || "es",
          code,
          fallback,
        );
        const error = new Error(message) as Error & { code?: string };
        error.code = code;
        throw error;
      }
      await loadGoogleStatus();
    } finally {
      setConnectingYahooImap(false);
    }
  }, [loadGoogleStatus]);

  return {
    connection,
    loadingConnection,
    connectionError,
    connectingYahoo,
    connectingMicrosoft,
    connectingIcloud,
    connectingYahooImap,
    connectingGmailImap,
    connectingAol,
    loadGoogleStatus,
    startGoogleConnection,
    startYahooConnection,
    startMicrosoftConnection,
    connectIcloud,
    connectYahooImap,
    connectGmailImap,
    connectAol,
  };
}
