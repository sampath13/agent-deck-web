// Remembers each session's chosen settings in localStorage (injectable for tests).
import { NO_SETTINGS, SETTING_KEYS, type SessionSettings } from "./sessionSettings";

type Store = Pick<Storage, "getItem" | "setItem">;
const keyFor = (provider: string, id: string) => `session-settings:${provider}:${id}`;

export function loadSettings(store: Store, provider: string, id: string): SessionSettings {
  try {
    const raw: unknown = JSON.parse(store.getItem(keyFor(provider, id)) ?? "null");
    if (typeof raw !== "object" || raw === null) return NO_SETTINGS;
    const saved = raw as Record<string, unknown>;
    const pick = (k: string) => (typeof saved[k] === "string" ? (saved[k] as string) : "");
    return Object.fromEntries(SETTING_KEYS.map((k) => [k, pick(k)])) as SessionSettings;
  } catch {
    return NO_SETTINGS; // unreadable or blocked storage: start from Default
  }
}

export function saveSettings(store: Store, provider: string, id: string, settings: SessionSettings): void {
  try {
    store.setItem(keyFor(provider, id), JSON.stringify(settings));
  } catch {
    /* storage full or blocked: the choice just won't survive a reload */
  }
}
