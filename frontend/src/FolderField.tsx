import { useEffect, useState } from "react";
import { type FolderCheck, checkFolder, fetchRecentFolders, pickFolder } from "./api";

interface Props {
  value: string;
  onChange: (path: string) => void;
  onResult: (check: FolderCheck | null) => void; // null while unchecked or being checked
}

type View = { kind: "empty" } | { kind: "checking" } | { kind: "ok"; path: string } | { kind: "bad"; reason: string };

// A folder input that accepts a pasted path (including ~), validates it as you type, suggests
// recent folders, and can open Finder to choose one.
export function FolderField({ value, onChange, onResult }: Props) {
  const [view, setView] = useState<View>({ kind: "empty" });
  const [recents, setRecents] = useState<string[]>([]);
  const [picking, setPicking] = useState(false);
  const [pickError, setPickError] = useState("");

  useEffect(() => {
    fetchRecentFolders().then((r) => setRecents(r.folders)).catch(() => undefined);
  }, []);

  // Check the path shortly after the person stops typing; ignore answers that arrive late.
  useEffect(() => {
    if (!value.trim()) {
      setView({ kind: "empty" });
      onResult(null);
      return;
    }
    setView({ kind: "checking" });
    onResult(null);
    let current = true;
    const timer = setTimeout(() => {
      checkFolder(value)
        .then((c) => {
          if (!current) return;
          setView(c.ok ? { kind: "ok", path: c.path } : { kind: "bad", reason: c.reason });
          onResult(c);
        })
        .catch(() => current && setView({ kind: "bad", reason: "Could not check that folder." }));
    }, 350);
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [value]); // eslint-disable-line react-hooks/exhaustive-deps

  const browse = () => {
    setPicking(true);
    setPickError("");
    pickFolder()
      .then((r) => r.path && onChange(r.path))
      .catch((e: Error) => setPickError(e.message))
      .finally(() => setPicking(false));
  };

  return (
    <div className="folder-field">
      <div className="folder-row">
        <input
          data-testid="ns-cwd" list="recent-folders" value={value} spellCheck={false}
          placeholder="Paste a folder path (~ works) or choose in Finder"
          onChange={(e) => onChange(e.target.value)}
        />
        <button type="button" data-testid="ns-browse" disabled={picking} onClick={browse} title="Choose a folder in Finder">
          {picking ? "Choosing…" : "Browse…"}
        </button>
      </div>
      <datalist id="recent-folders">{recents.map((r) => <option key={r} value={r} />)}</datalist>
      <div className="folder-status" data-testid="ns-folder-status">
        {view.kind === "checking" && <span className="dim">Checking…</span>}
        {view.kind === "ok" && <span className="ok">✓ {view.path}</span>}
        {view.kind === "bad" && <span className="error">{view.reason}</span>}
        {view.kind === "empty" && recents.length > 0 && <span className="dim">Recent folders appear as you click the box.</span>}
        {pickError && <span className="error"> {pickError}</span>}
      </div>
    </div>
  );
}
