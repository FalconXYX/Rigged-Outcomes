import { useEffect, useRef, useState, type RefObject } from "react";
import { ActionList, Button, IconButton, TextInput } from "@primer/react";
import { XIcon } from "@primer/octicons-react";
import { OFFLINE, WORDS, apiRead, type LinkLookup, type LinkMarket } from "../../lib/api";
import { announce } from "../../lib/announce";
import { bareSlug, useIndex } from "../../lib/data";
import { InlineError } from "../../components/ui";
import { smartQuotes } from "../../lib/format";
import { useDelayed } from "../../lib/motion";
import { AddToMain, WatchControl, notePasted } from "../watchlist/controls";
import { ResolvedChip } from "../Home";

// The box under "Add a market" (components/AddMarket.tsx): a Polymarket link pasted (or typed, then Look up) is
// looked up by the API on Polymarket (GET /api/lookup); an event of several markets lists them to pick one. A
// market that closed with a winner gets "Add to main page", the closed card's own control (the same add run, bot
// check, daily limit and states, then "On the main page"); one still open, or closed with no result yet, gets
// "Watch" (the daily run adds it once it closes with a result), the open card's own control.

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

function Action({ m, fresh, onResolved }: { m: LinkMarket; fresh: boolean; onResolved: () => void }) {
  const index = useIndex();
  const onMain = m.main ?? index.data?.markets.find((e) => bareSlug(e.slug) === m.slug)?.name ?? null;
  // a fresh look after Watch was refused swaps in Add: that swap is the click's result
  const cls = fresh ? "am-act ro-result" : "am-act";
  if (onMain || m.state === "resolved")
    return (
      <div className={cls}>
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

type Found = { got: LinkLookup; chosen: string | null; link: string; fresh: boolean };

export default function AddMarketBox({ onClose, field }: { onClose: () => void; field: RefObject<HTMLInputElement | null> }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [found, setFound] = useState<Found | null>(null);
  const asked = useRef(0);
  const pending = useRef<string | null>(null);

  // a cold chunk mounts after the overlay placed its focus
  useEffect(() => {
    field.current?.focus();
  }, [field]);

  const look = async (raw: string) => {
    const link = raw.trim();
    if (!link) return;
    const n = ++asked.current;
    if (!LINK.test(link)) {
      pending.current = null;
      setBusy(false);
      setError(WORDS.bad_link);
      setFound(null);
      return;
    }
    pending.current = link;
    setBusy(true);
    setError(null);
    setFound(null); // the last link's market goes as the next is looked up, so no click lands on it
    const r = await apiRead<LinkLookup>(`/api/lookup?link=${encodeURIComponent(link)}`);
    if (n !== asked.current) return; // a later lookup has the newer answer
    pending.current = null;
    setBusy(false);
    if (!r.ok || !r.data || !Array.isArray(r.data.markets)) {
      setFound(null);
      setError(r.ok ? lookupWords("other", WORDS.other) : lookupWords(r.code, r.words));
      return;
    }
    r.data.markets.forEach(notePasted);
    const only = r.data.markets.length === 1 ? r.data.markets[0].slug : null;
    const chosen = r.data.pick ?? only;
    setFound({ got: r.data, chosen, link, fresh: false });
    const pick = r.data.markets.find((m) => m.slug === chosen);
    announce(pick ? `Found: ${pick.question}` : `${r.data.markets.length} markets at this link. Pick one.`);
  };

  // Watch refused the chosen market as closed with a winner since it was looked up: look the link up again, past
  // the API's minute-old copy (fresh), so Add replaces Watch on the same market. No answer: Watch's words stay.
  const lookAgain = async () => {
    const f = found;
    if (!f || pending.current) return; // a newer lookup is running; this answer belongs to an older link
    const n = ++asked.current;
    const r = await apiRead<LinkLookup>(`/api/lookup?link=${encodeURIComponent(f.link)}&fresh=1`);
    if (n !== asked.current || !r.ok || !r.data || !Array.isArray(r.data.markets)) return;
    r.data.markets.forEach(notePasted);
    setFound((cur) => (cur && cur.link === f.link ? { ...cur, got: r.data, fresh: true } : cur)); // keeps a pick made meanwhile
  };

  const many = found && found.got.markets.length > 1 ? found.got.markets : null;
  const chosen = found?.got.markets.find((m) => m.slug === found.chosen) ?? null;

  return (
    <div className="am-box">
      <div className="am-head">
        <h2 className="am-title">Add a market</h2>
        <IconButton icon={XIcon} variant="invisible" size="small" aria-label="Close" onClick={onClose} />
      </div>
      <form
        className="am-pick"
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          if (busy && text.trim() === pending.current) return; // that link is already being looked up
          void look(text);
        }}
      >
        <label htmlFor="am-link" className="am-label">
          Polymarket link
        </label>
        <div className="am-row">
          <TextInput
            id="am-link"
            ref={field}
            block
            className="ro-field"
            type="url"
            inputMode="url"
            enterKeyHint="go"
            autoComplete="off"
            autoCapitalize="off"
            spellCheck={false}
            placeholder="https://polymarket.com/event/…"
            value={text}
            validationStatus={error ? "error" : undefined}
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
          <Button type="submit" variant="primary" loading={useDelayed(busy)}>
            Look up
          </Button>
        </div>
        {error && <InlineError id="am-error">{error}</InlineError>}
      </form>
      {many && (
        <div className="am-pick ro-enter">
          <div className="am-label" aria-hidden>
            Pick a market
          </div>
          <ActionList selectionVariant="single" role="listbox" aria-label="Pick a market" className="am-list">
            {many.map((m) => (
              <ActionList.Item
                key={m.slug}
                selected={m.slug === found?.chosen}
                onSelect={() => setFound((f) => (f ? { ...f, chosen: m.slug, fresh: false } : f))}
              >
                {smartQuotes(m.question)}
                <ActionList.TrailingVisual>
                  <MarketState m={m} />
                </ActionList.TrailingVisual>
              </ActionList.Item>
            ))}
          </ActionList>
        </div>
      )}
      {chosen && (
        <div key={chosen.slug} className="am-market ro-enter">
          <p className="am-q">{smartQuotes(chosen.question)}</p>
          <div className="am-meta">
            <MarketState m={chosen} />
          </div>
          <Action m={chosen} fresh={found?.fresh ?? false} onResolved={() => void lookAgain()} />
        </div>
      )}
    </div>
  );
}
