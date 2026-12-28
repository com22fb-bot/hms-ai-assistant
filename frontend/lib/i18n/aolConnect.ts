import type { AppLanguage } from "@/lib/i18n/languages";

export type AolCopyKey =
  | "title"
  | "intro"
  | "openAol"
  | "openHint"
  | "step1"
  | "step2"
  | "step3"
  | "step4"
  | "emailLabel"
  | "passwordLabel"
  | "passwordPlaceholder"
  | "submit"
  | "submitting"
  | "back"
  | "privacy"
  | "showPassword"
  | "hidePassword"
  | "wrong_password"
  | "app_password_required"
  | "invalid_address"
  | "network"
  | "email_mismatch"
  | "imap_failed"
  | "rate_limited"
  | "aol_credentials_missing";

const es: Record<AolCopyKey, string> = {
  title: "Conecta AOL Mail",
  intro: "Donexto lee solo este correo, en solo lectura.",
  openAol: "Abrir AOL para generar la contraseña de aplicación",
  openHint:
    "Tras iniciar sesión: Seguridad de la cuenta → Generar contraseña de aplicación → escribe Donexto, genera, cópiala y pégala aquí.",
  step1: "Abre login.aol.com/account/security e inicia sesión en tu cuenta de AOL.",
  step2: "Busca «Generar contraseña de aplicación» (Generate app password).",
  step3:
    "Escribe el nombre Donexto, genera la contraseña y cópiala. No es la contraseña normal de tu cuenta AOL.",
  step4:
    "Pégala aquí junto con tu correo completo de AOL Mail (@aol.com, @aim.com, @verizon.net, @netscape.net y otros dominios de AOL).",
  emailLabel: "Correo de AOL Mail",
  passwordLabel: "Contraseña de aplicación",
  passwordPlaceholder: "xxxx xxxx xxxx xxxx",
  submit: "Conectar AOL Mail",
  submitting: "Conectando AOL Mail…",
  back: "Cambiar correo",
  privacy:
    "Donexto solo lee este correo. No lo marca como leído, no lo mueve ni lo borra. Si algún día quieres quitarle el acceso a Donexto, puedes revocar la contraseña de aplicación en login.aol.com/account/security.",
  showPassword: "Mostrar",
  hidePassword: "Ocultar",
  wrong_password:
    "AOL no aceptó esa contraseña de aplicación. Revísala o genera otra en login.aol.com/account/security.",
  app_password_required:
    "AOL no acepta la contraseña normal de tu cuenta. Usa una contraseña de aplicación generada en login.aol.com/account/security.",
  invalid_address:
    "Usa el correo completo de AOL Mail: @aol.com, @aim.com, @verizon.net, @netscape.net, @netscape.com, @cs.com, @compuserve.com, @aol.co.uk o @aol.ca.",
  network: "AOL no respondió. Revisa la red e inténtalo de nuevo.",
  email_mismatch:
    "Donexto solo lee el correo de esta cuenta. Usa el mismo correo de AOL con el que entraste.",
  imap_failed: "No fue posible conectar AOL Mail. Inténtalo de nuevo.",
  rate_limited: "Demasiados intentos seguidos. Espera un momento.",
  aol_credentials_missing:
    "Vuelve a conectar AOL Mail. Donexto ya no tiene la contraseña de aplicación.",
};

const en: Record<AolCopyKey, string> = {
  title: "Connect AOL Mail",
  intro: "Donexto reads only this mailbox, and only to look.",
  openAol: "Open AOL to create the app password",
  openHint:
    "After you sign in: Account Security → Generate app password → type Donexto, generate it, copy it, and paste it here.",
  step1: "Open login.aol.com/account/security and sign in to your AOL account.",
  step2: "Find “Generate app password”.",
  step3:
    "Type the name Donexto, generate the password, and copy it. It is not your normal AOL account password.",
  step4:
    "Paste it here together with your full AOL Mail address (@aol.com, @aim.com, @verizon.net, @netscape.net and other AOL domains).",
  emailLabel: "AOL Mail address",
  passwordLabel: "App password",
  passwordPlaceholder: "xxxx xxxx xxxx xxxx",
  submit: "Connect AOL Mail",
  submitting: "Connecting AOL Mail…",
  back: "Change email",
  privacy:
    "Donexto only reads this mailbox. It does not mark it as read, move it, or delete it. If you ever want to remove Donexto's access, you can revoke the app password at login.aol.com/account/security.",
  showPassword: "Show",
  hidePassword: "Hide",
  wrong_password:
    "AOL did not accept that app password. Check it or create another one at login.aol.com/account/security.",
  app_password_required:
    "AOL does not accept your normal account password. Use an app password created at login.aol.com/account/security.",
  invalid_address:
    "Use your full AOL Mail address: @aol.com, @aim.com, @verizon.net, @netscape.net, @netscape.com, @cs.com, @compuserve.com, @aol.co.uk or @aol.ca.",
  network: "AOL did not respond. Check your connection and try again.",
  email_mismatch:
    "Donexto only reads this account's mailbox. Use the same AOL address you signed in with.",
  imap_failed: "Could not connect AOL Mail. Please try again.",
  rate_limited: "Too many attempts in a row. Wait a moment.",
  aol_credentials_missing:
    "Reconnect AOL Mail. Donexto no longer has the app password.",
};

