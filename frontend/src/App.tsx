import { useCallback, useEffect, useRef, useState } from "react";
import { type SessionItem, fetchFilters, fetchProviders, fetchSessions } from "./api";
import { NewSessionDialog } from "./NewSessionDialog";
import { SessionRow } from "./SessionRow";
import { SettingsDialog } from "./SettingsDialog";
import { Stories } from "./Stories";
import { Thread } from "./Thread";
import { useLocalStorage } from "./useLocalStorage";

// Hash routing: #<provider>/<id>, or #stories for the job results screen.
function parseHash(): { provider: string; id: string } | null {
  const [provider, id] = window.location.hash.slice(1).split("/");
  if (provider === "stories") return null;
  return provider && id ? { provider, id } : null;
}

const PAGE = 50;

export function App() {
  const [route, setRoute] = useState(parseHash());
  const [items, setItems] = useState<SessionItem[]>([]);
  const [total, setTotal] = useState(0);
  const [q, setQ] = useState("");
  const [provider, setProvider] = useState("");
  const [repository, setRepository] = useState("");
  const [branch, setBranch] = useState("");
  const [limit, setLimit] = useState(PAGE);
  const [providers, setProviders] = useState<string[]>([]);
  const [filters, setFilters] = useState({ repos: [] as string[], branches: [] as string[] });
  const [error, setError] = useState("");
  const [dialog, setDialog] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [theme, setTheme] = useLocalStorage("theme", "dark");
  const [navOpen, setNavOpen] = useLocalStorage("navPanel", "open");

  useEffect(() => {
    const onHash = () => setRoute(parseHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);
  useEffect(() => {
    fetchProviders().then((p) => setProviders(p.providers.map((x) => x.id))).catch(() => undefined);
  }, []);

  // Only the newest request may update the list: an older response arriving late (a slow
  // earlier keystroke) must not overwrite the result the user is now looking at.
  const latest = useRef(0);
  const refresh = useCallback(() => {
    const mine = ++latest.current;
    fetchSessions({ q, provider, repository, branch, limit })
      .then((r) => {
        if (mine !== latest.current) return;
        setItems(r.items);
        setTotal(r.total);
        setError("");
      })
      .catch((e: Error) => setError(e.message));
    fetchFilters().then(setFilters).catch(() => undefined);
  }, [q, provider, repository, branch, limit]);

  // Refresh when a filter changes and every 10 s (the backend re-indexes on the same cadence).
  useEffect(() => {
    refresh();
    const timer = setInterval(refresh, 10000);
    return () => clearInterval(timer);
  }, [refresh]);

  const pinned = items.filter((i) => i.pinned);
  const others = items.filter((i) => !i.pinned);
  const row = (s: SessionItem) => (
    <SessionRow key={`${s.provider}:${s.id}`} s={s} onPinned={refresh}
      selected={route?.provider === s.provider && route.id === s.id} />
  );
  const showStories = window.location.hash === "#stories";

  return (
    <div className="shell">
      {navOpen === "open" ? (
        <nav>
          <div className="nav-head">
            <h2>Sessions <span className="count">{total}</span></h2>
            <button className="primary" data-testid="new-session-btn" onClick={() => setDialog(true)}>+ New</button>
          </div>
          <div className="nav-links">
            <a href="#stories" data-testid="stories-link" className={showStories ? "active" : ""}>Stories</a>
            <span className="spacer" />
            <button className="ghost" data-testid="settings-btn" title="Settings" onClick={() => setSettingsOpen(true)}>⚙</button>
            <button className="ghost" title="Toggle theme" onClick={() => setTheme(theme === "dark" ? "light" : "dark")}>{theme === "dark" ? "☾" : "☀"}</button>
            <button className="ghost" title="Collapse" onClick={() => setNavOpen("closed")}>«</button>
          </div>
          <input className="search" placeholder="Search all sessions…" value={q} onChange={(e) => { setQ(e.target.value); setLimit(PAGE); }} />
          <div className="filters">
            <select value={provider} onChange={(e) => setProvider(e.target.value)}>
              <option value="">All providers</option>
              {providers.map((p) => <option key={p}>{p}</option>)}
            </select>
            <select value={repository} onChange={(e) => setRepository(e.target.value)}>
              <option value="">All repos</option>
              {filters.repos.map((r) => <option key={r}>{r}</option>)}
            </select>
            <select value={branch} onChange={(e) => setBranch(e.target.value)}>
              <option value="">All branches</option>
              {filters.branches.map((b) => <option key={b}>{b}</option>)}
            </select>
          </div>
          {error && <div className="error">{error}</div>}
          <ul>
            {pinned.length > 0 && <li className="divider">Pinned ({pinned.length})</li>}
            {pinned.map(row)}
            {pinned.length > 0 && <li className="divider">Other sessions</li>}
            {others.map(row)}
            {items.length === 0 && <li className="empty">{q ? "No session matches that search." : "No sessions yet."}</li>}
            {items.length < total && <li className="more"><button onClick={() => setLimit(limit + PAGE)}>Load more…</button></li>}
          </ul>
        </nav>
      ) : (
        <button className="rail" onClick={() => setNavOpen("open")}>Sessions ({total})</button>
      )}
      {settingsOpen && <SettingsDialog onClose={() => setSettingsOpen(false)} />}
      {dialog && (
        <NewSessionDialog providers={providers} onClose={() => setDialog(false)}
          onCreated={(p, id) => { setDialog(false); window.location.hash = `${p}/${id}`; refresh(); }} />
      )}
      {!showStories && route ? (
        <section className="content flush">
          <Thread key={`${route.provider}/${route.id}`} provider={route.provider} id={route.id} onChanged={refresh} />
        </section>
      ) : (
        <section className="content">
          <div className="page">
            {showStories ? <Stories providers={providers} /> : <div className="empty big"><h3>Pick a session</h3><p>Choose one on the left, or press <b>+ New</b> to start one.</p></div>}
          </div>
        </section>
      )}
    </div>
  );
}
