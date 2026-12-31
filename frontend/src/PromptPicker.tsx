import { useEffect, useState } from "react";
import { type PickerItem, fetchCatalog } from "./api";
import { KIND_LABEL, type PickerKind, filterItems } from "./pickerItems";

type Items = Record<PickerKind, PickerItem[]>;
const KINDS: PickerKind[] = ["prompts", "skills", "agents"];

// A modal list of the provider's prompts, skills and agents. Picking one hands it back to the composer.
export function PromptPicker({ provider, cwd, onPick, onClose }: { provider: string; cwd: string; onPick: (k: PickerKind, i: PickerItem) => void; onClose: () => void }) {
  const [items, setItems] = useState<Items | null>(null);
  const [failed, setFailed] = useState(false);
  const [kind, setKind] = useState<PickerKind>("prompts");
  const [query, setQuery] = useState("");

  useEffect(() => {
    let live = true;
    fetchCatalog(provider, cwd)
      .then((c) => live && setItems({ prompts: c.prompts ?? [], skills: c.skills ?? [], agents: c.agents ?? [] }))
      .catch(() => live && setFailed(true));
    return () => { live = false; };
  }, [provider, cwd]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const shown = items ? filterItems(items[kind], query) : [];
  return (
    <div className="backdrop" onClick={onClose}>
      <div className="dialog picker" role="dialog" data-testid="picker" onClick={(e) => e.stopPropagation()}>
        <h3>Prompts &amp; skills</h3>
        <div className="picker-tabs" role="tablist">
          {KINDS.map((k) => (
            <button key={k} role="tab" aria-selected={kind === k} className={kind === k ? "on" : ""} data-testid={`tab-${k}`} onClick={() => setKind(k)}>
              {KIND_LABEL[k]}{items ? ` (${items[k].length})` : ""}
            </button>
          ))}
        </div>
        <input autoFocus data-testid="picker-search" placeholder="Search…" value={query} onChange={(e) => setQuery(e.target.value)} />
        <div className="picker-list">
          {failed && <p className="error">Could not load the list.</p>}
          {!items && !failed && <p className="dim">Loading…</p>}
          {items && shown.length === 0 && (
            <p className="dim" data-testid="picker-empty">
              {items[kind].length === 0 ? `No ${kind} found. Check the folder in Settings (the gear in the left panel).` : "Nothing matches."}
            </p>
          )}
          {shown.map((i) => (
            <div key={`${i.source}:${i.name}`} className="pick" role="button" tabIndex={0} data-testid="pick-row" onClick={() => onPick(kind, i)} onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && onPick(kind, i)}>
              <b>{kind === "skills" ? i.command || `/${i.name}` : i.name}</b>
              {i.source && <span className="chip">{i.source}</span>}
              {i.description && <div className="dim">{i.description}</div>}
            </div>
          ))}
        </div>
        <div className="card-actions"><button onClick={onClose}>Close</button></div>
      </div>
    </div>
  );
}
