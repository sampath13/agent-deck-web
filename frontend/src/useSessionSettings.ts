import { useCallback, useEffect, useMemo, useState } from "react";
import { fetchCatalog } from "./api";
import { type FieldStates, NO_SETTINGS, type SessionSettings, type SettingKey, type SettingsCatalog, fieldStates, reconcile } from "./sessionSettings";
import { loadSettings, saveSettings } from "./settingsStorage";

// The session's chosen settings plus what each select offers. `effective` is what to send: it is
// empty until the catalog has loaded, so an unchecked stored value can never go out.
export function useSessionSettings(provider: string, id: string) {
  const [catalog, setCatalog] = useState<SettingsCatalog | null>(null);
  const [stored, setStored] = useState<SessionSettings>(() => loadSettings(localStorage, provider, id));

  useEffect(() => setStored(loadSettings(localStorage, provider, id)), [provider, id]);
  useEffect(() => {
    let live = true;
    setCatalog(null);
    fetchCatalog(provider, "").then((c) => live && setCatalog(c)).catch(() => live && setCatalog(null));
    return () => { live = false; };
  }, [provider]);

  const effective = useMemo(() => (catalog ? reconcile(stored, catalog) : NO_SETTINGS), [catalog, stored]);
  const states: FieldStates | null = useMemo(() => (catalog ? fieldStates(catalog, effective) : null), [catalog, effective]);
  const change = useCallback((key: SettingKey, value: string) => {
    if (!catalog) return;
    const next = reconcile({ ...effective, [key]: value }, catalog);
    setStored(next);
    saveSettings(localStorage, provider, id, next);
  }, [catalog, effective, provider, id]);
  return { effective, states, change };
}
