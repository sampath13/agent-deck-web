import { type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { type SessionDetail, fetchDetail, fetchVersion, setPinned } from "./api";
import { Control } from "./Control";
import { SubagentContext, Turns } from "./Conversation";
import { DetailsPanel } from "./DetailsPanel";
import { FindBar } from "./FindBar";
import { FindContext } from "./findContext";
import { compactNumber, folderName, relativeTime, shortId } from "./format";
import { LiveBadge, liveState } from "./LiveBadge";
import { type Focus, SidePanel } from "./SidePanel";
import { clampSide, defaultSide } from "./sideSizing";
import { subagentCalls, subagentsByCall } from "./subagents";
import { paintHighlights } from "./highlight";
import { useFind } from "./useFind";
import { useHeldSession } from "./useHeldSession";
import { useLocalStorage } from "./useLocalStorage";

// Frozen header: live badge, permission chip, summary (2 lines at most), one line of meta, and the
// action row. One sticky element holds all of it, so the row always sits flush under the title,
// whatever height the title wraps to (no pixel offsets to keep in sync).
function StickyTitle({ detail, mode, children }: { detail: SessionDetail; mode: string; children: ReactNode }) {
  const { session, status } = detail;
  const where = [session?.repository || (session?.cwd ? folderName(session.cwd) : ""), session?.branch && `@ ${session.branch}`].filter(Boolean).join(" ");
  const meta = [detail.id, where, session?.updated_at && relativeTime(session.updated_at), detail.source].filter(Boolean).join(" · ");
  return (
    <div className="sticky-title" data-testid="sticky-title">
      <h2 title={detail.id}>
        <LiveBadge state={liveState(status)} label={false} />
        {mode === "allow-all" && <span className="chip auto" data-testid="auto-chip" title="Allow all: only protected operations still ask you">⚡ Allow all · auto</span>}
        {status.owner === "cli" && <span className="chip cli" title="Open in a terminal or IDE">cli</span>}
        {session?.title || `Session ${shortId(detail.id)}`}
      </h2>
      <div className="meta" title={meta}>{meta}</div>
      {children}
    </div>
  );
}

// Export, pin, details toggle, count chips and the live-refresh switch.
function ActionRow(props: { detail: SessionDetail; refreshOn: boolean; onRefresh: (on: boolean) => void; onTogglePin: () => void; detailsOpen: boolean; onDetails: () => void; onFind: () => void }) {
  const { detail, refreshOn, onRefresh, onTogglePin, detailsOpen, onDetails, onFind } = props;
  const { stats, changes } = detail;
  const external = changes.external.length + changes.shell_writes.filter((w) => w.external).length;
  return (
    <div className="row-actions">
      <a className="btn" href={`/api/sessions/${detail.provider}/${detail.id}/export.md`}>Export .md</a>
      <button className={detail.pinned ? "on" : ""} onClick={onTogglePin} aria-pressed={detail.pinned}>📌 {detail.pinned ? "Pinned" : "Pin"}</button>
      <button data-testid="find-btn" title="Search this session (Cmd/Ctrl+F)" onClick={onFind}>🔎 Search</button>
      <button data-testid="details-btn" aria-expanded={detailsOpen} onClick={onDetails}>{detailsOpen ? "Hide details" : "Show details"}</button>
      {stats.subagents > 0 && <span className="chip" title="Subagents in this session">{stats.subagents} subagent{stats.subagents === 1 ? "" : "s"}</span>}
      {changes.files.length > 0 && <span className="chip">{changes.files.length} files changed</span>}
      {external > 0 && <span className="chip warn-pill" title="Writes to outside systems">{external} external write{external === 1 ? "" : "s"}</span>}
      <span className="spacer" />
      <label className="toggle-label" title="Keep this page up to date">
        <input type="checkbox" data-testid="live-toggle" checked={refreshOn} onChange={(e) => onRefresh(e.target.checked)} /> live refresh
      </label>
    </div>
  );
}

// Scrolling part of the header: the stats line and the details panel (both scroll with the conversation).
function ThreadHead({ detail }: { detail: SessionDetail }) {
  const { stats, changes } = detail;
  const line = [
    stats.cost_nano_aiu > 0 && `${(stats.cost_nano_aiu / 1e9).toFixed(2)} AIU`,
    `${stats.messages} calls`,
    `${compactNumber(stats.input_tokens)} in / ${compactNumber(stats.output_tokens)} out / ${compactNumber(stats.cache_read_tokens)} cache-read`,
    stats.models.join(", "),
  ].filter(Boolean).join(" · ");
  return (
    <div className="thread-head">
      <div className="stats" data-testid="header-stats" title="Totals include subagent work">{line}</div>
    </div>
  );
}

export function Thread({ provider, id, onChanged }: { provider: string; id: string; onChanged: () => void }) {
  const [detail, setDetail] = useState<SessionDetail | null>(null);
  const [error, setError] = useState("");
  const [refreshOverride, setRefreshOverride] = useState<boolean | null>(null); // null = on while live
  const { held: heldSession, view: start, refresh: refreshHeld } = useHeldSession(provider, id);
  // A failed start is not "held": it has its own bar with the reason (see StartBar).
  const held = start.kind === "starting" || start.kind === "ready";
  const mode = held ? heldSession?.mode ?? "" : "";
  const [detailsOpen, setDetailsOpen] = useState(false);
  const [sideSetting, setSideSetting] = useLocalStorage<string>("sidePanel", "closed"); // open | closed
  const [sideWidth, setSideWidth] = useLocalStorage<number>("sideWidth", 0); // 0 = the default width
  const [focus, setFocus] = useState<Focus>({ id: "", nonce: 0 });
  const find = useFind(detail?.thread.turns, detail?.thread.subagents);
  const searching = find.open && !!find.query.trim(); // while searching, new output must not move the page
  const mainRef = useRef<HTMLDivElement>(null);
  const layoutRef = useRef<HTMLDivElement>(null);

  const load = useCallback(() => {
    refreshHeld();
    fetchDetail(provider, id).then((d) => { setDetail(d); setError(""); }).catch((e: Error) => setError(e.message));
  }, [provider, id, refreshHeld]);

  useEffect(() => { setDetail(null); load(); }, [load]);

  const isLive = !!detail && (detail.status.live || detail.status.working || held);
  const refreshOn = refreshOverride ?? isLive;

  // While live refresh is on: a cheap version check every 5 s, reload when it changes.
  useEffect(() => {
    if (!refreshOn || !detail) return;
    const timer = setInterval(() => {
      fetchVersion(provider, id).then((v) => v.version !== detail.version && load()).catch(() => undefined);
    }, 5000);
    return () => clearInterval(timer);
  }, [refreshOn, detail, provider, id, load]);

  // Esc closes the details panel.
  useEffect(() => {
    if (!detailsOpen) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setDetailsOpen(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [detailsOpen]);

  // A session a terminal holds becomes available again when the terminal exits: notice it.
  const readOnly = detail?.status.owner === "cli";
  useEffect(() => {
    if (!readOnly) return;
    const timer = setInterval(load, 5000);
    return () => clearInterval(timer);
  }, [readOnly, load]);

  // Auto-scroll: a live conversation opens at the newest message and jumps to the bottom on every
  // update. Turn "live refresh" off to stop it (to read earlier output). An idle one opens at the top.
  const toBottom = () => mainRef.current?.scrollTo({ top: mainRef.current.scrollHeight });
  useEffect(() => {
    if (!detail || !isLive || !refreshOn || searching) return;
    toBottom();
    const frame = requestAnimationFrame(toBottom); // again after code blocks and images settle the height
    return () => cancelAnimationFrame(frame);
  }, [detail?.version, isLive, refreshOn]); // eslint-disable-line react-hooks/exhaustive-deps

  // Bring the current match into view. A match inside a subagent first opens its side-panel entry.
  const launcher = find.current?.launcher ?? "";
  useEffect(() => {
    if (!launcher) return;
    setSideSetting("open");
    setFocus({ id: launcher, nonce: Date.now() });
  }, [launcher, find.nonce, setSideSetting]);

  // After a move, wait for whatever had to open to render, then scroll there and highlight.
  useEffect(() => {
    if (!searching) return;
    let frame = 0;
    let tries = 0;
    const show = () => {
      const scope = (launcher && layoutRef.current?.querySelector("[data-testid=side-panel]")) || layoutRef.current;
      const hit = scope?.querySelector('[data-find="current"]');
      if (!hit && ++tries < 30) { frame = requestAnimationFrame(show); return; }
      hit?.scrollIntoView({ block: "center" });
      paintHighlights(layoutRef.current, find.query);
    };
    // Two frames: the side panel's own "scroll the entry into view" runs first, then this one wins.
    const timer = window.setTimeout(() => { frame = requestAnimationFrame(show); }, 30);
    return () => { window.clearTimeout(timer); cancelAnimationFrame(frame); };
  }, [searching, find.nonce, launcher]); // eslint-disable-line react-hooks/exhaustive-deps -- only on a move: a live update must not pull the page back

  // Keep highlights right when the page changes (live updates, opening a section), and clear on close.
  useEffect(() => {
    paintHighlights(searching ? layoutRef.current : null, find.query);
  });
  useEffect(() => () => paintHighlights(null, ""), []);

  const calls = useMemo(() => (detail ? subagentCalls(detail.thread.turns) : []), [detail]);
  const subs = useMemo(() => subagentsByCall(detail?.thread.subagents ?? []), [detail]);
  const showSide = (open: boolean) => setSideSetting(open ? "open" : "closed");
  const ctx = useMemo(() => ({ parentLive: isLive, focus: (callId: string) => { setSideSetting("open"); setFocus({ id: callId, nonce: Date.now() }); } }), [setSideSetting, isLive]);

  if (error) return <div className="empty error">Could not load this session: {error}</div>;
  if (!detail) return <div className="empty">Loading…</div>;

  // Closed by default (a rail with the count). Only an explicit "open" opens it, so a value saved by an
  // older version ("auto") also counts as closed.
  const sideOpen = sideSetting === "open";
  const layoutWidth = layoutRef.current?.clientWidth ?? window.innerWidth - 380;
  const width = sideWidth > 0 ? clampSide(sideWidth, window.innerWidth) : defaultSide(layoutWidth);
  const { thread, status } = detail;
  const togglePin = () => setPinned(provider, id, !detail.pinned).then(() => { load(); onChanged(); });

  return (
    <FindContext.Provider value={find.state}>
    <div className="thread-layout" ref={layoutRef} data-testid="thread-layout">
      <div className="thread-main" ref={mainRef} data-testid="thread-main">
        <div className="thread">
          <StickyTitle detail={detail} mode={mode}>
            <ActionRow detail={detail} refreshOn={refreshOn} onRefresh={setRefreshOverride} onTogglePin={togglePin} detailsOpen={detailsOpen} onDetails={() => setDetailsOpen(!detailsOpen)} onFind={() => (find.open ? find.close() : find.setOpen(true))} />
            {find.open && <FindBar find={find} />}
            {/* Anchored to the frozen header, so it opens on top of the thread wherever you are scrolled. */}
            {detailsOpen && (
              <div className="details-overlay" data-testid="details-overlay">
                <div className="details-card">
                  <div className="details-bar">
                    <b>Session details</b>
                    <span className="dim">Esc to close</span>
                    <span className="spacer" />
                    <button className="ghost" aria-label="Close details" data-testid="details-close" onClick={() => setDetailsOpen(false)}>✕</button>
                  </div>
                  <DetailsPanel stats={detail.stats} changes={detail.changes} />
                </div>
              </div>
            )}
          </StickyTitle>
          <ThreadHead detail={detail} />
          {thread.turns.length === 0 && (
            <div className="empty" data-testid="no-messages">
              This session has no messages yet.{start.kind === "ready" && " Type a message below to start it."}
            </div>
          )}
          <SubagentContext.Provider value={ctx}>
            <Turns turns={thread.turns} subs={subs} />
          </SubagentContext.Provider>
        </div>
        <Control provider={provider} id={id} owner={status.owner} held={held} start={start} onGone={() => { window.location.hash = ""; onChanged(); }} holder={status.holder} notice={detail.notice} cwd={detail.session?.cwd ?? ""} onChanged={() => { load(); onChanged(); }} />
      </div>
      <SubagentContext.Provider value={ctx}>
        <SidePanel calls={calls} subs={subs} parentLive={isLive} open={sideOpen} onOpenChange={showSide} width={width} onWidth={setSideWidth} focus={focus} />
      </SubagentContext.Provider>
    </div>
    </FindContext.Provider>
  );
}
