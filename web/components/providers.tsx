"use client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { domAnimation, LazyMotion, MotionConfig } from "motion/react";
import { SessionProvider } from "next-auth/react";
import { useState } from "react";
import { Toaster } from "sonner";

import { I18nProvider, type Locale } from "@/lib/i18n";
import { useToastPlacement } from "@/lib/toast-placement";

export function Providers({
  children,
  initialLocale,
  initialDict,
  askBrowser,
}: {
  children: React.ReactNode;
  initialLocale?: Locale;
  initialDict?: Record<string, string>;
  askBrowser?: boolean;
}) {
  const toasts = useToastPlacement();
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            staleTime: 30_000,
            retry: false,
            // Coming back to a backgrounded tab is the normal way a phone is
            // used, and it is exactly when the data on screen is stale.
            // staleTime keeps that from turning into a refetch storm.
            refetchOnWindowFocus: true,
          },
        },
      }),
  );
  return (
    // refetchInterval: polled so the jwt callback (auth.ts) can renew the
    // short-lived API token before it expires, also in a tab left open.
    <SessionProvider refetchInterval={60}>
      <I18nProvider initialLocale={initialLocale} initialDict={initialDict} askBrowser={askBrowser}>
        <QueryClientProvider client={queryClient}>
          {/* Motion, loaded lean. Components use the `m.*` elements from
              "motion/react-m", which carry no animation code of their own;
              `domAnimation` supplies it once (animate, exit, hover, focus —
              no layout or drag, which nothing here uses), so the bundle pays
              for the features rather than for every component that animates.
              `reducedMotion="user"` drops transforms and layout motion for
              anyone whose system asks for less; opacity still fades. */}
          <LazyMotion features={domAnimation}>
            <MotionConfig reducedMotion="user">
              {children}
            </MotionConfig>
          </LazyMotion>
          {/* Toned by globals.css (Toasts): a card with a tinted icon in either
              theme, instead of sonner's saturated rich colours, which did
              not follow the theme toggle.
              Top-right, clear of the agent launcher and chat panel at the
              bottom-right; bottom-left above the footer while a SidePanel is
              open, whose header is at the top-right (lib/toast-placement). */}
          <Toaster
            position={toasts.position}
            offset={toasts.offset}
            mobileOffset={toasts.mobileOffset}
            closeButton
          />
        </QueryClientProvider>
      </I18nProvider>
    </SessionProvider>
  );
}
