import { createContext, useContext } from "react";
import type { Node, Subagent, ToolCall, Turn } from "./api";
import { Collapsible } from "./Collapsible";
import { nodeText, toolText } from "./copyText";
import { CopyButton } from "./CopyButton";
import { useFindMark, useRevealable } from "./findContext";
import { compactNumber, fmtClock, fmtStamp } from "./format";
import { Markdown } from "./Markdown";
import { LiveBadge } from "./LiveBadge";
import { subagentState, countTools } from "./subagents";
import { useNow } from "./useNow";

// A ref in the canvas asks the page to show that subagent's entry in the side panel.
export const SubagentContext = createContext<{ focus: (callId: string) => void; parentLive: boolean }>({ focus: () => undefined, parentLive: false });

type Subs = Record<string, Subagent>;

// ---- tool call: a collapsible node with a left border that says how it went ---------------------
function ToolNode({ call }: { call: ToolCall }) {
  const outcome = call.success === true ? "ok" : call.success === false ? "fail" : "";
  const mark = useFindMark(call);
  const [open, setOpen] = useRevealable(call);
  return (
    <div className={`node tool ${outcome}`.trim()} data-testid="tool-node" data-outcome={outcome || "pending"} data-find={mark}>
      <Collapsible
        open={open}
        onOpenChange={setOpen}
        testid="tool-head"
        head={
          <>
            <b>{call.name}</b>
            {call.purpose && <span className="why">{call.purpose}</span>}
            {call.summary && <span className="dim">{call.summary}</span>}
            <CopyButton text={() => toolText(call)} />
          </>
        }
      >
        <div className="label">arguments</div>
        <pre>{JSON.stringify(call.arguments, null, 2)}</pre>
        {call.result !== null && (
          <>
            <div className="label">result</div>
            <pre className="result">{call.result}</pre>
          </>
        )}
      </Collapsible>
    </div>
  );
}

// ---- ref: a one-line pointer to a subagent's entry in the side panel -------------------------------
function Ref({ call, sub }: { call: ToolCall; sub?: Subagent }) {
  const { focus, parentLive } = useContext(SubagentContext);
  const now = useNow(15_000);
  const name = sub?.name || "subagent";
  const calls = sub?.total_tool_calls || countTools(call);
  const detail = [
    "subagent",
    sub?.model,
    `${calls} call${calls === 1 ? "" : "s"}`,
    sub?.total_tokens ? `${compactNumber(sub.total_tokens)} tok` : "",
    sub?.duration_ms ? `${Math.round(sub.duration_ms / 1000)}s` : "",
  ].filter(Boolean).join(" · ");
  const open = () => focus(call.id);
  const mark = useFindMark(call);
  return (
    <div
      className={`node ref ${call.success === false ? "failed" : ""}`.trim()} role="button" tabIndex={0}
      data-testid="subagent-ref" data-find={mark} title="Show this subagent in the side panel" onClick={open}
      onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(); } }}
    >
      <LiveBadge state={subagentState(sub, parentLive, now)} label={false} />
      <b><span aria-hidden="true">🤖</span> {name}</b>
      <span className="dim">{detail}</span>
      <span className="hint">view ▸</span>
    </div>
  );
}

// ---- assistant node: reasoning, text, tool calls -----------------------------------------------------
export function AssistantNode({ node, subs, nested = false }: { node: Node; subs: Subs; nested?: boolean }) {
  const mark = useFindMark(node);
  const [thinking, setThinking] = useRevealable(node);
  return (
    <div className={nested ? "node assistant nested" : "node assistant"} data-testid="assistant-node" data-find={mark}>
      <CopyButton text={() => nodeText(node)} />
      <div className="meta">
        assistant{node.model && ` · ${node.model}`}{node.timestamp && fmtClock(node.timestamp) && ` · ${fmtClock(node.timestamp)}`}
      </div>
      {node.reasoning ? (
        <Collapsible className="reasoning" open={thinking} onOpenChange={setThinking} head={<span>reasoning</span>}>
          <Markdown text={node.reasoning} />
        </Collapsible>
      ) : node.reasoning_hidden ? (
        <div className="hidden-reasoning" title="The model reasoned, but only an encrypted copy was saved">reasoning · not recorded</div>
      ) : null}
      {node.content && <Markdown text={node.content} />}
      {node.tool_calls.map((c) =>
        c.nested.length > 0 ? <Ref key={c.id} call={c} sub={subs[c.id]} /> : <ToolNode key={c.id} call={c} />,
      )}
    </div>
  );
}

// The assistant nodes that answer one message, on the left-ruled replies rail.
export function Replies({ nodes, subs, nested = false }: { nodes: Node[]; subs: Subs; nested?: boolean }) {
  return (
    <div className="replies" data-testid="replies">
      {nodes.map((n, i) => <AssistantNode key={i} node={n} subs={subs} nested={nested} />)}
    </div>
  );
}

// ---- turn: one user message plus all the assistant work that follows it ------------------------------
function TurnView({ turn, index, subs }: { turn: Turn; index: number; subs: Subs }) {
  const mark = useFindMark(turn);
  return (
    <section className="turn" data-testid="turn">
      {turn.user && (
        <div className="node user" data-testid="user-node" data-find={mark}>
          <CopyButton text={turn.user} />
          <div className="meta">user · turn {index + 1}{turn.timestamp && fmtStamp(turn.timestamp) && ` · ${fmtStamp(turn.timestamp)}`}</div>
          <Markdown text={turn.user} />
        </div>
      )}
      <Replies nodes={turn.nodes} subs={subs} />
    </section>
  );
}

export function Turns({ turns, subs }: { turns: Turn[]; subs: Subs }) {
  return <>{turns.map((t, i) => <TurnView key={i} turn={t} index={i} subs={subs} />)}</>;
}
