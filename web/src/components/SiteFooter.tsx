import { Link } from "@primer/react";
import { MarkGithubIcon } from "@primer/octicons-react";
import { BrandMark, REPO_URL, SITE_URL } from "./SiteHeader";
import { useRoute } from "../lib/router";
import "./shell.css";

/**
 * One ruled strip: brand · data note · author + repo. The data note is about
 * the market pages' data (times in ET); the watchlist reads the news as well
 * as Polymarket and gives its own sources, so it leaves it out.
 */
export function SiteFooter() {
  const stats = useRoute().page !== "watchlist";
  return (
    <footer className="site-footer">
      <div className="container site-footer-inner">
        <span className="footer-brand">
          <BrandMark size={16} />
          Rigged Outcomes
        </span>
        {stats && <span>Data: Polymarket Data API v2 + Gamma · times ET</span>}
        <span className="footer-links">
          <span>
            Built by{" "}
            <Link muted href={SITE_URL}>
              Parth Jain
            </Link>
          </span>
          <span aria-hidden>·</span>
          <Link muted className="footer-gh" href={REPO_URL} target="_blank" rel="noopener noreferrer">
            <MarkGithubIcon size={12} />
            GitHub
            <span className="visually-hidden"> (opens in a new tab)</span>
          </Link>
        </span>
      </div>
    </footer>
  );
}
