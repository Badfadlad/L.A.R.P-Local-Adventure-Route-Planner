/** @type {import('next').NextConfig} */

// ---- Security headers (extra credit: cyber security) ----------------------
// Content-Security-Policy limits where scripts, styles, images and API calls
// can come from, so injected code can't load or send data anywhere else.
const isDev = process.env.NODE_ENV !== "production";
const apiUrl = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000/api/v1";
// A relative API URL (e.g. "/api/v1" behind the Docker proxy) is the same origin.
const apiOrigin = /^https?:\/\//.test(apiUrl) ? new URL(apiUrl).origin : "";

// One policy for every page. It includes the Google Maps hosts because Next.js keeps the
// first page's policy during client-side navigation, so a map page reached by a click
// (Home -> place details) would otherwise run under a policy without them.
function buildCsp() {
  const scripts = [
    "'self'",
    "'unsafe-inline'", // Next.js inlines small bootstrapping scripts
    ...(isDev ? ["'unsafe-eval'"] : []), // dev mode only: fast refresh
    "https://maps.googleapis.com",
    "https://maps.gstatic.com",
  ];
  const styles = ["'self'", "'unsafe-inline'", "https://fonts.googleapis.com"];
  // Our own images, inline/blob images, Google place photos (lhN.googleusercontent.com) and map tiles.
  const images = [
    "'self'",
    "data:",
    "blob:",
    "https://*.googleusercontent.com",
    "https://*.googleapis.com",
    "https://*.gstatic.com",
    "https://*.google.com",
  ];
  const fonts = ["'self'", "data:", "https://fonts.gstatic.com"];
  const connect = [
    "'self'",
    ...(apiOrigin ? [apiOrigin] : []),
    ...(isDev ? ["ws:", "wss:"] : []),
    "https://*.googleapis.com",
    "https://*.google.com",
    "https://*.gstatic.com",
  ];
  return [
    "default-src 'self'",
    `script-src ${scripts.join(" ")}`,
    `style-src ${styles.join(" ")}`,
    `img-src ${images.join(" ")}`,
    `font-src ${fonts.join(" ")}`,
    `connect-src ${connect.join(" ")}`,
    "worker-src blob:",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; ");
}

export const csp = buildCsp();

const securityHeaders = [
  { key: "Content-Security-Policy", value: csp },
  { key: "X-Frame-Options", value: "DENY" }, // no clickjacking in iframes
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=(), payment=()" },
];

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
    return [{ source: "/:path*", headers: securityHeaders }];
  },
};

export default nextConfig;
