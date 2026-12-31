import type { McpTool } from "./api";
import { writingTools } from "./toolSelection";

interface Props { tools: McpTool[]; ticked: string[]; onChange: (ticked: string[]) => void; recheck?: boolean }

// The server's tools with a tick box each. The ticked names are exactly what the job may call.
export function ToolPicker({ tools, ticked, onChange, recheck = false }: Props) {
  const writing = writingTools(tools, ticked);
  const toggle = (name: string) => onChange(ticked.includes(name) ? ticked.filter((t) => t !== name) : [...ticked, name]);
  return (
    <div className="tool-picker" data-testid="tool-picker">
      <ul>
        {tools.map((t) => (
          <li key={t.name}>
            <label title={t.description}>
              <input type="checkbox" data-testid={`tool-${t.name}`} checked={ticked.includes(t.name)} onChange={() => toggle(t.name)} />
              <code>{t.name}</code>
              <span className={t.read_only ? "chip" : "chip warn-pill"}>{t.read_only ? "read-only" : "may change things"}</span>
              {recheck && <span className="dim">{t.allowed ? "allowed now" : "not allowed now"}</span>}
            </label>
          </li>
        ))}
      </ul>
      {tools.length === 0 && <p className="dim">This server lists no tools.</p>}
      {writing.length > 0 && (
        <div className="error" data-testid="writing-warning">
          The job runs with nobody approving each call. These ticked tools are not known to be read-only: <code>{writing.join(", ")}</code>
        </div>
      )}
    </div>
  );
}
