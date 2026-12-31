import { useCallback, useEffect, useMemo, useState } from "react";
import { type JobColumn, type JobItem, type JobSummary, type JobView, fetchJob, fetchJobs, refreshJob, resetJob } from "./api";
import { JobSetup } from "./JobSetup";
import { ToolsRecheck } from "./ToolsRecheck";
import { NewSessionDialog } from "./NewSessionDialog";
import {
  PRIORITY_CLASS, type Selected, applyFilters, chooseJob, filterOptions, firstMessage, matchesText,
  relativeTime, sessionName,
} from "./storyHelpers";
import { useLocalStorage } from "./useLocalStorage";


function Cell({ column, item }: { column: JobColumn; item: JobItem }) {
  const raw = item[column.field];
  const text = raw === undefined || raw === null || raw === "" ? (column.empty ?? "") : String(raw);
  if (column.kind === "datetime" && text && text !== column.empty) {
    return <span title={text}>{relativeTime(text)}</span>;
  }
  if (column.link && item.url) {
    return <a href={item.url} target="_blank" rel="noopener noreferrer">{text}</a>;
  }
  const cls = PRIORITY_CLASS[text.toLowerCase()];
  return cls ? <span className={`prio ${cls}`}>{text}</span> : <>{text}</>;
}

// Removes a job so the setup form comes back. Asks first, and says what is kept.
function ResetJob({ name, onReset }: { name: string; onReset: () => void }) {
  const [error, setError] = useState("");
  const reset = () => {
    const sure = window.confirm(
      `Reset the job “${name}”?\n\nIts fetched items are cleared and you can set it up again. ` +
      `The current config is kept as config/jobs/${name}.json.bak.`,
    );
    if (!sure) return;
    resetJob(name).then(onReset).catch((e: Error) => setError(e.message));
  };
  return (
    <>
      <button data-testid="reset-job" onClick={reset}>Reset job</button>
      {error && <span className="error">Could not reset: {error}</span>}
    </>
  );
}

