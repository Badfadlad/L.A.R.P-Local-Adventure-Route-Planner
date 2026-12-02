import { pathToRegexp } from "next/dist/compiled/path-to-regexp";

// The policy depends on NODE_ENV (dev allows eval for fast refresh), so load the config as production.
function loadConfig(nodeEnv) {
  const previous = process.env.NODE_ENV;
  process.env.NODE_ENV = nodeEnv;
  try {
    let loaded;
    jest.isolateModules(() => {
      loaded = require("../../next.config.mjs");
    });
    return loaded;
  } finally {
    process.env.NODE_ENV = previous;
  }
}
const prod = loadConfig("production");
const dev = loadConfig("development");
const nextConfig = prod.default;
const { csp } = prod;

const directive = (policy, name) =>
  policy
    .split(";")
    .map((d) => d.trim())
    .find((d) => d.startsWith(`${name} `));
const sources = (policy, name) => directive(policy, name).split(" ").slice(1);

/** The headers Next would send for a path: every `headers()` entry whose source matches it. */
async function headersFor(path) {
  const entries = await nextConfig.headers();
  return entries.filter((entry) => pathToRegexp(entry.source).test(path)).flatMap((entry) => entry.headers);
}
const policiesFor = async (path) => (await headersFor(path)).filter((h) => h.key === "Content-Security-Policy").map((h) => h.value);

describe("the policy", () => {
  test("adds exactly the Google Maps hosts we need", () => {
    expect(sources(csp, "script-src")).toEqual(["'self'", "'unsafe-inline'", "https://maps.googleapis.com", "https://maps.gstatic.com"]);
    expect(sources(csp, "img-src")).toEqual(
      expect.arrayContaining([
        "'self'", "data:", "blob:",
        "https://*.googleusercontent.com", "https://*.googleapis.com", "https://*.gstatic.com", "https://*.google.com",
      ])
    );
    expect(sources(csp, "connect-src")).toEqual(
      expect.arrayContaining(["'self'", "https://*.googleapis.com", "https://*.google.com", "https://*.gstatic.com"])
    );
    expect(sources(csp, "font-src")).toEqual(["'self'", "data:", "https://fonts.gstatic.com"]);
    expect(sources(csp, "style-src")).toEqual(["'self'", "'unsafe-inline'", "https://fonts.googleapis.com"]);
    expect(directive(csp, "worker-src")).toBe("worker-src blob:");
  });

  test("no unsafe-eval in production, no bare * or https:, and the protections stay", () => {
    expect(csp).not.toMatch(/unsafe-eval/);
    for (const name of ["script-src", "style-src", "img-src", "font-src", "connect-src", "worker-src"]) {
      const list = sources(csp, name);
      expect(list).not.toContain("*");
      expect(list).not.toContain("https:");
      expect(list).not.toContain("http:");
    }
    expect(directive(csp, "frame-ancestors")).toBe("frame-ancestors 'none'");
    expect(directive(csp, "object-src")).toBe("object-src 'none'");
    expect(directive(csp, "default-src")).toBe("default-src 'self'");
    expect(directive(csp, "base-uri")).toBe("base-uri 'self'");
    expect(directive(csp, "form-action")).toBe("form-action 'self'");
  });
});

describe("development", () => {
  test("only dev mode may use eval (fast refresh)", () => {
    expect(directive(dev.csp, "script-src")).toContain("'unsafe-eval'");
  });
});

describe("which policy a path gets", () => {
  // Client-side navigation keeps the first page's policy, so every page must send the same one.
  test.each(["/", "/plan", "/place", "/discover", "/login", "/register", "/trips", "/profile", "/plan/x", "/_not-found", "/api/anything"])(
    "%s gets the one policy, once",
    async (path) => {
      expect(await policiesFor(path)).toEqual([csp]);
    }
  );

  test("every path still gets the other security headers", async () => {
    for (const path of ["/", "/plan"]) {
      const keys = (await headersFor(path)).map((h) => h.key);
      expect(keys).toEqual(
        expect.arrayContaining(["X-Frame-Options", "X-Content-Type-Options", "Referrer-Policy", "Permissions-Policy"])
      );
    }
  });
});
