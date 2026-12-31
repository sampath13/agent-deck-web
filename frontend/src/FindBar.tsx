import type { useFind } from "./useFind";

// The search box in the frozen header: count, where the match is, previous/next, close.
export function FindBar({ find }: { find: ReturnType<typeof useFind> }) {
  const { query, setQuery, matches, index, current, move, close } = find;
  return (
    <div className="find-bar" data-testid="find-bar" role="search">
      <input
        autoFocus data-testid="find-input" placeholder="Search this session…" aria-label="Search this session" value={query}
        onChange={(e) => setQuery(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter") { e.preventDefault(); move(e.shiftKey ? -1 : 1); }
          if (e.key === "Escape") { e.stopPropagation(); close(); } // Esc must not also fold the side panel
        }}
      />
      <span className="find-count" data-testid="find-count" aria-live="polite">
        {!query.trim() ? "" : matches.length ? `${index + 1} of ${matches.length}` : "No matches"}
      </span>
      <span className="dim find-where" data-testid="find-where">{current?.where}</span>
      <button className="ghost" data-testid="find-prev" title="Previous (Shift+Enter)" disabled={!matches.length} onClick={() => move(-1)}>↑</button>
      <button className="ghost" data-testid="find-next" title="Next (Enter)" disabled={!matches.length} onClick={() => move(1)}>↓</button>
      <button className="ghost" data-testid="find-close" title="Close (Esc)" onClick={close}>✕</button>
    </div>
  );
}
