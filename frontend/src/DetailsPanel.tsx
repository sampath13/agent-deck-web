import type { ReactNode } from "react";
import type { SessionChanges, SessionStats } from "./api";
import { CopyButton } from "./CopyButton";
import { fmtDuration, fmtNumber, groupByServer, shortPath, splitFiles, topTools } from "./detailsFormat";

const Stat = ({ label, value, hint }: { label: string; value: ReactNode; hint?: string }) => (
  <div className="stat" title={hint}><span className="stat-value">{value}</span><span className="stat-label">{label}</span></div>
);

function Section({ title, count, testid, children }: { title: string; count?: number; testid: string; children: ReactNode }) {
  return (
    <section className="detail-section" data-testid={testid}>
      <h3>{title}{count !== undefined && <span className="count">{count}</span>}</h3>
      {children}
    </section>
  );
}

// The inline details panel under the header: usage, files, and anything that left the machine.
export function DetailsPanel({ stats, changes }: { stats: SessionStats; changes: SessionChanges }) {
  const { created, modified } = splitFiles(changes.files);
  const servers = groupByServer(changes.external);
  const externalShell = changes.shell_writes.filter((w) => w.external);
  const localShell = changes.shell_writes.filter((w) => !w.external);
  const rolled = stats.subagents > 0;
  const external = changes.external.length + externalShell.length;

  return (
    <div className="panel" data-testid="details-panel">
      <Section title="Overview" testid="details-overview">
        <div className="stat-grid" data-testid="stats-grid">
          <Stat label="turns" value={stats.turns} />
          <Stat label="messages" value={stats.messages} hint={rolled ? `${stats.subagent_messages} from subagents` : undefined} />
          <Stat label="tool calls" value={stats.tool_calls} hint={rolled ? `${stats.subagent_tool_calls} from subagents` : undefined} />
          <Stat label="subagents" value={stats.subagents} />
          <Stat label="duration" value={fmtDuration(stats.duration_seconds)} />
          <Stat label="input tokens" value={fmtNumber(stats.input_tokens)} />
          <Stat label="output tokens" value={fmtNumber(stats.output_tokens)} />
          <Stat label="cache read" value={fmtNumber(stats.cache_read_tokens)} />
          <Stat label="cache write" value={fmtNumber(stats.cache_write_tokens)} />
          {stats.cost_nano_aiu > 0 && <Stat label="AIU" value={(stats.cost_nano_aiu / 1e9).toFixed(2)} />}
        </div>
        {rolled && (
          <p className="dim" data-testid="rollup-note">
            Includes {stats.subagent_messages} message{stats.subagent_messages === 1 ? "" : "s"} and {stats.subagent_tool_calls} tool call
            {stats.subagent_tool_calls === 1 ? "" : "s"} from {stats.subagents} subagent{stats.subagents === 1 ? "" : "s"}.
          </p>
        )}
        {Object.keys(stats.by_model).length > 0 && (
          <table className="mini-table" data-testid="model-table">
            <thead><tr><th>Model</th><th>Calls</th><th>In</th><th>Out</th><th>Cache</th></tr></thead>
            <tbody>
              {Object.entries(stats.by_model).map(([model, u]) => (
                <tr key={model}>
                  <td className="mono">{model}</td>
                  <td>{stats.model_calls[model] ?? 0}</td>
                  <td>{fmtNumber(u.input_tokens ?? 0)}</td>
                  <td>{fmtNumber(u.output_tokens ?? 0)}</td>
                  <td>{fmtNumber((u.cache_read_tokens ?? 0) + (u.cache_write_tokens ?? 0))}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {topTools(stats.tools).length > 0 && <div className="tool-chips">{topTools(stats.tools).map(([n, c]) => <span key={n} className="chip">{n} ×{c}</span>)}</div>}
      </Section>

      <Section title="Files" count={changes.files.length} testid="changes-files">
        {changes.files.length === 0 && <p className="dim">No files were written or edited.</p>}
        {([["Created", created, "created"], ["Modified", modified, "modified"]] as const).map(([label, list, cls]) =>
          list.length > 0 && (
            <div key={label}>
              <h4>{label} <span className="count">{list.length}</span></h4>
              {list.map((f) => (
                <div key={f.path} className={`file-row ${cls}`} data-testid="file-row">
                  <span className="file-mark">{cls === "created" ? "+" : "~"}</span>
                  <span className="file-path" title={f.path}><b>{shortPath(f.path)}</b><span className="dim">{f.path}</span></span>
                  {f.count > 1 && <span className="chip">×{f.count}</span>}
                  <CopyButton text={f.path} label="Copy path" />
                </div>
              ))}
            </div>
          ),
        )}
        <p className="dim fineprint">Based on what the agent asked to write, not a diff of what is on disk.</p>
      </Section>

      <Section title="External writes" count={external} testid="changes-external">
        {external === 0 && <p className="dim">Nothing was written to an outside system.</p>}
        {servers.map((g) => (
          <div key={g.server}>
            <h4>{g.server} <span className="count">{g.calls.length}</span></h4>
            {g.calls.map((c, i) => (
              <div key={i} className="file-row external" data-testid="external-row">
                <span className="file-mark">↗</span>
                <span className="file-path"><b>{c.tool}</b>{c.summary && <span className="dim">{c.summary}</span>}</span>
                {!c.has_result && <span className="chip owner" title="No result was recorded for this call">no result</span>}
              </div>
            ))}
          </div>
        ))}
        {externalShell.length > 0 && (
          <div>
            <h4>From the shell <span className="count">{externalShell.length}</span></h4>
            {externalShell.map((w, i) => (
              <div key={i} className="file-row external" data-testid="external-row">
                <span className="file-mark">↗</span>
                <span className="file-path"><b>{w.kind}</b><code>{w.command}</code></span>
                <CopyButton text={w.command} label="Copy command" />
              </div>
            ))}
          </div>
        )}
        {changes.external_reads > 0 && <p className="dim fineprint">{changes.external_reads} read-only call{changes.external_reads === 1 ? "" : "s"} to outside systems are not listed.</p>}
      </Section>

      <Section title="Shell commands that may change things" count={localShell.length} testid="changes-shell">
        {localShell.length === 0 && <p className="dim">None detected.</p>}
        {localShell.map((w, i) => (
          <div key={i} className="file-row" data-testid="shell-row">
            <span className="file-mark">$</span>
            <span className="file-path"><b>{w.kind}</b><code>{w.command}</code></span>
            <CopyButton text={w.command} label="Copy command" />
          </div>
        ))}
      </Section>
    </div>
  );
}
