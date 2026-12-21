import type { Metadata, Viewport } from "next";
import localFont from "next/font/local";
import { cookies, headers } from "next/headers";
import "./globals.css";
import { Providers } from "@/components/providers";
import { ThemeSync } from "@/components/theme-sync";
import { detectLocale } from "@/lib/i18n/locales";
import { serverDictionary } from "@/lib/i18n/server-dict";
import { THEME_INIT_SCRIPT } from "@/lib/theme";

// Both families are files in ./fonts (SIL Open Font License 1.1, the licence
// texts are next to them; PROVENANCE.md says where each file came from).
// `next/font/local`, not `next/font/google`: the Google loader downloads the
// files from fonts.googleapis.com while the image is BUILT, so an instance
// built behind a closed network either failed or shipped without its
// typefaces. With local files neither the build nor the browser asks anybody
// outside the instance for anything.
//
// No `adjustFontFallback`: it puts a size-adjusted Arial first in the stack,
// and Archivo has no Cyrillic, Greek or CJK. Ukrainian, Japanese, Korean and
// Chinese text would then be drawn in that Arial instead of the system's
// interface font, which is the next name in `fallback`.
const archivo = localFont({
  src: "./fonts/Archivo-Variable.woff2",
  variable: "--font-archivo",
  weight: "400 700",
  style: "normal",
  display: "swap",
  // The width axis (75 to 125) is in the file; this tells the browser so, and
  // globals.css asks for the wider cut on headings.
  declarations: [{ prop: "font-stretch", value: "75% 125%" }],
  fallback: ["system-ui", "-apple-system", "Segoe UI", "sans-serif"],
  adjustFontFallback: false,
});

// Three static weights. Not preloaded: a page that shows no code or
// identifier should not pay for 150 KB of them before its first paint.
const plexMono = localFont({
  src: [
    { path: "./fonts/IBMPlexMono-Regular.woff2", weight: "400", style: "normal" },
    { path: "./fonts/IBMPlexMono-Medium.woff2", weight: "500", style: "normal" },
    { path: "./fonts/IBMPlexMono-SemiBold.woff2", weight: "600", style: "normal" },
  ],
  variable: "--font-plex-mono",
  display: "swap",
  preload: false,
  fallback: ["ui-monospace", "SFMono-Regular", "Menlo", "monospace"],
  adjustFontFallback: false,
});

export const metadata: Metadata = {
  title: "Celmis — Code intelligence + auto PR review",
  description:
    "Multi-agent PR review across GitHub, GitLab, and Bitbucket with cross-repo blast-radius detection.",
  // iOS ignores the manifest's icons for "Add to Home Screen" and reads this
  // instead — and being installed is what unlocks notifications there at all.
  appleWebApp: { capable: true, title: "Celmis", statusBarStyle: "black-translucent" },
  icons: { icon: "/icon-192.png", apple: "/icon-192.png" },
};

// viewportFit=cover lets the fixed nav drawer and the sticky top bar paint
// under the notch and the home indicator; the shell pads itself back out with
// env(safe-area-inset-*). Without it iOS letterboxes the page instead.
export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
};

export default async function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  // A saved choice (the `locale` cookie) wins; without one the browser's
  // Accept-Language decides, so a first visit is already in the visitor's
  // language in the HTML itself, not after a client-side swap.
  const [cookieStore, headerStore] = await Promise.all([cookies(), headers()]);
  const { locale, source } = detectLocale(
    cookieStore.get("locale")?.value,
    headerStore.get("accept-language"),
  );
  // en and uk are in the client bundle; any other language is loaded here so
  // the HTML is already in it rather than English until a download ends.
  const dictionary = await serverDictionary(locale);
  // The per-response nonce proxy.ts put in the Content-Security-Policy: the
  // one inline script of the app (the theme, which has to run before the first
  // paint) is allowed by it and nothing else inline is.
  const nonce = headerStore.get("x-nonce") ?? undefined;
  return (
    <html
      lang={locale}
      className={`${archivo.variable} ${plexMono.variable} h-full antialiased`}
      suppressHydrationWarning
    >
      <head>
        <script nonce={nonce} dangerouslySetInnerHTML={{ __html: THEME_INIT_SCRIPT }} />
      </head>
      <body className="min-h-full">
        <ThemeSync />
        <Providers initialLocale={locale} initialDict={dictionary} askBrowser={source === "none"}>
          {children}
        </Providers>
      </body>
    </html>
  );
}
