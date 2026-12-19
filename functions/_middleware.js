/**
 * Cloudflare Pages Functions middleware (runs before static assets).
 *
 * Cloudflare Pages' `_redirects` ignores rules with status 404, and the repo
 * root is published as-is — so internal folders/files would be downloadable
 * (scraper source, workflows, ws config...). This middleware answers 404 for
 * them and lets everything else through to the static asset / redirects layer.
 */
const BLOCKED_PREFIXES = [
  "/scraper",
  "/.github",
  "/netlify",
  "/supabase",
  "/tools",
  "/functions",
];

const BLOCKED_FILES = new Set([
  "/readme.md",
  "/netlify.toml",
  "/.gitignore",
  "/_redirects",
  "/_headers",
  "/.env",
  "/.env.example",
  "/agent_helpers.py",
  "/package.json",
  "/package-lock.json",
]);

export async function onRequest(context) {
  const { pathname } = new URL(context.request.url);
  const p = pathname.toLowerCase();

  const prefixHit = BLOCKED_PREFIXES.some(
    (prefix) => p === prefix || p.startsWith(prefix + "/"),
  );
  if (prefixHit || BLOCKED_FILES.has(p) || p.startsWith("/.env.")) {
    return new Response("Not found\n", {
      status: 404,
      headers: { "Content-Type": "text/plain; charset=utf-8", "X-Robots-Tag": "noindex" },
    });
  }

  return context.next();
}
