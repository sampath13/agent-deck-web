import { type SessionItem, setPinned } from "./api";
import { folderName, relativeTime } from "./format";
import { LiveBadge, liveState } from "./LiveBadge";
import { snippetToHtml } from "./snippet";

// One row of the session list: title, where it lives, who holds it, when it was last active.
export function SessionRow({ s, selected, onPinned }: { s: SessionItem; selected: boolean; onPinned: () => void }) {
  const where = s.repository || (s.cwd ? folderName(s.cwd) : "");
  return (
    <li className={selected ? "row selected" : "row"}>
      <a href={`#${s.provider}/${s.id}`}>
        <div className="row-top">
          <LiveBadge state={liveState(s)} label={false} />
          <span className="title">{s.title || s.id.slice(0, 8)}</span>
          <span className="when">{s.updated_at ? relativeTime(s.updated_at) : ""}</span>
        </div>
        <div className="row-meta">
          <span className="where">{where}{s.branch && ` @ ${s.branch}`}</span>
          <span className="chip">{s.provider}</span>
          {s.perm_mode === "allow-all" && <span className="chip auto" title="Allow all: only protected operations still ask">⚡ Allow all</span>}
          {s.state === "starting" && <span className="chip idle" data-testid="row-starting">starting…</span>}
          {s.state === "failed" && <span className="chip fail" data-testid="row-failed" title="This session could not start. Open it to see why.">failed to start</span>}
          {s.owner && <span className="chip owner" title={s.holder ? `Held by ${s.holder}` : undefined}>{s.owner}</span>}
        </div>
        {s.snippet && <div className="snippet" dangerouslySetInnerHTML={{ __html: snippetToHtml(s.snippet) }} />}
      </a>
      <button className="pin" title={s.pinned ? "Unpin" : "Pin"} onClick={() => setPinned(s.provider, s.id, !s.pinned).then(onPinned)}>
        {s.pinned ? "★" : "☆"}
      </button>
    </li>
  );
}
