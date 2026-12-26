// Timeline markers ("at this time, this happened") beyond the ones export.py
// takes from markets.json. Any visitor can add one: the site's API keeps it
// (lib/api.ts) and everyone sees it. Whoever added a marker can remove it for
// 24 hours (this browser keeps its undo token). A model may add them later
// (source "ai"). A page
// left open asks for the market's markers again every minute while it is in
// view (and when it comes back into view), so others' markers and removals
// show by themselves. A marker added here shows at once, and comes off again
// if the API refuses it. One the API can't take right now (it doesn't
// answer) stays, kept
// in this browser, then sent once the API takes it (when the page asks again,
// every half minute while one waits, or when the browser is back online). With
// no API in the build the editor keeps markers in this browser.
import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { AnchoredOverlay, Button, IconButton, SkeletonBox, TextInput, Tooltip } from "@primer/react";
import { XIcon } from "@primer/octicons-react";
import { InlineError } from "../../components/ui";
import { duration, useDelayed, useExit } from "../../lib/motion";
import type { AddedEvent, MarketData, MarketEvent } from "../../types";
import { dayAfter, fmtT, torontoDay } from "../../lib/format";
import { OFFLINE, WORDS, apiConfigured, apiGet, apiSend, dropUndo, localMarkers, saveUndo, setLocalMarkers, undoOf, type Marker } from "../../lib/api";
import { byTime, merged, unsent, type Waiting } from "../../lib/retry";
import "./events.css";

const MAX_LABEL = 40;

/**
 * The market with its added markers merged into timeline.events (by time).
 * Markers outside `bounds` (the market's own span) are left out, so none can
 * stretch the chart.
 */
export function withAddedEvents(market: MarketData, added: AddedEvent[], bounds: readonly [number, number]): MarketData {
  const inside = added.filter((e) => e.t >= bounds[0] && e.t <= bounds[1]);
  if (!inside.length) return market;
  const events: MarketEvent[] = [...market.timeline.events, ...inside.map(({ t, label }) => ({ t, label }))].sort(
    (a, b) => a.t - b.t,
  );
  return { ...market, timeline: { ...market.timeline, events } };
}

/** "off": no API in the build (the markers are kept in this browser); "loading"; "ready": the API has answered. */
export type MarkerStatus = "off" | "loading" | "ready";

type MarkersReply = { listed: boolean; markers: Marker[] };
type Kept = { events: AddedEvent[] };

/** This page's markers per market as the API last gave them, so switching views shows them at once (the dev server's only copy without an API). */
const session = new Map<string, Kept>();
/** Markers added here that the API is taking now, per market: shown at once, taken off again if it refuses one. */
const adding = new Map<string, Waiting[]>();

/** how often a page in view asks for its market's markers again; every PENDING_MS while one of its own waits to be sent */
const REFRESH_MS = 60_000;
const PENDING_MS = 30_000;

const fromMarker = (m: Marker): AddedEvent => ({ id: m.id, t: m.t, label: m.label, source: m.source, created_at: m.created_at });
const waiting = (name: string) => localMarkers<Waiting>(name).filter((e) => typeof e?.id === "string" && e.id.startsWith("ev_"));

export type AddedEvents = {
  events: AddedEvent[];
  status: MarkerStatus;
  /** add a marker; an error in words, or null once it is added */
  add: (t: number, label: string, slot?: HTMLElement | null) => Promise<string | null>;
  /** remove one of this browser's markers; an error in words, or null once it is gone */
  remove: (id: string) => Promise<string | null>;
  /** this browser added it, less than 24 hours ago */
  canRemove: (id: string) => boolean;
};

