import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "@fontsource-variable/montserrat";
import "@primer/primitives/dist/css/functional/themes/light.css";
import "@primer/primitives/dist/css/functional/themes/dark.css";
import "@primer/primitives/dist/css/primitives.css";
import "./styles/brand.css";
import "./styles/motion.css";
import "./styles/tokens.css";
import "./styles/base.css";
import { initTheme } from "./lib/theme";
import { initKeyboardSafety } from "./lib/keyboard";
import App from "./App";

initTheme();
initKeyboardSafety();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
