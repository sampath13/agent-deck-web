import { useEffect, useState } from "react";
import { type McpTool, fetchJobTools, saveJobTools } from "./api";
import { ToolPicker } from "./ToolPicker";
import { initialTicks } from "./toolSelection";

// Lists the job's server tools again and saves what the person ticks.
export function ToolsRecheck({ name, onDone }: { name: string; onDone: () => void }) {
  const [tools, setTools] = useState<McpTool[] | null>(null);
  const [ticked, setTicked] = useState<string[]>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    let live = true;
    fetchJobTools(name)
      .then((r) => { if (live) { setTools(r.tools); setTicked(initialTicks(r.tools, true)); } })
      .catch((e: Error) => live && setError(e.message));
    return () => { live = false; };
  }, [name]);

  const save = () => saveJobTools(name, ticked).then(onDone).catch((e: Error) => setError(e.message));
  return (
    <div className="card tools-recheck" data-testid="tools-recheck">
      <b>Tools this job may use</b>
      {error && <div className="error">{error}</div>}
      {!tools && !error && <div className="dim">Asking the server for its tools…</div>}
      {tools && <ToolPicker tools={tools} ticked={ticked} onChange={setTicked} recheck />}
      <div className="card-actions">
        <button className="primary" data-testid="tools-save" disabled={!tools || ticked.length === 0} onClick={save}>Save</button>
        <button onClick={onDone}>Cancel</button>
      </div>
    </div>
  );
}