export function useAddedEvents(name: string): AddedEvents {
  const first = (): { name: string; status: MarkerStatus } & Kept => {
    if (!apiConfigured) return { name, status: "off", events: session.get(name)?.events ?? localMarkers<AddedEvent>(name) };
    const kept = session.get(name);
    return { name, status: kept ? "ready" : "loading", events: merged(kept?.events ?? [], waiting(name)) };
  };
  const [state, setState] = useState(first);
  const current = state.name === name ? state : first();
  // the API's markers for this market as last given, which the waiting ones join
  const api = useRef<AddedEvent[]>(session.get(name)?.events ?? []);

  /** Show the API's markers (`next`, or the last ones) with this browser's waiting ones. */
  const show = (next?: Kept) => {
    if (next) {
      session.set(name, next);
      api.current = next.events;
    }
    setState({ name, status: "ready", events: merged(api.current, [...waiting(name), ...(adding.get(name) ?? [])]) });
  };

  useEffect(() => {
    if (!apiConfigured) {
      setState({ name, status: "off", events: session.get(name)?.events ?? localMarkers<AddedEvent>(name) });
      return;
    }
    api.current = session.get(name)?.events ?? [];
    setState(first());
    let live = true;
    let asked = 0;
    let sending = false;

    /** Send this browser's waiting markers, oldest first; one the API can't take now leaves the rest waiting too. */
    const send = async () => {
      const today = torontoDay();
      for (const e of waiting(name)) {
        if (!live) return;
        if (e.after && e.after > today) continue;
        const r = await apiSend<{ marker: Marker; undo: string }>("POST", "/api/markers", { market: name, t: e.t, label: e.label }, { bot: "marker" });
        const rest = waiting(name).filter((x) => x.id !== e.id);
        if (r.ok && r.data?.marker) {
          if (typeof r.data.undo === "string") saveUndo(r.data.marker.id, r.data.undo);
          setLocalMarkers(name, rest);
          const m = fromMarker(r.data.marker);
          api.current = [...api.current.filter((x) => x.id !== m.id), m].sort(byTime);
          session.set(name, { events: api.current });
        } else {
          const next = unsent(r.ok ? null : r.code);
          if (next === "drop") setLocalMarkers(name, rest);
          else {
            if (next === "tomorrow") setLocalMarkers(name, [...rest, { ...e, after: dayAfter(today) }]);
            break;
          }
        }
        if (live) show();
      }
    };

    const load = async () => {
      asked = Date.now();
      const r = await apiGet<MarkersReply>(`/api/markers?market=${encodeURIComponent(name)}`);
      // no answer: the button shows with the kept markers; not listed: what shows stays. The next ask tries again
      if (!r) {
        if (live) show();
        return;
      }
      if (!live || r.listed !== true || !Array.isArray(r.markers)) return;
      show({ events: r.markers.map(fromMarker).sort(byTime) });
      if (!sending && waiting(name).length) {
        sending = true;
        await send().finally(() => (sending = false));
      }
    };

    void load();
    const due = () => (waiting(name).length ? PENDING_MS : REFRESH_MS) - 1000;
    const tick = () => {
      if (!document.hidden && Date.now() - asked >= due()) void load();
    };
    const back = () => {
      if (!document.hidden && Date.now() - asked >= 5000) void load();
    };
    const timer = window.setInterval(tick, 5000);
    document.addEventListener("visibilitychange", back);
    window.addEventListener("online", back);
    window.addEventListener("focus", back);
    return () => {
      live = false;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", back);
      window.removeEventListener("online", back);
      window.removeEventListener("focus", back);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [name]);

  /** A marker kept in this browser: with no API, its only copy; else one waiting to be sent. */
  const keepHere = (t: number, label: string) => {
    const e: Waiting = { id: `ev_${Date.now().toString(36)}`, t, label, source: "manual" };
    if (current.status === "off") {
      const events = [...current.events, e].sort(byTime);
      session.set(name, { events });
      setLocalMarkers(name, events.filter((x) => x.id.startsWith("ev_")));
      setState((s) => (s.name === name ? { ...s, events } : s));
    } else {
      setLocalMarkers(name, [...waiting(name), e]);
      show();
    }
    return null;
  };

  const add = async (t: number, label: string, slot?: HTMLElement | null): Promise<string | null> => {
    if (current.status === "off") return keepHere(t, label);
    const mine: Waiting = { id: `ev_${Date.now().toString(36)}`, t, label, source: "manual" };
    adding.set(name, [...(adding.get(name) ?? []), mine]);
    show();
    const r = await apiSend<{ marker: Marker; undo: string }>("POST", "/api/markers", { market: name, t, label }, { bot: "marker", slot });
    adding.set(name, (adding.get(name) ?? []).filter((x) => x !== mine));
    if (!r.ok && OFFLINE.has(r.code)) return keepHere(t, label);
    if (!r.ok || !r.data?.marker) {
      show();
      return r.ok ? WORDS.other : r.words;
    }
    if (typeof r.data.undo === "string") saveUndo(r.data.marker.id, r.data.undo);
    const m = fromMarker(r.data.marker);
    api.current = [...api.current.filter((e) => e.id !== m.id), m].sort(byTime);
    session.set(name, { events: api.current });
    show();
    return null;
  };

  const remove = async (id: string): Promise<string | null> => {
    if (current.status === "off") {
      const events = current.events.filter((e) => e.id !== id);
      session.set(name, { events });
      setLocalMarkers(name, events.filter((x) => x.id.startsWith("ev_")));
      setState((s) => (s.name === name ? { ...s, events } : s));
      return null;
    }
    if (id.startsWith("ev_")) {
      setLocalMarkers(name, waiting(name).filter((e) => e.id !== id));
      show();
      return null;
    }
    const undo = undoOf(id);
    if (!undo) return WORDS.not_yours;
    const r = await apiSend<null>("DELETE", `/api/markers/${encodeURIComponent(id)}`, undefined, { headers: { "x-undo": undo } });
    if (!r.ok && r.code !== "not_found") return r.words;
    dropUndo(id);
    api.current = api.current.filter((e) => e.id !== id);
    session.set(name, { events: api.current });
    show();
    return null;
  };

  const canRemove = (id: string) => current.status === "off" || id.startsWith("ev_") || undoOf(id) != null;

  return { events: current.events, status: current.status, add, remove, canRemove };
}

/* `t` is the US/Eastern wall clock read as UTC (types.ts), so a
   datetime-local value converts with UTC arithmetic and means Eastern time. */
const toInput = (t: number) => new Date(t * 1000).toISOString().slice(0, 16);
const fromInput = (v: string) => {
  const ms = Date.parse(`${v}:00Z`);
  return Number.isFinite(ms) ? Math.round(ms / 1000) : null;
};

/** The tag on a row: where the marker came from. */
const FROM: Record<AddedEvent["source"], string> = { manual: "added", ai: "AI" };

type Row = { key: string; t: number; label: string; from: string; id: string | null; closing?: boolean };

const sameAs = (r: { t: number; label: string }) => `${r.t}|${r.label}`;

/**
 * The rows on screen: `rows`, plus the ones that just left, kept (closing) until they finish collapsing. A row
 * replaced by its confirmed copy (same time and label, a new id) doesn't collapse.
 */
function settleRows(prev: Row[], rows: Row[]): Row[] {
  const keys = new Set(rows.map((r) => r.key));
  const here = new Set(rows.map(sameAs));
  const gone = prev.filter((r) => !keys.has(r.key) && (r.closing || !here.has(sameAs(r)))).map((r) => ({ ...r, closing: true }));
  return gone.length ? [...rows, ...gone].sort((a, b) => a.t - b.t) : rows;
}

function RemoveButton({ label, busy, errorId, onRemove }: { label: string; busy: boolean; errorId?: string; onRemove: (b: HTMLButtonElement) => void }) {
  return (
    <Button
      variant="invisible"
      size="small"
      className="tl-ev-remove"
      loading={useDelayed(busy)}
      aria-label={`Remove “${label}”`}
      aria-describedby={errorId}
      onClick={(e) => onRemove(e.currentTarget)}
    >
      Remove
    </Button>
  );
}

/**
 * The editor: the market's markers (the ones from markets.json, "original",
 * can't be removed here; a visitor's own, for 24 hours, can) and a form to
 * add one, its time starting at the replay playhead so scrubbing to a moment
 * and pressing Add marker is enough. Times stay inside `bounds`, the
 * market's span.
 */
export function EventsEditor({
  fixed,
  api,
  bounds,
  playhead,
}: {
  fixed: MarketEvent[];
  api: AddedEvents;
  bounds: readonly [number, number];
  playhead: () => number;
}) {
  const [open, setOpen] = useState(false);
  const [outside, setOutside] = useState(false);
  const { shown, closing } = useExit(open);
  const [label, setLabel] = useState("");
  const [when, setWhen] = useState("");
  /** the marker being sent (its time and label), or null */
  const [sending, setSending] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  /** the confirmed marker that flashes */
  const [flash, setFlash] = useState<string | null>(null);
  const [removing, setRemoving] = useState<ReadonlySet<string>>(new Set());
  const [rowErrors, setRowErrors] = useState<Readonly<Record<string, string>>>({});
  const anchor = useRef<HTMLButtonElement>(null);
  const labelInput = useRef<HTMLInputElement>(null);
  const slot = useRef<HTMLSpanElement>(null);
  const list = useRef<HTMLUListElement>(null);

  const rows = useMemo(
    () =>
      [
        ...fixed.map((e): Row => ({ key: `f${e.t}${e.label}`, t: e.t, label: e.label, from: "original", id: null })),
        ...api.events.map((e): Row => ({ key: e.id, t: e.t, label: e.label, from: FROM[e.source], id: e.id })),
      ].sort((a, b) => a.t - b.t),
    [fixed, api.events],
  );

  // Rows that leave stay through their collapse; settled during render, so no frame drops them early.
  const [onScreen, setOnScreen] = useState(rows);
  const [seen, setSeen] = useState("");
  const keys = rows.map((r) => r.key).join("\n");
  if (keys !== seen) {
    setSeen(keys);
    setOnScreen(settleRows(onScreen, rows));
  }
  const collapsing = onScreen.some((r) => r.closing);
  useEffect(() => {
    if (!collapsing) return;
    const timer = window.setTimeout(() => setOnScreen((s) => s.filter((r) => !r.closing)), duration("--ro-duration-close"));
    return () => window.clearTimeout(timer);
  }, [collapsing, onScreen]);

  useEffect(() => {
    if (!flash) return;
    const timer = window.setTimeout(() => setFlash(null), duration("--ro-duration-highlight"));
    return () => window.clearTimeout(timer);
  }, [flash]);

  const clamp = (t: number) => Math.min(bounds[1], Math.max(bounds[0], t));
  const close = (gesture: string) => {
    if (!open) return; // already fading out
    setOutside(gesture === "click-outside"); // focus stays where the visitor clicked
    setOpen(false);
  };

  const clean = label.trim().replace(/\s+/g, " ");
  const valid = clean !== "" && fromInput(when) != null;

  const add = async (e: FormEvent) => {
    e.preventDefault();
    const t = fromInput(when);
    if (sending || !clean || t == null) return; // one request per marker
    if (t < bounds[0] || t > bounds[1]) {
      setError(WORDS.bad_time);
      return;
    }
    const mine = sameAs({ t, label: clean });
    setSending(mine);
    setError(null);
    const err = await api.add(t, clean, slot.current);
    setSending(null);
    if (err) {
      setError(err);
      return;
    }
    setLabel("");
    setFlash(mine);
    labelInput.current?.focus();
  };

  const remove = async (r: Row, button: HTMLButtonElement) => {
    if (!r.id || removing.has(r.key)) return;
    setRemoving((s) => new Set(s).add(r.key));
    setRowErrors(({ [r.key]: _, ...rest }) => rest);
    const err = await api.remove(r.id);
    setRemoving((s) => {
      const next = new Set(s);
      next.delete(r.key);
      return next;
    });
    if (err) {
      setRowErrors((m) => ({ ...m, [r.key]: err }));
      return;
    }
    const focused = document.activeElement;
    if (focused !== button && focused !== document.body) return;
    const all = [...(list.current?.querySelectorAll<HTMLButtonElement>("button.tl-ev-remove") ?? [])];
    const next = all.slice(all.indexOf(button) + 1).find((b) => !b.closest(".is-closing"));
    (next ?? labelInput.current)?.focus();
  };

  const pending = useDelayed(sending != null);
  if (api.status === "loading") return <SkeletonBox width="var(--base-size-80)" height="var(--base-size-24)" />;

  return (
    <AnchoredOverlay
      open={shown}
      onOpen={() => {
        setWhen(toInput(clamp(playhead())));
        setError(null);
        setOutside(false);
        setOpen(true);
      }}
      onClose={close}
      anchorRef={anchor}
      renderAnchor={(props) => (
        <Tooltip text="Add a marker: what happened, and when (ET)" type="description" direction="n">
          <Button {...props} ref={anchor} aria-haspopup="dialog" size="small" count={rows.length > 0 ? rows.length : undefined}>
            Events
          </Button>
        </Tooltip>
      )}
      align="end"
      width="large"
      className={closing ? "ro-overlay tl-ev-overlay is-closing" : "ro-overlay tl-ev-overlay"}
      focusTrapSettings={closing ? { disabled: true } : { initialFocusRef: labelInput }}
      focusZoneSettings={{ disabled: true }}
      overlayProps={{
        role: "dialog",
        "aria-label": "Timeline events",
        initialFocusRef: labelInput,
        preventFocusOnClose: outside,
      }}
    >
      <div className="tl-ev-box">
        <div className="tl-ev-head">
          <h2 className="tl-ev-title">Events</h2>
          <IconButton icon={XIcon} variant="invisible" size="small" aria-label="Close" onClick={() => close("close")} />
        </div>

        {/* noValidate: a time outside the market's span gets this page's words, not the browser's bubble */}
        <form className="tl-ev-form" onSubmit={add} noValidate>
          <div className="tl-ev-field">
            <label className="tl-ev-field-label" htmlFor="tl-ev-label">
              What happened
            </label>
            <TextInput
              id="tl-ev-label"
              ref={labelInput}
              block
              className="ro-field"
              type="text"
              enterKeyHint="done"
              autoComplete="off"
              maxLength={MAX_LABEL}
              placeholder="e.g. Strikes reported"
              value={label}
              aria-describedby={error ? "tl-ev-error" : undefined}
              onChange={(e) => {
                setLabel(e.target.value);
                setError(null);
              }}
            />
          </div>
          <div className="tl-ev-field">
            <label className="tl-ev-field-label" htmlFor="tl-ev-when">
              When (ET)
            </label>
            <TextInput
              id="tl-ev-when"
              block
              className="ro-field"
              type="datetime-local"
              enterKeyHint="done"
              autoComplete="off"
              min={toInput(bounds[0])}
              max={toInput(bounds[1])}
              value={when}
              aria-describedby={error ? "tl-ev-error" : undefined}
              onChange={(e) => {
                setWhen(e.target.value);
                setError(null);
              }}
            />
          </div>
          <div className="tl-ev-actions">
            <Button variant="invisible" size="small" className="tl-ev-replay" onClick={() => setWhen(toInput(clamp(playhead())))}>
              Use replay time
            </Button>
            <Button type="submit" variant="primary" size="small" loading={pending} disabled={!valid}>
              Add marker
            </Button>
          </div>
        </form>

        <span className="ts-slot" ref={slot} />
        {error && <InlineError id="tl-ev-error">{error}</InlineError>}

        {onScreen.length > 0 && (
          <ul className="tl-ev-list" ref={list} aria-label="Markers on this timeline">
            {onScreen.map((r) => {
              const err = r.closing ? undefined : rowErrors[r.key];
              // the marker being sent isn't removable until the API has it
              const own = r.id != null && api.canRemove(r.id) && sending !== sameAs(r);
              const cls = r.closing ? "tl-ev-row ro-expand is-closing" : r.id && flash === sameAs(r) ? "tl-ev-row ro-flash" : "tl-ev-row";
              return (
                <li key={r.key} className={cls} inert={r.closing}>
                  <span className="tl-ev-time tabular">{fmtT(r.t)}</span>
                  <span className="tl-ev-label" title={r.label}>
                    {r.label}
                  </span>
                  {own ? (
                    <RemoveButton label={r.label} busy={removing.has(r.key)} errorId={err ? `tl-ev-err-${r.key}` : undefined} onRemove={(b) => void remove(r, b)} />
                  ) : (
                    <span className="tl-ev-from">{r.from}</span>
                  )}
                  {err && <InlineError id={`tl-ev-err-${r.key}`}>{err}</InlineError>}
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </AnchoredOverlay>
  );
}
