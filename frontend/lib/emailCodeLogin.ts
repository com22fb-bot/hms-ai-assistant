/**
 * Entrar con un código de 6 dígitos enviado por correo.
 * Solo para cuentas que ya existen y ya tienen un buzón conectado:
 * /auth/login/resolve responde `email_code_available: true`.
 * Entrar a la app y conectar el buzón son pasos separados: este flujo no
 * pide la contraseña de app ni vuelve a conectar el buzón.
 */
import type { AppLanguage } from "./i18n/languages.ts";

export const EMAIL_CODE_LENGTH = 6;
export const EMAIL_CODE_RESEND_SECONDS = 60;

export const EMAIL_CODE_REQUEST_PATH = "/auth/login/code/request";
export const EMAIL_CODE_VERIFY_PATH = "/auth/login/code/verify";

export function offersEmailCode(payload: { email_code_available?: unknown } | null | undefined): boolean {
  return payload?.email_code_available === true;
}

/** Solo dígitos, máximo 6 (acepta pegar "123 456" o "123-456"). */
export function cleanEmailCode(raw: string): string {
  return (raw || "").replace(/\D/g, "").slice(0, EMAIL_CODE_LENGTH);
}

export function isCompleteEmailCode(raw: string): boolean {
  return cleanEmailCode(raw).length === EMAIL_CODE_LENGTH;
}

export type EmailCodeSession = { accessToken: string; refreshToken: string };

export type EmailCodeOutcome =
  | { kind: "session"; session: EmailCodeSession }
  | { kind: "error"; code: EmailCodeErrorKey };

export type EmailCodeErrorKey =
  | "bad_code"
  | "expired"
  | "too_many_attempts"
  | "rate_limited"
  | "login_code_unavailable"
  | "login_code_session_failed"
  | "network";

const ERROR_KEYS = new Set<EmailCodeErrorKey>([
  "bad_code",
  "expired",
  "too_many_attempts",
  "rate_limited",
  "login_code_unavailable",
  "login_code_session_failed",
  "network",
]);

export function emailCodeErrorKey(payload: unknown, status?: number): EmailCodeErrorKey {
  const detail = (payload as { detail?: { code?: unknown; status?: unknown } } | null)?.detail;
  const raw = typeof detail?.code === "string" ? detail.code : typeof detail?.status === "string" ? detail.status : "";
  if (ERROR_KEYS.has(raw as EmailCodeErrorKey)) {
    return raw as EmailCodeErrorKey;
  }
  if (status === 429) return "rate_limited";
  if (status === 503) return "login_code_unavailable";
  return "bad_code";
}

export function interpretVerifyResponse(ok: boolean, status: number, payload: unknown): EmailCodeOutcome {
  if (!ok) {
    return { kind: "error", code: emailCodeErrorKey(payload, status) };
  }
  const body = (payload || {}) as { access_token?: unknown; refresh_token?: unknown };
  const accessToken = typeof body.access_token === "string" ? body.access_token.trim() : "";
  const refreshToken = typeof body.refresh_token === "string" ? body.refresh_token.trim() : "";
  if (!accessToken || !refreshToken) {
    return { kind: "error", code: "login_code_session_failed" };
  }
  return { kind: "session", session: { accessToken, refreshToken } };
}

export type EmailCodeCopyKey =
  | "title"
  | "intro"
  | "send"
  | "sending"
  | "sent"
  | "codeLabel"
  | "codePlaceholder"
  | "enter"
  | "entering"
  | "resend"
  | "resendIn"
  | "useMailbox"
  | "changeEmail"
  | "privacy"
  | EmailCodeErrorKey;

