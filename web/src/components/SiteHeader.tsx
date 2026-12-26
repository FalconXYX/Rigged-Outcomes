import { useId } from "react";
import { IconButton, UnderlineNav } from "@primer/react";
import { DeviceDesktopIcon, MarkGithubIcon, MoonIcon, SunIcon } from "@primer/octicons-react";
import { href, useRoute } from "../lib/router";
import { resolveTheme, useTheme, type ThemePref } from "../lib/theme";
import { AddMarket } from "./AddMarket";
import "./shell.css";

export const REPO_URL = "https://github.com/FalconXYX/Rigged-Outcomes";
export const SITE_URL = "https://parthjain.ca";

/** Gradient tile with a flat line that breaks upward: the bet before the news. */
export function BrandMark({ size = 24 }: { size?: number }) {
  // useId output contains ":" / "«": strip to a plain fragment id for url(#…).
  const id = `bm${useId().replace(/[^a-zA-Z0-9_-]/g, "")}`;
  return (
    <svg className="brand-mark" width={size} height={size} viewBox="0 0 32 32" aria-hidden>
      <defs>
        <linearGradient id={id} x1="0" y1="0" x2="32" y2="32" gradientUnits="userSpaceOnUse">
          <stop offset="0" style={{ stopColor: "var(--brand-red)" }} />
          <stop offset="1" style={{ stopColor: "var(--brand-indigo)" }} />
        </linearGradient>
      </defs>
      <rect width="32" height="32" rx="4" style={{ fill: `url(#${id})` }} />
      <path className="brand-mark-ink" d="M6.5 22.5h7l2.6-2.6 2.4 2.1 5.2-9.5" />
      <circle className="brand-mark-dot" cx="24.5" cy="10" r="2.6" />
    </svg>
  );
}

const THEME_LABEL: Record<ThemePref, string> = { system: "System", light: "Light", dark: "Dark" };
const THEME_ICON = { system: DeviceDesktopIcon, light: SunIcon, dark: MoonIcon } as const;

function ThemeToggle() {
  const { pref, resolved, next, cycle } = useTheme();
  // `next` is always the opposite of what's on screen ("system" when the OS already asks for it).
  const target = next === "system" ? `${resolveTheme("system")} (follow system)` : next;
  const label = `Theme: ${THEME_LABEL[pref]}${pref === "system" ? ` (${resolved})` : ""}. Switch to ${target}.`;
  return <IconButton variant="invisible" icon={THEME_ICON[pref]} aria-label={label} onClick={cycle} />;
}

export function SiteHeader() {
  const page = useRoute().page;
  return (
    <header className="site-header">
      <div className="container site-header-inner">
        <a className="brand" href={href.home()} aria-label="Rigged Outcomes, all markets">
          <BrandMark />
          <span className="brand-name">Rigged Outcomes</span>
        </a>
        <UnderlineNav className="site-nav" variant="flush" aria-label="Pages">
          <UnderlineNav.Item href={href.home()} aria-current={page === "home" || page === "market" ? "page" : undefined}>
            Markets
          </UnderlineNav.Item>
          <UnderlineNav.Item href={href.watchlist()} aria-current={page === "watchlist" ? "page" : undefined}>
            Watchlist
          </UnderlineNav.Item>
        </UnderlineNav>
        <div className="site-actions">
          {page === "home" && <AddMarket />}
          <IconButton
            as="a"
            className="site-gh"
            variant="invisible"
            icon={MarkGithubIcon}
            aria-label="Source code on GitHub"
            href={REPO_URL}
            target="_blank"
            rel="noopener noreferrer"
          />
          <ThemeToggle />
        </div>
      </div>
    </header>
  );
}