// The results of one job: groups, filters, search, and starting a session from selected rows.
function StoriesJob({ name, providers, onReset }: { name: string; providers: string[]; onReset: () => void }) {
  const [view, setView] = useState<JobView | null>(null);
  const [error, setError] = useState("");
  const [text, setText] = useState("");
  const [selected, setSelected] = useLocalStorage<Selected>("storyFilters", {});
  const [expanded, setExpanded] = useLocalStorage<string[]>("storyExpanded", []);
  const [picked, setPicked] = useState<string[]>([]);
  const [instruction, setInstruction] = useState("");
  const [dialog, setDialog] = useState(false);
  const [checking, setChecking] = useState(false);

  const load = useCallback(() => {
    fetchJob(name).then((v) => { setView(v); setError(""); }).catch((e: Error) => setError(e.message));
  }, [name]);
  useEffect(() => {
    load();
    // Poll quickly while a refresh runs, slowly otherwise.
    const timer = setInterval(load, view?.running ? 3000 : 60000);
    return () => clearInterval(timer);
  }, [load, view?.running]);

  const items = useMemo(() => {
    if (!view) return [];
    return applyFilters(view.items, selected).filter((i) => matchesText(i, view.columns, text));
  }, [view, selected, text]);

  if (!view) {
    return (
      <div className="dim">
        {error ? <>Could not load: {error} <ResetJob name={name} onReset={onReset} /></> : "Loading…"}
      </div>
    );
  }

  const searching = text.trim() !== "";
  const isOpen = (id: string) => searching || expanded.includes(id);
  const toggle = (id: string) => setExpanded(expanded.includes(id) ? expanded.filter((x) => x !== id) : [...expanded, id]);
  // "" is the bucket for items with no parent ("No epic"); it must expand too.
  const allIds = view.groups.flatMap((g) => [`g:${g.id}`, ...["", ...view.subgroups.map((s) => s.id)].map((id) => `s:${g.id}:${id}`)]);
  const subTitle = (id: string) => view.subgroups.find((s) => s.id === id)?.title ?? id;
  const chosen = items.filter((i) => picked.includes(i.key));
  const togglePick = (key: string) => setPicked(picked.includes(key) ? picked.filter((k) => k !== key) : [...picked, key]);
  const setFilter = (field: string, values: string[]) => setSelected({ ...selected, [field]: values });

  const row = (item: JobItem) => (
    <tr key={item.key}>
      <td><input type="checkbox" data-testid="pick" checked={picked.includes(item.key)} onChange={() => togglePick(item.key)} /></td>
      {view.columns.map((c) => <td key={c.field}><Cell column={c} item={item} /></td>)}
    </tr>
  );

  return (
    <div className="stories" data-testid="stories">
      <header>
        <div className="story-bar">
        <h1>{view.title}</h1>
        <span className="dim" data-testid="fetched">
          {view.fetched_at ? `updated ${relativeTime(new Date(view.fetched_at * 1000).toISOString())}` : "never fetched"}
        </span>
        <button className="primary" data-testid="refresh" disabled={view.running} onClick={() => refreshJob(name).then(setView).catch((e: Error) => setError(e.message))}>
          {view.running ? `Refreshing… ${Math.round(view.running_for)}s` : "Refresh"}
        </button>
        <input className="search" placeholder="Search items…" value={text} onChange={(e) => setText(e.target.value)} data-testid="story-search" />
        <button onClick={() => setExpanded(allIds)}>Expand all</button>
        <button onClick={() => setExpanded([])}>Collapse all</button>
        <button data-testid="recheck-tools" aria-expanded={checking} onClick={() => setChecking(!checking)}>Re-check tools</button>
        <ResetJob name={name} onReset={onReset} />
        </div>
      </header>
      {(view.error || error) && <div className="error" data-testid="job-error">Last refresh failed: {view.error || error}. Showing the previous data.</div>}
      {checking && <ToolsRecheck name={name} onDone={() => setChecking(false)} />}
      {!!view.refused?.length && (
        <div className="error" data-testid="job-refused">
          The last refresh tried tools that are not on the job&apos;s allow list, and they were refused:{" "}
          <code>{view.refused.join(", ")}</code>. If they only read, add them to <code>allow</code> in config/jobs/{name}.json.
        </div>
      )}
      <div className="filters-bar">
        {view.filters.map((f) =>
          f.kind === "select" ? (
            <select key={f.field} value={selected[f.field]?.[0] ?? ""} onChange={(e) => setFilter(f.field, e.target.value ? [e.target.value] : [])}>
              <option value="">{f.label}: all</option>
              {filterOptions(view.items, f).map((o) => <option key={o.value} value={o.value}>{o.value || f.none_label || "none"}</option>)}
            </select>
          ) : (
            <span key={f.field} className="chips">
              {filterOptions(view.items, f).map((o) => {
                const on = selected[f.field]?.includes(o.value);
                return (
                  <button key={o.value} className={on ? "chipbtn on" : "chipbtn"} data-testid="filter-chip"
                    onClick={() => setFilter(f.field, on ? selected[f.field].filter((v) => v !== o.value) : [...(selected[f.field] ?? []), o.value])}>
                    {o.value} ({o.count})
                  </button>
                );
              })}
            </span>
          ),
        )}
      </div>
      {view.groups.map((g) => {
        const inGroup = items.filter((i) => i.group === g.id);
        if (inGroup.length === 0) return null;
        const subIds = [...new Set(inGroup.map((i) => i.subgroup ?? ""))];
        const ordered = [...view.subgroups.map((s) => s.id).filter((id) => subIds.includes(id)), ...(subIds.includes("") ? [""] : [])];
        return (
          <section key={g.id} className="story-group" data-testid="group">
            <button className="group-head" onClick={() => toggle(`g:${g.id}`)} data-testid="group-head">
              {isOpen(`g:${g.id}`) ? "▾" : "▸"} {g.label} ({inGroup.length})
            </button>
            {isOpen(`g:${g.id}`) && ordered.map((sub) => {
              const rows = inGroup.filter((i) => (i.subgroup ?? "") === sub);
              const id = `s:${g.id}:${sub}`;
              return (
                <div key={id} className="subgroup">
                  {view.subgroups.length > 0 && (
                    <button className="sub-head" onClick={() => toggle(id)}>
                      {isOpen(id) ? "▾" : "▸"} {sub ? subTitle(sub) : (view.subgroup?.none_label ?? "none")} ({rows.length})
                    </button>
                  )}
                  {(view.subgroups.length === 0 || isOpen(id)) && (
                    <table><colgroup><col className="c-pick" />{view.columns.map((c) => <col key={c.field} className={c.field === "title" ? "c-wide" : ""} />)}</colgroup><thead><tr><th /> {view.columns.map((c) => <th key={c.field}>{c.label}</th>)}</tr></thead><tbody>{rows.map(row)}</tbody></table>
                  )}
                </div>
              );
            })}
          </section>
        );
      })}
      {items.length === 0 && <p className="dim">No items{view.fetched_at ? " match" : ": press Refresh"}.</p>}
      {chosen.length > 0 && (
        <div className="start-bar" data-testid="start-bar">
          <span>{chosen.length} selected</span>
          <input placeholder="Instruction for the session" value={instruction} onChange={(e) => setInstruction(e.target.value)} data-testid="instruction" />
          <button className="primary" data-testid="start-session" onClick={() => setDialog(true)}>Start session</button>
        </div>
      )}
      {dialog && (
        <NewSessionDialog
          providers={providers}
          initial={{
            cwd: view.ui.default_cwd ?? "",
            name: sessionName(chosen),
            prompt: firstMessage(view.ui.message_template ?? "{{instruction}}\n\n{{stories}}", view.ui.story_line ?? "- {{key}}: {{title}}", instruction, chosen),
          }}
          onClose={() => setDialog(false)}
          onCreated={(p, id) => { setDialog(false); window.location.hash = `${p}/${id}`; }}
        />
      )}
    </div>
  );
}

