import { useEffect, useState } from "react";
import { type CatalogModel, type FolderCheck, type NewSessionBody, createSession, fetchCatalog } from "./api";
import { FolderField } from "./FolderField";
import { applyPick } from "./pickerItems";
import { PromptPicker } from "./PromptPicker";

type Models = { state: "loading" } | { state: "ready"; models: CatalogModel[] } | { state: "failed" };

// Creating a session returns its id immediately; it keeps starting in the background.
export function NewSessionDialog({
  providers,
  onClose,
  onCreated,
  initial,
}: {
  providers: string[];
  onClose: () => void;
  onCreated: (provider: string, id: string) => void;
  initial?: Partial<NewSessionBody>;
}) {
  const [form, setForm] = useState<NewSessionBody>({
    provider: providers[0] ?? "", cwd: "", model: "", name: "", prompt: "", effort: "", mode: "manual", ...initial,
  });
  const [folder, setFolder] = useState<FolderCheck | null>(null);
  const [models, setModels] = useState<Models>({ state: "loading" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [picking, setPicking] = useState(false);
  const set = <K extends keyof NewSessionBody>(k: K, v: NewSessionBody[K]) => setForm((f) => ({ ...f, [k]: v }));

  // The model list belongs to the provider (and, for agents and skills, the folder).
  useEffect(() => {
    if (!form.provider) return;
    let current = true;
    setModels({ state: "loading" });
    fetchCatalog(form.provider, folder?.path ?? "")
      .then((c) => current && setModels({ state: "ready", models: c.models }))
      .catch(() => current && setModels({ state: "failed" }));
    return () => { current = false; };
  }, [form.provider, folder?.path]);

  const chosen = models.state === "ready" ? models.models.find((m) => m.id === form.model) : undefined;
  const efforts = chosen?.efforts ?? [];

  const submit = () => {
    if (!folder?.ok) return;
    if (form.mode === "allow-all" && !window.confirm("Allow all auto-approves everything except protected operations. Continue?")) return;
    setBusy(true);
    setError("");
    createSession({ ...form, cwd: folder.path, effort: efforts.includes(form.effort ?? "") ? form.effort : "" })
      .then((r) => onCreated(form.provider, r.id))
      .catch((e: Error) => { setError(e.message); setBusy(false); });
  };

  return (
    <div className="backdrop">
      <div className="dialog" role="dialog" data-testid="new-session">
        <h3>New session</h3>
        <label className="field">Provider
          <select value={form.provider} onChange={(e) => set("provider", e.target.value)} data-testid="ns-provider">
            {providers.map((p) => <option key={p}>{p}</option>)}
          </select>
        </label>
        <div className="field">Folder
          <FolderField value={form.cwd} onChange={(v) => set("cwd", v)} onResult={setFolder} />
        </div>
        <label className="field"><span>Name <span className="dim">(optional)</span></span>
          <input value={form.name} onChange={(e) => set("name", e.target.value)} />
        </label>
        <div className="field-row">
          <label className="field">Model
            {models.state === "ready" ? (
              <select data-testid="ns-model" value={form.model} onChange={(e) => { set("model", e.target.value); set("effort", ""); }}>
                <option value="">Default model</option>
                {models.models.map((m) => <option key={m.id} value={m.id}>{m.name || m.id}</option>)}
              </select>
            ) : (
              <input data-testid="ns-model-text" value={form.model} placeholder={models.state === "loading" ? "Loading models…" : "Model id (optional)"} onChange={(e) => set("model", e.target.value)} />
            )}
            {models.state === "failed" && <span className="dim">Could not load the model list; type an id or leave blank.</span>}
          </label>
          {efforts.length > 0 && (
            <label className="field">Effort
              <select data-testid="ns-effort" value={form.effort} onChange={(e) => set("effort", e.target.value)}>
                <option value="">Default</option>
                {efforts.map((x) => <option key={x}>{x}</option>)}
              </select>
            </label>
          )}
        </div>
        <label className="field">Permissions
          <select value={form.mode} onChange={(e) => set("mode", e.target.value as "manual" | "allow-all")}>
            <option value="manual">Manual: ask me for each action</option>
            <option value="allow-all">Allow all (protected operations still ask)</option>
          </select>
        </label>
        <div className="field">
          <span className="picker-row">
            <span>First message <span className="dim">(optional)</span></span>
            <button type="button" data-testid="ns-open-picker" disabled={!form.provider} onClick={() => setPicking(true)}>Prompts &amp; skills</button>
          </span>
        </div>
        {picking && (
          <PromptPicker provider={form.provider} cwd={folder?.path ?? ""} onClose={() => setPicking(false)}
            onPick={(k, i) => { set("prompt", applyPick(form.prompt, k, i)); setPicking(false); }} />
        )}
        <label className="field">
          <textarea placeholder="What should it do?" value={form.prompt} onChange={(e) => set("prompt", e.target.value)} data-testid="ns-prompt" />
          <span className="dim" data-testid="ns-prompt-hint">
            {form.prompt.trim()
              ? "Sent as soon as the session is up."
              : "Left empty: the session opens ready and waits. It does its first work when you send your first message from its page."}
          </span>
        </label>
        {error && <div className="error" data-testid="ns-error">{error}</div>}
        <div className="card-actions">
          <button className="primary" data-testid="ns-create" disabled={!folder?.ok || busy} onClick={submit}>
            {busy ? "Starting…" : "Create"}
          </button>
          <button onClick={onClose}>Cancel</button>
        </div>
      </div>
    </div>
  );
}
