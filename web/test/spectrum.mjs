// npm test: src/views/traders/spectrum.ts, what the Insider score tab reads out of a page's own rubric, in plain Node,
// which strips the file's types; and the keys of the two charts that step through wallets, each bundled with vite and
// rendered once with React and the browser stood in for.
import { test } from "node:test";
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import { build } from "vite";
import { bandColor, flaggedFrom, startingBands } from "../src/views/traders/spectrum.ts";

const bands = [
  ["Typical", "--c-normal"],
  ["Notable", "--c-notable"],
  ["Unusual", "--c-new"],
  ["Suspicious", "--c-highlight"],
  ["Highly suspicious", "--c-critical"],
].map(([label, color], i) => ({ id: label, label, color, min: 20 * i, max: 20 * i + 20, flagged: i > 2 }));
const rubric = (text) => ({ scale: [0, 100], bands, about: text && { heading: "", text } });

test("startingBands: where the about text starts an account, or nothing when it doesn't say", () => {
  const text =
    "Gemini's answers, weighted, give a base score from 0 to 100. A wallet meeting one cut-off on the Flagged traders tab starts at Unusual, one meeting both at Suspicious, if its full history confirms each (10 or fewer earlier trades). Wallets scoring 60 and up (Suspicious or Highly suspicious) are flagged here.";
  assert.deepEqual(startingBands(rubric(text)).map((b) => b.min), [40, 60]);
  assert.equal(startingBands(rubric("Gemini reads each whale's record.")), null);
  assert.equal(startingBands(rubric()), null);
});

test("the five bands take the site's five steps, and flagged starts at the first flagged one", () => {
  assert.deepEqual(bands.map(bandColor), [1, 2, 3, 4, 5].map((n) => `var(--c-band-${n})`));
  assert.equal(bandColor({ color: "--c-whale" }), "var(--c-whale)");
  assert.equal(flaggedFrom(rubric()), 60);
});

const HOOKS = `
export const useRef = (current) => ({ current }), useState = (v) => [v, () => {}];
export const useMemo = (f) => f(), useCallback = (f) => f, useEffect = () => {}, useLayoutEffect = () => {};
export const useSize = () => [null, { width: 600 }], useZoomHint = () => [false, () => {}], useFontVersion = () => 0;
export const jsx = (type, props) => ({ type, props }), jsxs = jsx, Fragment = "";
export const cssVar = () => "", duration = () => 0, ease = () => 0, font = () => "", textWidth = () => 0;
export const CAT_COLOR = {}, Button = "", Tooltip = "", ZoomHint = "", KeyButton = "", GroupKey = "", WalletTipBody = "";
`;

async function chart(name) {
  const out = await build({
    configFile: false,
    logLevel: "silent",
    build: { write: false, minify: false, lib: { entry: fileURLToPath(new URL(`../src/views/traders/${name}.tsx`, import.meta.url)), formats: ["es"] } },
    plugins: [
      {
        name: "stand-ins",
        enforce: "pre",
        resolveId: (id) => (/^react|^@primer|\/(useSize|motion|ui|paint|ScoreCard)$/.test(id) ? "\0hooks" : id.endsWith(".css") ? "\0css" : null),
        load: (id) => (id === "\0hooks" ? HOOKS : id === "\0css" ? "" : null),
      },
    ],
  });
  const code = [out].flat()[0].output[0].code;
  return (await import(`data:text/javascript;base64,${Buffer.from(code).toString("base64")}`))[name];
}

const handler = (node) => {
  if (Array.isArray(node)) return node.map(handler).find(Boolean);
  return node?.props && (node.props.onKeyDown ?? handler(node.props.children));
};

for (const name of ["SpectrumStrip", "Constellation"]) {
  test(`${name}: the first Left is the last wallet, the first Right the first, and the browser keeps its shortcuts`, async () => {
    const Chart = await chart(name);
    const traders = [10, 50, 90].map((score, i) => ({ spectrum: { score }, position: 100 - i, x: score, y: 0 }));
    const keys = () => {
      const seen = [];
      const onKeyDown = handler(
        Chart({
          data: { traders },
          rubric: { name: "Score", scale: [0, 100], bands },
          grouping: { groups: [{ id: "g" }], byId: new Map([["g", { id: "g" }]]), rowGroup: ["g", "g", "g"] },
          guide: { rings: [0], labels: [] },
          hidden: new Set(),
          focus: null,
          onFocus: (f) => seen.push(f.row),
          restRows: new Map(),
          walletRows: new Map(),
          keys: ["a", "b", "c"],
          maxHeight: 600,
        }),
      );
      return { seen, press: (key, mod) => onKeyDown({ key, ...mod, preventDefault: () => seen.push("taken") }) };
    };
    const left = keys();
    for (const key of ["ArrowLeft", "ArrowLeft", "ArrowRight"]) left.press(key);
    assert.deepEqual(left.seen, ["taken", 2, "taken", 1, "taken", 2]);
    const right = keys();
    right.press("ArrowRight");
    for (const mod of [{ altKey: true }, { metaKey: true }, { ctrlKey: true }]) right.press("ArrowLeft", mod);
    assert.deepEqual(right.seen, ["taken", 0]);
  });
}
