/** @type {import('next').NextConfig} */

// ---- Security headers (extra credit: cyber security) ----------------------
// Content-Security-Policy limits where scripts, styles, images and API calls
// can come from, so injected code can't load or send data anywhere else.
const isDev = process.env.NODE_ENV !== "production";
const apiUrl = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000/api/v1";
// A relative API URL (e.g. "/api/v1" behind the Docker proxy) is the same origin.
const apiOrigin = /^https?:\/\//.test(apiUrl) ? new URL(apiUrl).origin : "";

// Pages with a map (the Route Builder, a place page, Discover) may also load Google Maps.
// Every other page keeps the strict policy. The two policies are never combined.
export const MAP_PATHS = ["/plan", "/place", "/discover"];

function buildCsp({ maps }) {
  const scripts = [
    "'self'",
    "'unsafe-inline'", // Next.js inlines small bootstrapping scripts
    ...(isDev ? ["'unsafe-eval'"] : []), // dev mode only: fast refresh
    ...(maps ? ["https://maps.googleapis.com", "https://maps.gstatic.com"] : []),
  ];
  const styles = ["'self'", "'unsafe-inline'", ...(maps ? ["https://fonts.googleapis.com"] : [])];
  // Our own images, inline/blob images, and Google place photos (served from lhN.googleusercontent.com).
  const images = [
    "'self'",
    "data:",
    "blob:",
    "https://*.googleusercontent.com",
    ...(maps ? ["https://*.googleapis.com", "https://*.gstatic.com", "https://*.google.com"] : []),
  ];
  const fonts = ["'self'", "data:", ...(maps ? ["https://fonts.gstatic.com"] : [])];
  const connect = [
    "'self'",
    ...(apiOrigin ? [apiOrigin] : []),
    ...(isDev ? ["ws:", "wss:"] : []),
    ...(maps ? ["https://*.googleapis.com", "https://*.google.com", "https://*.gstatic.com"] : []),
  ];
  return [
    "default-src 'self'",
    `script-src ${scripts.join(" ")}`,
    `style-src ${styles.join(" ")}`,
    `img-src ${images.join(" ")}`,
    `font-src ${fonts.join(" ")}`,
    `connect-src ${connect.join(" ")}`,
    ...(maps ? ["worker-src blob:"] : []),
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; ");
}

export const csp = buildCsp({ maps: false });
export const mapCsp = buildCsp({ maps: true });

const otherHeaders = [
  { key: "X-Frame-Options", value: "DENY" }, // no clickjacking in iframes
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=(), payment=()" },
];
const securityHeaders = [{ key: "Content-Security-Policy", value: csp }, ...otherHeaders];
const mapPageHeaders = [{ key: "Content-Security-Policy", value: mapCsp }, ...otherHeaders];

// Exactly one policy per path: the map pages get the map policy, and the catch-all skips them.
// "/((?!(?:plan|place|discover)$).*)" matches every path except those three exact paths.
export const NON_MAP_SOURCE = `/((?!(?:${MAP_PATHS.map((p) => p.slice(1)).join("|")})$).*)`;

const nextConfig = {
  /* config options here */
  cacheComponents: true,
  partialPrefetching: true,
  // Smaller self-contained build for the Docker image.
  output: "standalone",
  // Playwright builds into its own folder so it never overwrites a normal `.next`.
  distDir: process.env.NEXT_DIST_DIR || ".next",
  poweredByHeader: false, // don't advertise "X-Powered-By: Next.js"
  devIndicators: false,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  async headers() {
    return [
      ...MAP_PATHS.map((source) => ({ source, headers: mapPageHeaders })),
      { source: NON_MAP_SOURCE, headers: securityHeaders },
    ];
  },
};

export default nextConfig;