const fr: Record<AolCopyKey, string> = {
  title: "Connecter AOL Mail",
  intro: "Donexto lit uniquement cette boîte, en lecture seule.",
  openAol: "Ouvrir AOL pour créer le mot de passe d’application",
  openHint:
    "Après connexion : Sécurité du compte → Générer un mot de passe d’application → écrivez Donexto, générez-le, copiez-le et collez-le ici.",
  step1: "Ouvrez login.aol.com/account/security et connectez-vous à votre compte AOL.",
  step2: "Cherchez « Générer un mot de passe d’application » (Generate app password).",
  step3:
    "Écrivez le nom Donexto, générez le mot de passe et copiez-le. Ce n’est pas le mot de passe habituel de votre compte AOL.",
  step4:
    "Collez-le ici avec votre adresse AOL Mail complète (@aol.com, @aim.com, @verizon.net, @netscape.net et autres domaines AOL).",
  emailLabel: "Adresse AOL Mail",
  passwordLabel: "Mot de passe d’application",
  passwordPlaceholder: "xxxx xxxx xxxx xxxx",
  submit: "Connecter AOL Mail",
  submitting: "Connexion à AOL Mail…",
  back: "Changer d’adresse",
  privacy:
    "Donexto lit seulement cette boîte. Il ne la marque pas comme lue, ne la déplace pas et ne la supprime pas. Si vous voulez un jour retirer l’accès de Donexto, vous pouvez révoquer le mot de passe d’application sur login.aol.com/account/security.",
  showPassword: "Afficher",
  hidePassword: "Masquer",
  wrong_password:
    "AOL n’a pas accepté ce mot de passe d’application. Vérifiez-le ou créez-en un autre sur login.aol.com/account/security.",
  app_password_required:
    "AOL n’accepte pas le mot de passe habituel de votre compte. Utilisez un mot de passe d’application créé sur login.aol.com/account/security.",
  invalid_address:
    "Utilisez votre adresse AOL Mail complète : @aol.com, @aim.com, @verizon.net, @netscape.net, @netscape.com, @cs.com, @compuserve.com, @aol.co.uk ou @aol.ca.",
  network: "AOL n’a pas répondu. Vérifiez la connexion et réessayez.",
  email_mismatch:
    "Donexto lit seulement la boîte de ce compte. Utilisez la même adresse AOL que celle de votre connexion.",
  imap_failed: "Impossible de connecter AOL Mail. Réessayez.",
  rate_limited: "Trop de tentatives d’affilée. Patientez un instant.",
  aol_credentials_missing:
    "Reconnectez AOL Mail. Donexto n’a plus le mot de passe d’application.",
};

const it: Record<AolCopyKey, string> = {
  title: "Collega AOL Mail",
  intro: "Donexto legge solo questa casella, in sola lettura.",
  openAol: "Apri AOL per creare la password per app",
  openHint:
    "Dopo l’accesso: Sicurezza dell’account → Genera password per app → scrivi Donexto, generala, copiala e incollala qui.",
  step1: "Apri login.aol.com/account/security e accedi al tuo account AOL.",
  step2: "Cerca «Genera password per app» (Generate app password).",
  step3:
    "Scrivi il nome Donexto, genera la password e copiala. Non è la password normale del tuo account AOL.",
  step4:
    "Incollala qui insieme al tuo indirizzo AOL Mail completo (@aol.com, @aim.com, @verizon.net, @netscape.net e altri domini AOL).",
  emailLabel: "Indirizzo AOL Mail",
  passwordLabel: "Password per app",
  passwordPlaceholder: "xxxx xxxx xxxx xxxx",
  submit: "Collega AOL Mail",
  submitting: "Collegamento ad AOL Mail…",
  back: "Cambia indirizzo",
  privacy:
    "Donexto legge soltanto questa casella. Non la segna come letta, non la sposta e non la elimina. Se un giorno vorrai togliere l’accesso a Donexto, puoi revocare la password per app su login.aol.com/account/security.",
  showPassword: "Mostra",
  hidePassword: "Nascondi",
  wrong_password:
    "AOL non ha accettato quella password per app. Controllala o creane un’altra su login.aol.com/account/security.",
  app_password_required:
    "AOL non accetta la password normale del tuo account. Usa una password per app creata su login.aol.com/account/security.",
  invalid_address:
    "Usa il tuo indirizzo AOL Mail completo: @aol.com, @aim.com, @verizon.net, @netscape.net, @netscape.com, @cs.com, @compuserve.com, @aol.co.uk o @aol.ca.",
  network: "AOL non ha risposto. Controlla la connessione e riprova.",
  email_mismatch:
    "Donexto legge solo la casella di questo account. Usa lo stesso indirizzo AOL con cui hai effettuato l’accesso.",
  imap_failed: "Non è stato possibile collegare AOL Mail. Riprova.",
  rate_limited: "Troppi tentativi di seguito. Attendi un momento.",
  aol_credentials_missing:
    "Ricollega AOL Mail. Donexto non ha più la password per app.",
};

