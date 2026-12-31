import { useEffect, useState } from "react";
import { type AppSettings, type FolderCheck, fetchSettings, saveSettings } from "./api";
import { FolderField } from "./FolderField";

// Where the pickers read global skills, agents and prompts. Blank means the provider's own folder.
export function SettingsDialog({ onClose }: { onClose: () => void }) {
  const [current, setCurrent] = useState<AppSettings | null>(null);
  const [values, setValues] = useState<Record<string, string>>({});
  const [checks, setChecks] = useState<Record<string, FolderCheck | null>>({});
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    fetchSettings()
      .then((s) => { setCurrent(s); setValues(Object.fromEntries(Object.entries(s.catalog_homes).map(([k, v]) => [k, v.path]))); })
      .catch((e: Error) => setError(e.message));
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  // A typed path must be checked and valid; a blank one is fine (it means the default).
  const blocked = Object.entries(values).some(([k, v]) => v.trim() !== "" && !checks[k]?.ok);
  const save = () => {
    setError(""); setSaved(false);
    saveSettings(values)
      .then((s) => { setCurrent(s); setSaved(true); })
      .catch((e: Error) => setError(e.message));
  };

  return (
    <div className="backdrop">
      <div className="dialog" role="dialog" data-testid="settings">
        <h3>Settings</h3>
        <p className="dim">Where to read global skills, agents and prompts. Leave blank to use the provider&apos;s own folder.</p>
        {current && Object.entries(current.catalog_homes).map(([name, home]) => (
          <div key={name} className="settings-block" data-testid={`home-${name}`}>
            <b>{name}</b>
            <FolderField value={values[name] ?? ""} onChange={(v) => { setValues({ ...values, [name]: v }); setSaved(false); }} onResult={(c) => setChecks((s) => ({ ...s, [name]: c }))} />
            <span className="dim">Default: <code>{home.default}</code></span>
            <span className="dim" data-testid={`found-${name}`}>
              Found now: {home.found.prompts} prompts, {home.found.skills} skills, {home.found.agents} agents
            </span>
          </div>
        ))}
        {!current && !error && <p className="dim">Loading…</p>}
        {error && <div className="error" data-testid="settings-error">{error}</div>}
        {saved && <div className="folder-status"><span className="ok" data-testid="settings-saved">✓ Saved. The pickers use it straight away.</span></div>}
        <div className="card-actions">
          <button className="primary" data-testid="settings-save" disabled={blocked || !current} onClick={save}>Save</button>
          <button onClick={onClose}>Close</button>
        </div>
      </div>
    </div>
  );
}
