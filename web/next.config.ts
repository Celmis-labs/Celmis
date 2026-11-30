import type { NextConfig } from "next";

import { HSTS, HTTPS_FORWARDED_PROTO, STATIC_SECURITY_HEADERS } from "./lib/csp";

const nextConfig: NextConfig = {
  // Standalone build — copies minimal node_modules into .next/standalone
  // so the Docker image can run `node server.js`. ~10x smaller runtime image.
  output: "standalone",
  // `X-Powered-By: Next.js` tells a scanner which framework to try exploits
  // for and tells us nothing.
  poweredByHeader: false,
  // The headers that do not depend on the request. The Content-Security-Policy
  // is set per request in proxy.ts (a nonce must be fresh for every response);
  // this covers what the proxy does not run on: /api/*, the OAuth discovery
  // documents, static files, images.
  //
  // Strict-Transport-Security is in both places, with the same value: proxy.ts
  // covers the pages, the second entry below the paths outside its matcher. It
  // is sent only when the reverse proxy says the request came in over https
  // (X-Forwarded-Proto, the same reading as isHttps in proxy.ts), because a
  // plain-http dev server should not claim it. No CSP on those paths: they
  // answer JSON, CSS and images, and a CSP governs documents. A response that
  // both entries match gets the header once; Next keeps one value per name.
  async headers() {
    return [
      {
        source: "/:path*",
        headers: STATIC_SECURITY_HEADERS.map(([key, value]) => ({ key, value })),
      },
      {
        source: "/:path*",
        has: [{ type: "header" as const, key: "x-forwarded-proto", value: HTTPS_FORWARDED_PROTO }],
        headers: [{ key: HSTS[0], value: HSTS[1] }],
      },
    ];
  },
};

export default nextConfig;
