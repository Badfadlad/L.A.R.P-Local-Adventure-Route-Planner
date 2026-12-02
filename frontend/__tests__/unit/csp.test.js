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
const { MAP_PATHS, NON_MAP_SOURCE, csp, mapCsp } = prod;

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

describe("the strict policy (every page without a map)", () => {
  test("images may come from our own origin and Google's photo hosts only", () => {
    const imgSrc = sources(csp, "img-src");
    expect(imgSrc).toContain("https://*.googleusercontent.com");
    expect(imgSrc).toEqual(expect.arrayContaining(["'self'", "data:", "blob:"]));
    expect(imgSrc).not.toContain("https:"); // no "any https host"
    expect(imgSrc).not.toContain("*");
    expect(imgSrc).not.toContain("http:");
  });

  test("no Google Maps hosts, no workers, and the protections are in place", () => {
    expect(csp).not.toMatch(/maps\.googleapis|maps\.gstatic|fonts\.g|\*\.googleapis|\*\.gstatic|\*\.google\.com|worker-src/);
    expect(directive(csp, "script-src")).toBe("script-src 'self' 'unsafe-inline'");
    expect(directive(csp, "style-src")).toBe("style-src 'self' 'unsafe-inline'");
    expect(directive(csp, "font-src")).toBe("font-src 'self' data:");
    expect(directive(csp, "frame-ancestors")).toBe("frame-ancestors 'none'");
    expect(directive(csp, "object-src")).toBe("object-src 'none'");
    expect(directive(csp, "default-src")).toBe("default-src 'self'");
    expect(directive(csp, "form-action")).toBe("form-action 'self'");
  });
});

describe("the map policy (/plan, /place, /discover)", () => {
  test("adds exactly the Google Maps hosts we need", () => {
    expect(sources(mapCsp, "script-src")).toEqual(
      expect.arrayContaining(["'self'", "'unsafe-inline'", "https://maps.googleapis.com", "https://maps.gstatic.com"])
    );
    expect(sources(mapCsp, "img-src")).toEqual(
      expect.arrayContaining([
        "'self'", "data:", "blob:",
        "https://*.googleusercontent.com", "https://*.googleapis.com", "https://*.gstatic.com", "https://*.google.com",
      ])
    );
    expect(sources(mapCsp, "connect-src")).toEqual(
      expect.arrayContaining(["'self'", "https://*.googleapis.com", "https://*.google.com", "https://*.gstatic.com"])
    );
    expect(sources(mapCsp, "font-src")).toEqual(expect.arrayContaining(["'self'", "data:", "https://fonts.gstatic.com"]));
    expect(sources(mapCsp, "style-src")).toEqual(expect.arrayContaining(["'self'", "'unsafe-inline'", "https://fonts.googleapis.com"]));
    expect(directive(mapCsp, "worker-src")).toBe("worker-src blob:");
  });

  test("no unsafe-eval in production, no bare * or https:, and the protections stay", () => {
    expect(mapCsp).not.toMatch(/unsafe-eval/); // production: no eval anywhere
    expect(csp).not.toMatch(/unsafe-eval/);
    for (const name of ["script-src", "style-src", "img-src", "font-src", "connect-src", "worker-src"]) {
      const list = sources(mapCsp, name);
      expect(list).not.toContain("*");
      expect(list).not.toContain("https:");
      expect(list).not.toContain("http:");
    }
    expect(directive(mapCsp, "frame-ancestors")).toBe("frame-ancestors 'none'");
    expect(directive(mapCsp, "object-src")).toBe("object-src 'none'");
    expect(directive(mapCsp, "default-src")).toBe("default-src 'self'");
    expect(directive(mapCsp, "base-uri")).toBe("base-uri 'self'");
    expect(directive(mapCsp, "form-action")).toBe("form-action 'self'");
  });

  test("everything in the strict policy is still allowed", () => {
    for (const name of ["script-src", "style-src", "img-src", "font-src", "connect-src"]) {
      for (const source of sources(csp, name)) expect(sources(mapCsp, name)).toContain(source);
    }
  });
});

describe("development", () => {
  test("only dev mode may use eval (fast refresh), on both policies", () => {
    expect(directive(dev.csp, "script-src")).toContain("'unsafe-eval'");
    expect(directive(dev.mapCsp, "script-src")).toContain("'unsafe-eval'");
  });
});

describe("which policy a path gets", () => {
  test.each(["/plan", "/place", "/discover"])("%s gets the map policy, once", async (path) => {
    expect(await policiesFor(path)).toEqual([mapCsp]);
  });

  test.each(["/", "/login", "/register", "/trips", "/profile", "/planet", "/places", "/discovery", "/plan/x", "/place/1", "/_not-found", "/api/anything"])(
    "%s gets the strict policy, once",
    async (path) => {
      expect(await policiesFor(path)).toEqual([csp]);
    }
  );

  test("the map pages are exactly the paths that use maps", () => {
    expect(MAP_PATHS).toEqual(["/plan", "/place", "/discover"]);
    expect(NON_MAP_SOURCE).toBe("/((?!(?:plan|place|discover)$).*)");
  });

  test("every path still gets the other security headers", async () => {
    for (const path of ["/", "/plan"]) {
      const keys = (await headersFor(path)).map((h) => h.key);
      expect(keys).toEqual(
        expect.arrayContaining(["X-Frame-Options", "X-Content-Type-Options", "Referrer-Policy", "Permissions-Policy"])
      );
    }
  });
});
