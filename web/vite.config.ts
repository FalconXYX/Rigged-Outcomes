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
  ],
});