const pt: Record<AolCopyKey, string> = {
  title: "Conectar AOL Mail",
  intro: "O Donexto lê apenas esta caixa, somente leitura.",
  openAol: "Abrir o AOL para gerar a senha de aplicativo",
  openHint:
    "Depois de entrar: Segurança da conta → Gerar senha de aplicativo → escreva Donexto, gere, copie e cole aqui.",
  step1: "Abra login.aol.com/account/security e entre na sua conta AOL.",
  step2: "Procure «Gerar senha de aplicativo» (Generate app password).",
  step3:
    "Escreva o nome Donexto, gere a senha e copie. Não é a senha normal da sua conta AOL.",
  step4:
    "Cole aqui junto com seu e-mail completo do AOL Mail (@aol.com, @aim.com, @verizon.net, @netscape.net e outros domínios do AOL).",
  emailLabel: "E-mail do AOL Mail",
  passwordLabel: "Senha de aplicativo",
  passwordPlaceholder: "xxxx xxxx xxxx xxxx",
  submit: "Conectar AOL Mail",
  submitting: "Conectando AOL Mail…",
  back: "Trocar e-mail",
  privacy:
    "O Donexto apenas lê esta caixa. Não a marca como lida, não a move nem a apaga. Se um dia quiser remover o acesso do Donexto, você pode revogar a senha de aplicativo em login.aol.com/account/security.",
  showPassword: "Mostrar",
  hidePassword: "Ocultar",
  wrong_password:
    "O AOL não aceitou essa senha de aplicativo. Confira ou gere outra em login.aol.com/account/security.",
  app_password_required:
    "O AOL não aceita a senha normal da sua conta. Use uma senha de aplicativo gerada em login.aol.com/account/security.",
  invalid_address:
    "Use seu e-mail completo do AOL Mail: @aol.com, @aim.com, @verizon.net, @netscape.net, @netscape.com, @cs.com, @compuserve.com, @aol.co.uk ou @aol.ca.",
  network: "O AOL não respondeu. Verifique a conexão e tente de novo.",
  email_mismatch:
    "O Donexto lê apenas o e-mail desta conta. Use o mesmo e-mail do AOL com que você entrou.",
  imap_failed: "Não foi possível conectar o AOL Mail. Tente de novo.",
  rate_limited: "Muitas tentativas seguidas. Aguarde um momento.",
  aol_credentials_missing:
    "Volte a conectar o AOL Mail. O Donexto já não tem a senha de aplicativo.",
};

const COPY: Record<AppLanguage, Record<AolCopyKey, string>> = {
  es,
  en,
  fr,
  it,
  pt,
};

export const AOL_ACCOUNT_SECURITY_URL = "https://login.aol.com/account/security";

export function aolText(language: AppLanguage, key: AolCopyKey): string {
  return COPY[language][key] || COPY.es[key];
}

export function aolSteps(language: AppLanguage): string[] {
  return [
    aolText(language, "step1"),
    aolText(language, "step2"),
    aolText(language, "step3"),
    aolText(language, "step4"),
  ];
}

const FAILURE_KEYS = new Set<AolCopyKey>([
  "wrong_password",
  "app_password_required",
  "invalid_address",
  "network",
  "email_mismatch",
  "imap_failed",
  "rate_limited",
  "aol_credentials_missing",
]);

export function aolFailureText(
  language: AppLanguage,
  code: string | undefined,
  fallback: string,
): string {
  if (code && FAILURE_KEYS.has(code as AolCopyKey)) {
    return aolText(language, code as AolCopyKey);
  }
  return fallback;
}
