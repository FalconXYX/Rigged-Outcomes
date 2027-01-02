// npm test: src/views/watchlist/controls.tsx, a click made while the API isn't answering is sent as soon as it does.
// The file is bundled with vite; React, Primer and the browser's storage and API (lib/api) are stood in for.
import { test } from "node:test";
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import { build } from "vite";

const API = `
export const sent = [], kept = new Map();
export const server = { up: false, refuse: false, listed: true };
export const OFFLINE = new Set(["network"]), WORDS = {}, apiConfigured = true;
export const apiGet = async (path) => (server.up ? { listed: server.listed, watching: false, request: null } : null);
export const apiSend = async (method, path) => {
  sent.push(method + " " + path.split("?")[0]);
  if (server.refuse || !server.listed) return { ok: false, code: "main_full", words: "full" };
  return { ok: true, data: { watching: true, request: { status: "approved" } } };
};
export const watchedHere = (k) => kept.get("w" + k) === true;
export const setWatchedHere = (k, v) => kept.set("w" + k, v);
export const watchToSend = (k) => kept.get("s" + k) ?? null;
export const setWatchToSend = (k, v) => kept.set("s" + k, v);
export const requestedHere = (k) => kept.get("r" + k) === true;
export const setRequestedHere = (k, v = true) => kept.set("r" + k, v);
`;

const out = await build({
  configFile: false,
  logLevel: "silent",
  build: { write: false, minify: false, lib: { entry: fileURLToPath(new URL("../src/views/watchlist/controls.tsx", import.meta.url)), formats: ["es"] } },
  plugins: [
    {
      name: "stand-ins",
      enforce: "pre",
      resolveId(id, from) {
        if (id.endsWith("lib/api")) return "\0api";
        if (from?.endsWith("controls.tsx") && !id.endsWith("lib/retry")) return "\0none";
      },
      load(id) {
        if (id === "\0api") return API;
        if (id === "\0none") return "useCallback useEffect useId useRef useSyncExternalStore Button LinkButton Spinner ArrowRightIcon CheckIcon EyeIcon PlusIcon href announce addedHere onSite InlineError duration easing useDelayed jsx jsxs Fragment"
          .split(" ").map((n) => `export const ${n} = () => {};`).join("");
      },
      transform(code, id) {
        if (id.endsWith("controls.tsx"))
          return `${code}\nexport { saveWatch, sendRequest, watches, requests, readWatch, readRequest, watchPath };\nexport { sent, server } from "../../lib/api";`;
      },
    },
  ],
});
const code = [out].flat()[0].output[0].code;
const m = await import(`data:text/javascript;base64,${Buffer.from(code).toString("base64")}`);
const settled = () => new Promise((r) => setTimeout(r, 10));

test("a click kept while the API was down is sent once, at once; an undone one isn't", async () => {
  const ask = (k) => m.watches.ask(k, m.watchPath(k), m.readWatch(k));
  ask("a");
  ask("b");
  m.requests.ask("c", "/api/request?cid=c", m.readRequest("c"));
  await settled(); // the first asks fail
  m.server.up = true;
  void m.saveWatch("b", true, "card", null);
  void m.saveWatch("b", false, "card", null); // undone before the answer
  void m.saveWatch("a", true, "card", null);
  void m.sendRequest("c", "card", null);
  await settled();
  assert.deepEqual([...m.sent].sort(), ["POST /api/request", "POST /api/watch"]);
});

test("a refused resend reads on the card and in the panel", async () => {
  m.server.up = false;
  m.requests.ask("d", "/api/request?cid=d", m.readRequest("d"));
  await settled();
  Object.assign(m.server, { up: true, refuse: true });
  void m.sendRequest("d", "panel", null);
  await settled();
  const { error, by } = m.requests.get("d");
  assert.deepEqual({ error, by }, { error: "full", by: null });
});

test("off the list, a click made now or kept from before is sent once, and the refusal clears it", async () => {
  const ask = () => {
    m.watches.ask("e", m.watchPath("e"), m.readWatch("e"), 0);
    m.requests.ask("f", "/api/request?cid=f", m.readRequest("f"), 0);
  };
  const state = () => [m.watches.get("e").got, m.requests.get("f").got, m.watches.get("e").error, m.requests.get("f").error];
  const refused = [{ watching: false }, { request: null }, "full", "full"];
  const click = () => Promise.all([m.saveWatch("e", true, "card", null), m.sendRequest("f", "card", null)]);
  for (const keptBefore of [false, true]) {
    Object.assign(m.server, { up: !keptBefore, listed: false });
    m.watches.set("e", { got: { watching: false, local: true }, error: null, at: 0, misses: 0 });
    m.requests.set("f", { got: { request: null, local: true }, error: null, at: 0, misses: 0 });
    ask();
    await settled();
    m.sent.length = 0;
    await click(); // the second time round the API is down: the click is kept
    await settled();
    if (keptBefore) {
      m.server.up = true;
      for (const [store, k] of [[m.watches, "e"], [m.requests, "f"]]) store.set(k, { misses: 0, at: 0 }); // the wait is over
      ask();
      await settled();
    }
    ask(); // nothing is kept, so nothing goes again
    await settled();
    assert.deepEqual([...m.sent].sort(), ["POST /api/request", "POST /api/watch"]);
    assert.deepEqual(state(), refused);
  }
});
