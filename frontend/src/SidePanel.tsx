import { type PointerEvent, useContext, useEffect, useRef, useState } from "react";
import type { Subagent, ToolCall } from "./api";
import { Collapsible } from "./Collapsible";
import { Replies } from "./Conversation";
import { FindContext } from "./findContext";
import { compactNumber } from "./format";
import { LiveBadge } from "./LiveBadge";
import { useNow } from "./useNow";
import { Markdown } from "./Markdown";
import { clampSide } from "./sideSizing";
import { subagentState, taskPrompt } from "./subagents";

export interface Focus { id: string; nonce: number } // nonce changes on every request, even for the same id

interface Props {
  calls: ToolCall[]; // the tool calls that launched subagents
  subs: Record<string, Subagent>;
  parentLive: boolean; // a subagent counts as running only while its parent is live
  open: boolean;
  onOpenChange: (open: boolean) => void;
  width: number;
  onWidth: (width: number) => void; // 0 = back to the default
  focus: Focus;
}

const stats = (call: ToolCall, sub?: Subagent) =>
  [
    sub?.model,
    `${sub?.total_tool_calls || call.nested.reduce((n, x) => n + x.tool_calls.length, 0)} calls`,
    sub?.total_tokens ? `${compactNumber(sub.total_tokens)} tok` : "",
    sub?.duration_ms ? `${Math.round(sub.duration_ms / 1000)}s` : "",
  ].filter(Boolean).join(" · ");

// Subagents (and, when the app has them, child sessions) as entries. Collapsed: a 34 px rail.
export function SidePanel({ calls, subs, parentLive, open, onOpenChange, width, onWidth, focus }: Props) {
  const [openIds, setOpenIds] = useState<Set<string>>(new Set());
  const [focusId, setFocusId] = useState("");
  const refs = useRef<Record<string, HTMLDivElement | null>>({});
  const now = useNow(15_000);
  const found = useContext(FindContext).target;

  // A ref in the canvas was clicked: open the panel, expand that entry, scroll it into view, mark it.
  useEffect(() => {
    if (!focus.id) return;
    setFocusId(focus.id);
    setOpenIds((s) => new Set(s).add(focus.id));
    const t = window.setTimeout(() => refs.current[focus.id]?.scrollIntoView({ block: "nearest" }), 0);
    return () => window.clearTimeout(t);
  }, [focus.id, focus.nonce]);

  // Esc folds the panel back into its rail.
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onOpenChange(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onOpenChange]);

  if (!open) {
    return (
      <button className="side-rail" data-testid="side-rail" title="Show subagents" onClick={() => onOpenChange(true)}>
        ▸ Subagents &amp; child sessions ({calls.length})
      </button>
    );
  }

  const startDrag = (e: PointerEvent<HTMLDivElement>) => {
    e.preventDefault();
    const handle = e.currentTarget;
    handle.setPointerCapture(e.pointerId);
    const move = (ev: globalThis.PointerEvent) => onWidth(clampSide(window.innerWidth - ev.clientX, window.innerWidth));
    const stop = () => {
      handle.removeEventListener("pointermove", move);
      handle.removeEventListener("pointerup", stop);
    };
    handle.addEventListener("pointermove", move);
    handle.addEventListener("pointerup", stop);
  };

  return (
    <>
      <div className="side-resizer" data-testid="side-resizer" role="separator" aria-orientation="vertical" title="Drag to resize · double-click to reset" onPointerDown={startDrag} onDoubleClick={() => onWidth(0)} />
      <aside className="side" style={{ width }} data-testid="side-panel" aria-label="Subagents and child sessions">
        <div className="side-head">
          <span className="side-title" role="button" tabIndex={0} onClick={() => onOpenChange(false)} onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && onOpenChange(false)}>
            ▾ Subagents &amp; child sessions ({calls.length})
          </span>
          <button onClick={() => setOpenIds(new Set(calls.map((c) => c.id)))}>expand all</button>
          <button onClick={() => setOpenIds(new Set())}>collapse all</button>
          <button data-testid="side-collapse" title="Collapse (Esc)" onClick={() => onOpenChange(false)}>▸</button>
        </div>
        {calls.length === 0 && <div className="side-empty">No subagent calls in this session</div>}
        {calls.map((call) => {
          const sub = subs[call.id];
          return (
            <div key={call.id} ref={(el) => { refs.current[call.id] = el; }} className={focusId === call.id ? "side-entry focus" : "side-entry"} data-testid="side-entry" data-find={found === call ? "current" : undefined}>
              <Collapsible
                testid="entry-head"
                open={openIds.has(call.id)}
                onOpenChange={(o) => setOpenIds((s) => { const n = new Set(s); if (o) n.add(call.id); else n.delete(call.id); return n; })}
                head={<><LiveBadge state={subagentState(sub, parentLive, now)} label={false} /><b>{sub?.name || "subagent"}</b><span className="dim">{stats(call, sub)}</span></>}
              >
                <div className="label">prompt</div>
                <Markdown text={taskPrompt(call)} />
                <Replies nodes={call.nested} subs={subs} nested />
                {call.result !== null && (<><div className="label">result</div><pre className="result">{call.result}</pre></>)}
              </Collapsible>
            </div>
          );
        })}
      </aside>
    </>
  );
}
