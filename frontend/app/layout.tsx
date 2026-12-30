import type { Metadata, Viewport } from "next";
import { Fraunces, Outfit } from "next/font/google";

import { InstallDeepLink } from "@/components/pwa/InstallDeepLink";
import { PwaRegister } from "@/components/pwa/PwaRegister";
import { FloatingStack } from "@/components/FloatingStack";
import { LanguageProvider } from "@/lib/i18n/LanguageProvider";

import "./globals.css";
import "./approved-ui.css";
import "./donexto-skin.css";
import "./modal-close.css";
import "./floating-notices.css";

const hmsSans = Outfit({
  variable: "--font-hms-sans",
  subsets: ["latin"],
  display: "swap",
});

const hmsDisplay = Fraunces({
  variable: "--font-hms-display",
  subsets: ["latin"],
  display: "swap",
});

// App documents (login `/`, `/admin`, RSC navigations) change every deploy and
// reference hashed `/_next/static/*` chunks. Next.js SSG would emit
// `Cache-Control: s-maxage=31536000`, so Cloudflare keeps serving old HTML.
// Request-time rendering makes Next send `private, no-cache, no-store`.
export const dynamic = "force-dynamic";
export const revalidate = 0;

export const metadata: Metadata = {
  manifest: "/manifest.webmanifest",
  title: "Donexto — Do Next To…",
  description:
    "Do Next To…: atención sobre el correo personal, antes del caos de la bandeja. donexto.com",
  icons: {
    icon: [
      { url: "/icons/icon-192.png", type: "image/png", sizes: "192x192" },
      { url: "/icons/icon-512.png", type: "image/png", sizes: "512x512" },
      { url: "/favicon.ico" },
    ],
    apple: [{ url: "/icons/apple-touch-icon-180.png", sizes: "180x180", type: "image/png" }],
  },
  appleWebApp: {
    capable: true,
    title: "Donexto",
    statusBarStyle: "black-translucent",
  },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  maximumScale: 5,
  viewportFit: "cover",
  themeColor: "#070A12",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html
      lang="es"
      suppressHydrationWarning
      className={`${hmsSans.variable} ${hmsDisplay.variable}`}
    >
      <body className={hmsSans.className}>
        {/* LoginScreen calls useLanguage. Home nests another provider with the
            signed-in user id; this one covers /admin and any other route. */}
        <LanguageProvider>
          {children}
          <InstallDeepLink />
        </LanguageProvider>
        <PwaRegister />
        <FloatingStack />
      </body>
    </html>
  );
}
