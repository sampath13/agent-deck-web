import { useEffect, useState } from "react";
import { type CatalogModel, type McpServerInfo, type McpTool, createJob, fetchCatalog, fetchJobSetup, fetchServerTools, refreshJob } from "./api";
import { ToolPicker } from "./ToolPicker";
import { initialTicks } from "./toolSelection";
import { defaultServer, serverKey, siteProblem, suggestModel } from "./setupHelpers";

type Loaded = { servers: McpServerInfo[] };

// First-run setup for Stories: pick the MCP server that is already configured, a model, and
// optionally the Atlassian site (for links), and the job is created for you.
export function JobSetup({ onCreated }: { onCreated: () => void }) {
  const [info, setInfo] = useState<Loaded | null>(null);
  const [key, setKey] = useState("");
  const [models, setModels] = useState<CatalogModel[] | null>(null);
  const [model, setModel] = useState("");
  const [site, setSite] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [tools, setTools] = useState<McpTool[] | null>(null);
  const [ticked, setTicked] = useState<string[]>([]);
  const [toolsError, setToolsError] = useState("");
  const [attempt, setAttempt] = useState(0); // bumps on Retry

  useEffect(() => {
    fetchJobSetup()
      .then((r) => { setInfo({ servers: r.servers }); const d = defaultServer(r.servers); setKey(d ? serverKey(d) : ""); })
      .catch((e: Error) => setError(e.message));
  }, []);

  const server = info?.servers.find((s) => serverKey(s) === key);

  // The model list belongs to the provider that owns the chosen server.
  useEffect(() => {
    if (!server) return;
    let live = true;
    setModels(null);
    fetchCatalog(server.provider, "")
      .then((c) => { if (live) { setModels(c.models); setModel(suggestModel(c.models)); } })
      .catch(() => live && setModels([]));
    return () => { live = false; };
  }, [server?.provider]); // eslint-disable-line react-hooks/exhaustive-deps

  // Ask the chosen server which tools it has, so the job gets exact names.
  useEffect(() => {
    if (!server) return;
    let live = true;
    setTools(null); setToolsError("");
    fetchServerTools(server.provider, server.name)
      .then((r) => { if (live) { setTools(r.tools); setTicked(initialTicks(r.tools, false)); } })
      .catch((e: Error) => live && setToolsError(e.message));
    return () => { live = false; };
  }, [key, attempt]); // eslint-disable-line react-hooks/exhaustive-deps

  const waitingForTools = !tools && !toolsError;
  const noneTicked = !!tools && ticked.length === 0;
  const problem = siteProblem(site);
  const create = () => {
    if (!server) return;
    setBusy(true); setError("");
    createJob({ provider: server.provider, server: server.name, model, site, ...(tools && { tools: ticked }) })
      .then((r) => refreshJob(r.name).catch(() => undefined)) // start the first fetch straight away
      .then(onCreated)
      .catch((e: Error) => { setError(e.message); setBusy(false); });
  };

  if (error && !info) return <div className="error">Could not check for MCP servers: {error}</div>;
  if (!info) return <div className="dim">Looking for MCP servers…</div>;

  return (
    <div className="job-setup" data-testid="job-setup">
      <h3>Set up Stories</h3>
      <p>Stories lists the work items an agent fetches for you, grouped <b>In flight</b>, <b>Yet to work</b> and <b>Done</b> by their status category, then by epic.</p>

      {info.servers.length === 0 ? (
        <div className="banner" data-testid="no-servers">
          <b>No MCP servers found.</b> This looks in <code>~/.claude.json</code> (Claude) and <code>mcp-config.json</code> in the Copilot folder.
          Add your Atlassian MCP server to Claude or Copilot first, then reload. Connectors that live in your online account are not stored in those files and can&apos;t be detected here.
          To set a job up by hand instead, copy <code>config/jobs/work-items.example.json</code> to <code>config/jobs/work-items.json</code>.
        </div>
      ) : (
        <>
          <label className="field">MCP server to read from
            <select data-testid="job-server" value={key} onChange={(e) => setKey(e.target.value)}>
              {info.servers.map((s) => (
                <option key={serverKey(s)} value={serverKey(s)}>{s.name} ({s.provider}{s.atlassian ? ", Atlassian" : ""})</option>
              ))}
            </select>
            {server && !server.atlassian && <span className="dim">This one is not named like an Atlassian server. The job asks for Jira issues, so it only makes sense for one that has Jira tools.</span>}
          </label>
          <label className="field">Model used to fetch
            {models && models.length > 0 ? (
              <select data-testid="job-model" value={model} onChange={(e) => setModel(e.target.value)}>
                <option value="">Default model</option>
                {models.map((m) => <option key={m.id} value={m.id}>{m.name || m.id}</option>)}
              </select>
            ) : (
              <input data-testid="job-model-text" value={model} placeholder={models ? "Model id (optional)" : "Loading models…"} onChange={(e) => setModel(e.target.value)} />
            )}
            <span className="dim">The job only reads and summarises, so a small, fast model is enough{model ? "" : " (leave on Default if unsure)"}.</span>
          </label>
          <label className="field">Atlassian site <span className="dim">(optional, makes issue keys links)</span>
            <input data-testid="job-site" value={site} placeholder="yourcompany.atlassian.net" onChange={(e) => setSite(e.target.value)} />
            {problem && <span className="error">{problem}</span>}
          </label>
          <div className="field">Tools the job may use
            {waitingForTools && <span className="dim" data-testid="tools-loading">Asking the server for its tools…</span>}
            {toolsError && (
              <div className="error" data-testid="tools-error">
                {toolsError} <button onClick={() => setAttempt(attempt + 1)}>Retry</button>
                <div className="dim">You can still create the job: it will allow tools whose names start with get, search, fetch, lookup or list.</div>
              </div>
            )}
            {tools && <ToolPicker tools={tools} ticked={ticked} onChange={setTicked} />}
          </div>
          <p className="dim">
            The job may use <b>only those tools</b>, and has no shell or file access. It fetches your open issues and what you finished in the last 14 days, and refreshes every 30 minutes.
            You can change all of this later in <code>config/jobs/work-items.json</code>.
          </p>
          {error && <div className="error" data-testid="job-setup-error">{error}</div>}
          <div className="card-actions">
            <button className="primary" data-testid="job-create" disabled={!server || busy || !!problem || waitingForTools || noneTicked} onClick={create}>{busy ? "Creating…" : "Create job and fetch"}</button>
          </div>
        </>
      )}
    </div>
  );
}