// Chooses which job to show, and explains the two cases where there is nothing to show.
export function Stories({ providers }: { providers: string[] }) {
  const [jobs, setJobs] = useState<JobSummary[] | null>(null);
  const [error, setError] = useState("");
  const [saved, setSaved] = useLocalStorage<string>("storyJob", "");

  const reload = useCallback(() => {
    fetchJobs().then((r) => setJobs(r.jobs)).catch((e: Error) => setError(e.message));
  }, []);
  useEffect(reload, [reload]);

  if (error) return <div className="error">Could not load the job list: {error}</div>;
  if (!jobs) return <div className="dim">Loading…</div>;
  if (jobs.length === 0) return <div data-testid="no-jobs"><JobSetup onCreated={reload} /></div>;
  const name = chooseJob(jobs, saved);
  const broken = jobs.filter((j) => j.problem);
  return (
    <div className="stories-wrap">
      {broken.map((j) => <div key={j.name} className="error" data-testid="broken-job">Job “{j.name}” has a problem: {j.problem} <ResetJob name={j.name} onReset={reload} /></div>)}
      {jobs.length > 1 && (
        <label className="field">Job
          <select data-testid="job-select" value={name} onChange={(e) => setSaved(e.target.value)}>
            {jobs.filter((j) => !j.problem).map((j) => <option key={j.name} value={j.name}>{j.title}</option>)}
          </select>
        </label>
      )}
      {name ? <StoriesJob key={name} name={name} providers={providers} onReset={reload} /> : <div className="dim">No usable job.</div>}
    </div>
  );
}
