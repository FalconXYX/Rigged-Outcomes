import type { ReactNode } from "react";
import { LinkButton } from "@primer/react";
import { href } from "../lib/router";
import "../components/shell.css";

export function NotFound({ title = "Page not found", children }: { title?: string; children?: ReactNode }) {
  return (
    <section className="container notfound" aria-labelledby="notfound-title">
      <div className="notfound-code" aria-hidden>
        404
      </div>
      <h1 id="notfound-title">{title}</h1>
      <p>{children ?? "Every market is on the home page."}</p>
      <LinkButton variant="primary" href={href.home()}>
        All markets
      </LinkButton>
    </section>
  );
}
