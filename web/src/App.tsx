import { Component, Suspense, lazy, useEffect, useLayoutEffect, useRef, useState, type ComponentType, type ErrorInfo, type ReactNode } from "react";
import { BaseStyles, Button, LinkButton, SkeletonBox } from "@primer/react";
import { ThemeProvider } from "@primer/react/next";
import { href, redirectOldPaths, useRoute } from "./lib/router";
import { useTheme } from "./lib/theme";
import { useIndex } from "./lib/data";
import { ANNOUNCER_ID } from "./lib/announce";
import { SiteHeader } from "./components/SiteHeader";
import { SiteFooter } from "./components/SiteFooter";
import { ErrorNote } from "./components/ui";
import { TopProgress } from "./components/TopProgress";
import { useDelayed } from "./lib/motion";
import { trackLoad, useLoading } from "./lib/progress";
import { Home } from "./views/Home";
import { NotFound } from "./views/NotFound";

const SITE = "Rigged Outcomes";

// Every section after the home page is its own chunk: the landing page ships
// only what it draws, and the rest is fetched during idle time right after
// first paint (see `preloadRoutes`), so navigating later needs no round-trip.
//
// `React.lazy` alone would still flash the Suspense fallback for a frame the
// first time a route renders, even with its chunk in cache. `routeChunk`
// renders the component directly once its module has resolved and only
// suspends on a genuinely cold load; the choice is fixed per mount so a page
// never remounts (and loses its state) while in use. Only that cold load,
// which a render is waiting on, shows the top bar; the idle preload doesn't.
function routeChunk<P extends object>(load: () => Promise<ComponentType<P>>) {
  let ready: ComponentType<P> | null = null;
  let promise: Promise<ComponentType<P>> | null = null;
  const preload = () =>
    (promise ??= load().then(
      (c) => (ready = c),
      (e: unknown) => {
        promise = null; // a failed fetch (offline, mid-deploy) is retried on the next render
        throw e;
      },
    ));
  const Lazy = lazy(() => trackLoad(preload()).then((c) => ({ default: c }))) as unknown as ComponentType<P>;
  const Route = (props: P) => {
    const [C] = useState(() => ready ?? Lazy);
    return <C {...props} />;
  };
  return { Route, preload };
}

const market = routeChunk(() => import("./views/MarketPage").then((m) => m.MarketPage));
const { Route: MarketPage } = market;
const watchlist = routeChunk(() => import("./views/WatchlistPage").then((m) => m.WatchlistPage));
const { Route: WatchlistPage } = watchlist;

function preloadRoutes() {
  const run = () => {
    market.preload().catch(() => {});
    watchlist.preload().catch(() => {});
  };
  if (typeof window.requestIdleCallback === "function") {
    const id = window.requestIdleCallback(run, { timeout: 4000 });
    return () => window.cancelIdleCallback(id);
  }
  const id = window.setTimeout(run, 1500);
  return () => window.clearTimeout(id);
}

/**
 * A deploy while a tab is open changes the chunk hashes, so the next route's
 * chunk 404s. Vite reports that as `vite:preloadError`; reload once to pick up
 * the new index. A second failure on the same URL falls through to the
 * ViewBoundary's error note instead of looping.
 */
function reloadOnStaleChunk() {
  const again = () => window.location.reload();
  const onError = (e: Event) => {
    // offline, a reload would lose the page: it waits for the connection (Vite never asks twice for a stylesheet that failed)
    if (!navigator.onLine) return window.addEventListener("online", again, { once: true });
    const key = "ro-chunk-reload";
    try {
      if (sessionStorage.getItem(key) === window.location.href) return;
      sessionStorage.setItem(key, window.location.href);
    } catch {
      return;
    }
    e.preventDefault();
    window.location.reload();
  };
  window.addEventListener("vite:preloadError", onError);
  return () => window.removeEventListener("vite:preloadError", onError);
}

/**
 * Keeps a crash in one view from unmounting the whole app (header, footer and
 * routing included). Clears itself when `resetKey` (the route) changes, so
 * navigating away — or browser Back — recovers without a reload. A route
 * chunk that fails to download lands here too (the Reload button fetches it).
 */
