import type { InstallTexts } from "@/components/pwa/InstallInstructions";

/** Arma los textos de "Instalar Donexto" con la función de traducción de la app. */
export function installTextsFrom(t: (key: never) => string): InstallTexts {
  const k = t as unknown as (key: string) => string;
  return {
    title: k("installTitle"),
    help: k("installHelp"),
    installLabel: k("installTitle"),
    iosSteps: k("installIosSteps"),
    androidSteps: k("installAndroidSteps"),
    androidDownload: k("installAndroidDownload"),
    desktopSteps: k("installDesktopSteps"),
    installedText: k("installDone"),
    installedDesktop: k("installAlreadyDesktop"),
    installedMobile: k("installAlreadyMobile"),
    closeLabel: k("close"),
    checking: k("installChecking"),
    howTo: k("installHowTo"),
  };
}
