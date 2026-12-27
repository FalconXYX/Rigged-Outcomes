import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Relative base + hash routing: the build works from any GitHub Pages
// sub-path (parthjain.ca/<repo>/) without knowing the repo name.
export default defineConfig({
  base: "./",
  plugins: [
    react(),
    // theme.ts only ever sets data-color-mode to light or dark, so the theme files' trailing "auto" blocks never match
    {
      name: "drop-auto-theme",
      enforce: "pre",
      transform(code, id) {
        const i = code.indexOf("@media (prefers-color-scheme");
        return /primitives\/dist\/css\/functional\/themes\/(light|dark)\.css$/.test(id) && i > 0 ? code.slice(0, i) : null;
      },
    },
    // scripts run only from the site's own files, index.html's theme script and Turnstile (a meta tag: GitHub Pages sends no headers)
    {
      name: "content-security-policy",
      apply: "build",
      async transformIndexHtml(html) {
        const sha256 = async (s: string) => btoa(String.fromCharCode(...new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s)))));
        const own = await Promise.all([...html.matchAll(/<script>([^]*?)<\/script>/g)].map(async (m) => `'sha256-${await sha256(m[1])}'`));
        const content = `script-src 'self' ${own.join(" ")} https://challenges.cloudflare.com; object-src 'none'; base-uri 'none'`;
        return [{ tag: "meta", attrs: { "http-equiv": "Content-Security-Policy", content }, injectTo: "head-prepend" }];
      },
    },
  ],
});
