import { Underline } from "../../components/ui";
import type { MarketIndexEntry, Topic } from "../../types";
import { TOPICS, inTopic } from "./ranking";

/** The topics as text tabs on the Markets title's line, each with how many of `markets` it holds. */
export function Topics({ topic, markets, onPick }: { topic: Topic | null; markets: MarketIndexEntry[]; onPick: (t: Topic | null) => void }) {
  return (
    <nav className="mk-topics" aria-label="Topics">
      {[{ id: null, label: "All" }, ...TOPICS].map(({ id, label }) => (
        <a
          key={label}
          href={id ? `#/?topic=${id}` : "#/"}
          aria-current={id === topic ? "page" : undefined}
          onClick={(e) => {
            if (e.metaKey || e.ctrlKey || e.shiftKey) return; // a tab of its own
            e.preventDefault();
            onPick(id);
          }}
        >
          <span className="mk-topic-name" data-name={label}>
            {label}
          </span>
          <span className="mk-topic-n tabular">{inTopic(markets, id).length}</span>
        </a>
      ))}
      <Underline />
    </nav>
  );
}
