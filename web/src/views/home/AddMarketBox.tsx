import { useEffect, useRef, useState } from "react";
import { OFFLINE, WORDS, apiRead, type LinkLookup, type LinkMarket } from "../../lib/api";
import { announce } from "../../lib/announce";
import { bareSlug, useIndex } from "../../lib/data";
import { smartQuotes } from "../../lib/format";
import { AddToMain, WatchControl, notePasted } from "../watchlist/controls";
import { ResolvedChip } from "../Home";
import "../watchlist.css";

// The box under "+ Add a market" (components/AddMarket.tsx): a Polymarket link pasted (or typed, then Look up) is
// looked up by the API on Polymarket (GET /api/lookup); an event of several markets lists them to pick one. A
// market that closed with a winner gets "+ Add to main page", the closed card's own control (the same add run, bot
// check, daily limit and states, then "On the main page →"); one still open, or closed with no result yet, gets
// "Watch this market" (the daily run adds it once it closes with a result), the open card's own control.

/** The addresses the API takes (worker/src/polymarket.ts parseLink is the strict check). */
const LINK = /^(?:https?:\/\/)?(?:www\.)?polymarket\.com\/(?:event|market)\/\S+$/i;

const STATE_WORDS: Record<Exclude<LinkMarket["state"], "resolved">, string> = {
  open: "Open",
  closed: "Closed",
  void: "Resolved 50-50",
};

/** "● Resolved · Yes" as the market cards show it, or the market's state in words. */
function MarketState({ m }: { m: LinkMarket }) {
  if (m.state === "resolved" && m.winner) return <ResolvedChip outcome={m.winner} />;
  return <span className="am-state">{m.state === "resolved" ? "Resolved" : STATE_WORDS[m.state]}</span>;
}

/** What the API's refusal of a lookup reads; no answer at all reads as a lookup to try again. */
const lookupWords = (code: string, words: string) => (OFFLINE.has(code) ? "Couldn't look that link up. Try again." : words);

function Action({ m, onResolved }: { m: LinkMarket; onResolved: () => void }) {
  const index = useIndex();
  const onMain = m.main ?? index.data?.markets.find((e) => bareSlug(e.slug) === m.slug)?.name ?? null;
  if (onMain || m.state === "resolved")
    return (
      <div className="am-act">
        <AddToMain p={{ condition_id: m.condition_id, slug: m.slug }} onMain={onMain} />
      </div>
    );
  if (m.state === "open" || m.state === "closed")
    return (
      <div className="am-act">
        <WatchControl card={{ id: m.story }} onResolved={onResolved} />
      </div>
    );
  return null;
}

type Found = { got: LinkLookup; chosen: string | null; link: string };

export default function AddMarketBox({ onClose }: { onClose: () => void }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [found, setFound] = useState<Found | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const asked = useRef(0);

  useEffect(() => {
    input.current?.focus();
  }, []);

  const look = async (raw: string) => {
    const link = raw.trim();
    if (!link) return;
    const n = ++asked.current;
    if (!LINK.test(link)) {
      setError(WORDS.bad_link);
      setFound(null);
      return;
    }
    setBusy(true);
    setError(null);
    setFound(null); // the last link's market goes as the next is looked up, so no click lands on it
    const r = await apiRead<LinkLookup>(`/api/lookup?link=${encodeURIComponent(link)}`);
    if (n !== asked.current) return; // a later lookup has the newer answer
    setBusy(false);
    if (!r.ok || !r.data || !Array.isArray(r.data.markets)) {
      setFound(null);
      setError(r.ok ? lookupWords("other", WORDS.other) : lookupWords(r.code, r.words));
      return;
    }
    r.data.markets.forEach(notePasted);
    const only = r.data.markets.length === 1 ? r.data.markets[0].slug : null;
    const chosen = r.data.pick ?? only;
    setFound({ got: r.data, chosen, link });
    const pick = r.data.markets.find((m) => m.slug === chosen);
    announce(pick ? `Found: ${pick.question}` : `${r.data.markets.length} markets at this link. Pick one.`);
  };

  // Watch refused the chosen market as closed with a winner since it was looked up: look the link up again, past
  // the API's minute-old copy (fresh), so Add replaces Watch on the same market. No answer: Watch's words stay.
  const lookAgain = async () => {
    const f = found;
    if (!f) return;
    const n = ++asked.current;
    const r = await apiRead<LinkLookup>(`/api/lookup?link=${encodeURIComponent(f.link)}&fresh=1`);
    if (n !== asked.current || !r.ok || !r.data || !Array.isArray(r.data.markets)) return;
    r.data.markets.forEach(notePasted);
    setFound((cur) => (cur ? { ...cur, got: r.data } : cur)); // keeps a pick made meanwhile
  };

  const many = found && found.got.markets.length > 1 ? found.got.markets : null;
  const chosen = found?.got.markets.find((m) => m.slug === found.chosen) ?? null;

  return (
    <div className="am-box">
      <div className="am-head">
        <h2 className="am-title">Add a market</h2>
        <button type="button" className="icon-btn sm" aria-label="Close" title="Close" onClick={onClose}>
          <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden>
            <path d="M2.5 2.5l7 7M9.5 2.5l-7 7" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
          </svg>
        </button>
      </div>
      <form
        className="am-form"
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          void look(text);
        }}
      >
        <label className="am-label" htmlFor="am-link">
          Polymarket link
        </label>
        <div className="am-row">
          <input
            id="am-link"
            ref={input}
            type="text"
            inputMode="url"
            autoComplete="off"
            autoCapitalize="off"
            spellCheck={false}
            placeholder="https://polymarket.com/event/…"
            value={text}
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? "am-error" : undefined}
            onChange={(e) => {
              setText(e.target.value);
              setError(null);
            }}
            onPaste={(e) => {
              const pasted = e.clipboardData.getData("text").trim();
              if (!pasted) return;
              e.preventDefault();
              setText(pasted);
              void look(pasted);
            }}
          />
          <button type="submit" className="btn btn-ghost" aria-busy={busy || undefined}>
            Look up
          </button>
        </div>
      </form>
      {error && (
        <p className="am-error" id="am-error" role="alert">
          {error}
        </p>
      )}
      {many && (
        <fieldset className="am-pick">
          <legend className="am-label">Pick a market</legend>
          <ul>
            {many.map((m) => (
              <li key={m.slug}>
                <button
                  type="button"
                  className="am-opt"
                  aria-pressed={m.slug === found?.chosen}
                  onClick={() => setFound((f) => (f ? { ...f, chosen: m.slug } : f))}
                >
                  <span className="am-opt-q">{smartQuotes(m.question)}</span>
                  <MarketState m={m} />
                </button>
              </li>
            ))}
          </ul>
        </fieldset>
      )}
      {chosen && (
        <div className="am-market">
          <p className="am-q">{smartQuotes(chosen.question)}</p>
          <div className="am-meta label">
            <MarketState m={chosen} />
          </div>
          <Action key={chosen.slug} m={chosen} onResolved={() => void lookAgain()} />
        </div>
      )}
    </div>
  );
}