const es: Record<EmailCodeCopyKey, string> = {
  title: "Entra con un código",
  intro: "Tu cuenta ya tiene el buzón conectado. Te mandamos un código de 6 dígitos a este correo para entrar, sin volver a conectar nada.",
  send: "Enviarme un código",
  sending: "Enviando…",
  sent: "Si este correo tiene una cuenta Donexto con buzón conectado, te enviamos un código de 6 dígitos. Revisa tu bandeja de entrada y la de spam.",
  codeLabel: "Código de 6 dígitos",
  codePlaceholder: "123456",
  enter: "Entrar",
  entering: "Entrando…",
  resend: "Enviar otro código",
  resendIn: "Puedes pedir otro en {s} s",
  useMailbox: "Conectar el buzón otra vez",
  changeEmail: "Usar otro correo",
  privacy: "El código vale 10 minutos y sirve una sola vez. No cambia ni reconecta tu buzón.",
  bad_code: "El código no es correcto o ya caducó. Revísalo o pide uno nuevo.",
  expired: "El código no es correcto o ya caducó. Revísalo o pide uno nuevo.",
  too_many_attempts: "Demasiados intentos con este código. Pide un código nuevo.",
  rate_limited: "Ya pediste varios códigos. Espera unos minutos y vuelve a intentarlo.",
  login_code_unavailable: "Entrar con código no está disponible ahora. Usa «Conectar el buzón otra vez».",
  login_code_session_failed: "El código es correcto, pero no se pudo abrir Donexto. Pide un código nuevo.",
  network: "No hay conexión. Revisa tu internet e inténtalo de nuevo.",
};

const en: Record<EmailCodeCopyKey, string> = {
  title: "Sign in with a code",
  intro: "Your account already has its mailbox connected. We'll email a 6-digit code to this address so you can sign in without connecting anything again.",
  send: "Email me a code",
  sending: "Sending…",
  sent: "If this email has a Donexto account with a connected mailbox, we sent a 6-digit code. Check your inbox and spam folder.",
  codeLabel: "6-digit code",
  codePlaceholder: "123456",
  enter: "Sign in",
  entering: "Signing in…",
  resend: "Send another code",
  resendIn: "You can request another in {s} s",
  useMailbox: "Connect the mailbox again",
  changeEmail: "Use another email",
  privacy: "The code is valid for 10 minutes and works once. It does not change or reconnect your mailbox.",
  bad_code: "The code is wrong or has expired. Check it or request a new one.",
  expired: "The code is wrong or has expired. Check it or request a new one.",
  too_many_attempts: "Too many attempts with this code. Request a new one.",
  rate_limited: "You already requested several codes. Wait a few minutes and try again.",
  login_code_unavailable: "Code sign-in is not available right now. Use “Connect the mailbox again”.",
  login_code_session_failed: "The code is right, but Donexto could not open. Request a new code.",
  network: "No connection. Check your internet and try again.",
};

const fr: Record<EmailCodeCopyKey, string> = {
  title: "Connexion avec un code",
  intro: "Votre compte a déjà sa boîte connectée. Nous envoyons un code à 6 chiffres à cette adresse pour vous connecter sans rien reconnecter.",
  send: "M'envoyer un code",
  sending: "Envoi…",
  sent: "Si cet e-mail a un compte Donexto avec une boîte connectée, nous avons envoyé un code à 6 chiffres. Vérifiez votre boîte de réception et les spams.",
  codeLabel: "Code à 6 chiffres",
  codePlaceholder: "123456",
  enter: "Se connecter",
  entering: "Connexion…",
  resend: "Envoyer un autre code",
  resendIn: "Nouveau code possible dans {s} s",
  useMailbox: "Reconnecter la boîte",
  changeEmail: "Utiliser un autre e-mail",
  privacy: "Le code est valable 10 minutes et ne sert qu'une fois. Il ne modifie ni ne reconnecte votre boîte.",
  bad_code: "Le code est incorrect ou a expiré. Vérifiez-le ou demandez-en un nouveau.",
  expired: "Le code est incorrect ou a expiré. Vérifiez-le ou demandez-en un nouveau.",
  too_many_attempts: "Trop d'essais avec ce code. Demandez-en un nouveau.",
  rate_limited: "Vous avez déjà demandé plusieurs codes. Attendez quelques minutes.",
  login_code_unavailable: "La connexion par code n'est pas disponible. Utilisez « Reconnecter la boîte ».",
  login_code_session_failed: "Le code est correct, mais Donexto n'a pas pu s'ouvrir. Demandez un nouveau code.",
  network: "Pas de connexion. Vérifiez Internet et réessayez.",
};