class ViewBoundary extends Component<{ resetKey: string; children: ReactNode }, { error: Error | null; key: string }> {
  state = { error: null as Error | null, key: this.props.resetKey };

  static getDerivedStateFromError(error: unknown) {
    return { error: error instanceof Error ? error : new Error(String(error)) };
  }

  static getDerivedStateFromProps(props: { resetKey: string }, state: { error: Error | null; key: string }) {
    return props.resetKey !== state.key ? { error: null, key: props.resetKey } : null;
  }

  componentDidCatch(error: unknown, info: ErrorInfo) {
    console.error("View crashed:", error, info.componentStack);
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="container">
        <ErrorNote error={this.state.error} title="This view hit an error.">
          <LinkButton variant="primary" href={href.home()}>
            All markets
          </LinkButton>
          <Button onClick={() => window.location.reload()}>Reload</Button>
        </ErrorNote>
      </div>
    );
  }
}

/** Shown while a route's code loads, once the wait outlasts --ro-delay-pending. */
function PageSkeleton() {
  const show = useDelayed(true);
  if (!show) return null;
  return (
    <div className="container ro-page-skeleton" aria-hidden="true">
      <SkeletonBox height="2rem" width="min(36rem, 80%)" />
      <SkeletonBox height="0.75rem" width="min(20rem, 50%)" />
      <SkeletonBox className="ro-page-skeleton-body" height="20rem" />
    </div>
  );
}

/** <main>, busy while a tracked load runs. Its own component, so the bar's changes don't re-render the page. */
function Main({ children }: { children: ReactNode }) {
  const loading = useLoading();
  return (
    <main id="main" className="site-main" tabIndex={-1} aria-busy={loading || undefined}>
      {children}
    </main>
  );
}

const VIEW_NAME = { traders: "Flagged traders", score: "Insider score" } as const;

/** Primer's theme context (lib/theme.ts styles the page through <html>). Its own component, so a theme change re-renders it and not the page. */
function Theme({ children }: { children: ReactNode }) {
  const { pref } = useTheme();
  return (
    <ThemeProvider colorMode={pref === "system" ? "auto" : pref} dayScheme="light" nightScheme="dark" contextOnly>
      {children}
    </ThemeProvider>
  );
}

