import nextConfig from "../../next.config.mjs";

async function csp() {
  const [{ headers }] = await nextConfig.headers();
  return headers.find((h) => h.key === "Content-Security-Policy").value;
}

const directive = (policy, name) =>
  policy
    .split(";")
    .map((d) => d.trim())
    .find((d) => d.startsWith(`${name} `));

describe("Content-Security-Policy", () => {
  test("images may come from our own origin and Google's photo hosts only", async () => {
    const imgSrc = directive(await csp(), "img-src").split(" ");
    expect(imgSrc).toContain("https://*.googleusercontent.com");
    expect(imgSrc).toEqual(expect.arrayContaining(["'self'", "data:", "blob:"]));
    expect(imgSrc).not.toContain("https:"); // no "any https host"
    expect(imgSrc).not.toContain("*");
    expect(imgSrc).not.toContain("http:");
  });

  test("clickjacking and plugin protections are unchanged", async () => {
    const policy = await csp();
    expect(directive(policy, "frame-ancestors")).toBe("frame-ancestors 'none'");
    expect(directive(policy, "object-src")).toBe("object-src 'none'");
    expect(directive(policy, "default-src")).toBe("default-src 'self'");
    expect(directive(policy, "form-action")).toBe("form-action 'self'");
  });
});
