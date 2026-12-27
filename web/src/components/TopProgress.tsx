import { useEffect, useState } from "react";
import { duration, useDelayed } from "../lib/motion";
import { useLoading } from "../lib/progress";
import "./top-progress.css";

type State = "idle" | "loading" | "done";

/** A thin bar across the top while a tracked load outlasts --ro-delay-progress; it fills and fades once it lands. */
export function TopProgress() {
  const late = useDelayed(useLoading(), "--ro-delay-progress");
  const [state, setState] = useState<State>("idle");

  useEffect(() => {
    if (late) setState("loading");
    else setState((s) => (s === "loading" ? "done" : s));
  }, [late]);

  useEffect(() => {
    if (state !== "done") return;
    const timer = window.setTimeout(() => setState("idle"), duration("--ro-duration-close"));
    return () => window.clearTimeout(timer);
  }, [state]);

  return <div className="ro-progress" data-state={state} aria-hidden="true" />;
}
