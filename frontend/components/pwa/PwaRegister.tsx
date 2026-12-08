"use client";

import { useEffect } from "react";

import { startInstallCapture } from "@/lib/nucleo/pwaInstall";
import { registerDonextoServiceWorker } from "@/lib/nucleo/pwaRegister";

/** Sin interfaz: registra el service worker y captura el evento de instalación en todas las rutas. */
export function PwaRegister() {
  useEffect(() => {
    startInstallCapture(window);
    void registerDonextoServiceWorker(window);
  }, []);
  return null;
}