const it: Record<EmailCodeCopyKey, string> = {
  title: "Entra con un codice",
  intro: "Il tuo account ha già la casella collegata. Inviamo un codice di 6 cifre a questo indirizzo per entrare senza ricollegare nulla.",
  send: "Inviami un codice",
  sending: "Invio…",
  sent: "Se questa email ha un account Donexto con casella collegata, abbiamo inviato un codice di 6 cifre. Controlla posta in arrivo e spam.",
  codeLabel: "Codice di 6 cifre",
  codePlaceholder: "123456",
  enter: "Entra",
  entering: "Accesso…",
  resend: "Invia un altro codice",
  resendIn: "Puoi chiederne un altro tra {s} s",
  useMailbox: "Ricollega la casella",
  changeEmail: "Usa un'altra email",
  privacy: "Il codice vale 10 minuti e si usa una volta. Non modifica né ricollega la tua casella.",
  bad_code: "Il codice è errato o scaduto. Controllalo o chiedine uno nuovo.",
  expired: "Il codice è errato o scaduto. Controllalo o chiedine uno nuovo.",
  too_many_attempts: "Troppi tentativi con questo codice. Chiedine uno nuovo.",
  rate_limited: "Hai già chiesto diversi codici. Attendi qualche minuto.",
  login_code_unavailable: "L'accesso con codice non è disponibile ora. Usa «Ricollega la casella».",
  login_code_session_failed: "Il codice è giusto, ma Donexto non si è aperto. Chiedi un nuovo codice.",
  network: "Nessuna connessione. Controlla internet e riprova.",
};

const pt: Record<EmailCodeCopyKey, string> = {
  title: "Entre com um código",
  intro: "Sua conta já tem a caixa conectada. Enviamos um código de 6 dígitos para este e-mail para você entrar sem conectar nada de novo.",
  send: "Enviar um código",
  sending: "Enviando…",
  sent: "Se este e-mail tem uma conta Donexto com caixa conectada, enviamos um código de 6 dígitos. Veja a caixa de entrada e o spam.",
  codeLabel: "Código de 6 dígitos",
  codePlaceholder: "123456",
  enter: "Entrar",
  entering: "Entrando…",
  resend: "Enviar outro código",
  resendIn: "Você pode pedir outro em {s} s",
  useMailbox: "Conectar a caixa de novo",
  changeEmail: "Usar outro e-mail",
  privacy: "O código vale 10 minutos e funciona uma vez. Não altera nem reconecta sua caixa.",
  bad_code: "O código está errado ou expirou. Confira ou peça um novo.",
  expired: "O código está errado ou expirou. Confira ou peça um novo.",
  too_many_attempts: "Muitas tentativas com este código. Peça um novo.",
  rate_limited: "Você já pediu vários códigos. Espere alguns minutos.",
  login_code_unavailable: "Entrar com código não está disponível agora. Use “Conectar a caixa de novo”.",
  login_code_session_failed: "O código está certo, mas o Donexto não abriu. Peça um novo código.",
  network: "Sem conexão. Verifique a internet e tente de novo.",
};

const COPY: Record<AppLanguage, Record<EmailCodeCopyKey, string>> = { es, en, fr, it, pt };

export function emailCodeText(language: AppLanguage, key: EmailCodeCopyKey, vars?: Record<string, string | number>): string {
  let text = (COPY[language] || es)[key] || es[key];
  for (const [name, value] of Object.entries(vars || {})) {
    text = text.replace(`{${name}}`, String(value));
  }
  return text;
}
