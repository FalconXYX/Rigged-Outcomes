// The browser the scenarios drive: Chromium through playwright-core, a package of web/ (npm install there, then
// npx playwright-core install chromium). E2E_CHROME sets another browser binary.

import { createRequire } from "node:module";

const require = createRequire(new URL("../../../web/package.json", import.meta.url));

/** A launched Chromium: headless by default, the full browser with headed. */
export async function launch({ headed = false } = {}) {
  const { chromium } = require("playwright-core");
  return chromium.launch({ headless: !headed, executablePath: process.env.E2E_CHROME || undefined });
}