export default function App() {
  const route = useRoute();
  // Loaded once for the whole session (newer once a market added from the Watchlist is up): home grid,
  // market header, titles.
  const index = useIndex();

  const page = route.page;
  const name = route.page === "market" ? route.name : null;
  const view = route.page === "market" ? route.view : null;
  const marketTitle = name ? index.data?.markets.find((m) => m.name === name)?.title : undefined;

  useEffect(() => {
    if (page === "home") document.title = `${SITE} · Insider trading and whale winnings`;
    else if (page === "market")
      document.title = marketTitle
        ? [marketTitle, view && view !== "timeline" ? VIEW_NAME[view] : null, SITE].filter(Boolean).join(" · ")
        : index.status === "ready"
          ? `Market not found · ${SITE}`
          : SITE;
    else if (page === "watchlist") document.title = `Watchlist · ${SITE}`;
    else document.title = `Page not found · ${SITE}`;
  }, [page, view, marketTitle, index.status]);

  useEffect(preloadRoutes, []);
  useEffect(() => {
    redirectOldPaths();
    window.addEventListener("hashchange", redirectOldPaths);
    return () => window.removeEventListener("hashchange", redirectOldPaths);
  }, []);
  useEffect(reloadOnStaleChunk, []);

  // Scroll to top when the page or market changes (not when switching views
  // within a market); coming back home or to the Watchlist restores where the visitor left off.
  const scrollKey =
    route.page === "market"
      ? `m/${route.name}`
      : route.page === "notfound"
        ? `404${route.path}`
        : route.page;
  const routeKey = route.page === "market" ? `${scrollKey}/${route.view}` : scrollKey;
  const prev = useRef({ scroll: scrollKey, route: routeKey });
  /** How far down the Watchlist and each of home's topics were left, and the topic home showed last. */
  const left = useRef({ y: new Map<string, number>(), topic: "" });
  const topic = route.page === "home" ? (route.query.topic ?? "") : null;
  const list = topic === null ? (route.page === "watchlist" ? "watchlist" : null) : `home/${topic}`;

  useEffect(() => {
    if (list === null) return;
    if (topic !== null) left.current.topic = topic;
    const onScroll = () => {
      left.current.y.set(list, window.scrollY);
    };
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, [list, topic]);

  useLayoutEffect(() => {
    const from = prev.current;
    if (from.route === routeKey) return;
    prev.current = { scroll: scrollKey, route: routeKey };
    const active = document.activeElement;
    const kept = active && active !== document.body && active.isConnected;

    if (from.scroll === scrollKey) {
      // Only the market's view changed: Back or Forward unmounted what had focus, so land on the current tab.
      if (!kept)
        document.querySelector<HTMLElement>('nav[aria-label="Market views"] li:not([aria-hidden="true"]) > [aria-current="page"], nav[aria-label="Market views"] [data-component="overflow-menu-button"][data-current="true"]')?.focus({ preventScroll: true });
      return;
    }

    const { y, topic: lastTopic } = left.current;
    // "All markets" out of a topic: that list's depth means nothing in All, which opens at its tabs.
    const atTabs = topic === "" && lastTopic !== "" && (y.get(`home/${lastTopic}`) ?? 0) > 0;
    if (atTabs) document.getElementById("markets")?.scrollIntoView({ block: "start", behavior: "instant" });
    else window.scrollTo({ top: (list && y.get(list)) || 0, behavior: "instant" });
    // The link that was activated (a card, "All markets") is gone, so focus
    // fell to <body>. Move it to the new page's heading so keyboard and
    // screen-reader users land on, and hear, the new page. A control that stays
    // mounted keeps its focus, except the header's links, which stay mounted
    // while the page under them changes.
    if (kept && !active.closest(".site-header")) return;
    // Back home from a market: the card the visitor left from, where the restored scroll shows it.
    if (scrollKey === "home" && !atTabs && from.scroll.startsWith("m/")) {
      const card = document.querySelector<HTMLElement>(`#mc-${CSS.escape(from.scroll.slice(2))}-title a`);
      if (card) {
        card.focus({ preventScroll: true });
        return;
      }
    }
    const main = document.getElementById("main");
    if (!main) return;
    const focusOn = (target: HTMLElement) => {
      if (!target.hasAttribute("tabindex")) target.setAttribute("tabindex", "-1");
      target.focus({ preventScroll: true });
    };
    const h1 = main.querySelector<HTMLElement>(atTabs ? "#markets-title" : "h1");
    if (h1) {
      focusOn(h1);
      return;
    }
    // No heading yet (a route chunk or the page's data is still loading):
    // park focus on <main> and move it to the heading once one appears,
    // unless the visitor has moved on to something else meanwhile.
    focusOn(main);
    const mo = new MutationObserver(() => {
      const heading = main.querySelector<HTMLElement>("h1");
      if (!heading) return;
      mo.disconnect();
      const now = document.activeElement;
      if (now === main || now === document.body || !now) focusOn(heading);
    });
    mo.observe(main, { childList: true, subtree: true });
    return () => mo.disconnect();
  }, [routeKey, scrollKey]);

  const focusMain = () => {
    const main = document.getElementById("main");
    main?.focus();
    main?.scrollIntoView();
  };

  return (
    <Theme>
      <BaseStyles className="app">
        <button type="button" className="skip-link" onClick={focusMain}>
          Skip to content
        </button>
        <SiteHeader />
        <TopProgress />
        <Main>
          <ViewBoundary resetKey={routeKey}>
            <Suspense fallback={<PageSkeleton />}>
              {route.page === "home" ? (
                <Home index={index} />
              ) : route.page === "market" ? (
                <MarketPage name={route.name} view={route.view} index={index} />
              ) : route.page === "watchlist" ? (
                <WatchlistPage />
              ) : (
                <NotFound />
              )}
            </Suspense>
          </ViewBoundary>
        </Main>
        <SiteFooter />
        {/* What `announce` speaks through: filled and emptied outside React. */}
        <div id={ANNOUNCER_ID} className="visually-hidden" role="status" aria-live="polite" />
      </BaseStyles>
    </Theme>
  );
}
