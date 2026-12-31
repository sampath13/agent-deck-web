// Pure logic for the per-message settings (model, thinking level, context size): which choices a
// select offers, why one is disabled, and what is sent with a message. No React, no I/O.
import type { CatalogModel } from "./api";

export type SettingKey = "model" | "effort" | "tier";
export type SessionSettings = Record<SettingKey, string>;
export interface SettingSupport { changeable: boolean; reason: string }
export interface SettingsCatalog {
  models: CatalogModel[];
  settings?: Partial<Record<SettingKey, SettingSupport>>; // missing: every setting can change
}
export interface Choice { value: string; label: string }
export interface FieldState { label: string; choices: Choice[]; disabledReason: string }
export type FieldStates = Record<SettingKey, FieldState>;

export const SETTING_KEYS: SettingKey[] = ["model", "effort", "tier"];
export const NO_SETTINGS: SessionSettings = { model: "", effort: "", tier: "" };
const LABELS: Record<SettingKey, string> = { model: "Model", effort: "Thinking level", tier: "Context size" };

const titleCase = (s: string) => (s ? s[0].toUpperCase() + s.slice(1) : s);
const unique = <T,>(items: T[]) => [...new Set(items)];

// With the model on "Default" the session's own model is unknown here, so offer what any model has.
const modelsInScope = (models: CatalogModel[], modelId: string) =>
  modelId ? models.filter((m) => m.id === modelId) : models;

const effortChoices = (models: CatalogModel[]): Choice[] =>
  unique(models.flatMap((m) => m.efforts ?? [])).map((v) => ({ value: v, label: titleCase(v) }));

const tierChoices = (models: CatalogModel[]): Choice[] => {
  const seen = new Map<string, string>();
  for (const t of models.flatMap((m) => m.tiers ?? [])) if (!seen.has(t.id)) seen.set(t.id, t.name || t.id);
  return [...seen].map(([value, label]) => ({ value, label }));
};

function emptyReason(key: SettingKey, modelId: string): string {
  const what = key === "effort" ? "thinking levels" : "context sizes";
  return modelId ? `This model offers no choice of ${what}.` : `No model offers a choice of ${what}.`;
}

function fieldState(key: SettingKey, catalog: SettingsCatalog, modelId: string): FieldState {
  const label = LABELS[key];
  const support = catalog.settings?.[key];
  if (support && !support.changeable) {
    return { label, choices: [], disabledReason: support.reason || "This cannot change on a running session." };
  }
  const scope = modelsInScope(catalog.models, modelId);
  const choices =
    key === "model" ? catalog.models.map((m) => ({ value: m.id, label: m.name || m.id }))
    : key === "effort" ? effortChoices(scope) : tierChoices(scope);
  return { label, choices, disabledReason: choices.length ? "" : key === "model" ? "No models reported." : emptyReason(key, modelId) };
}

export function fieldStates(catalog: SettingsCatalog, settings: SessionSettings): FieldStates {
  return {
    model: fieldState("model", catalog, settings.model),
    effort: fieldState("effort", catalog, settings.model),
    tier: fieldState("tier", catalog, settings.model),
  };
}

// Drop any choice that is no longer on offer (another model, a disabled select, a changed catalog),
// so a stale value is never sent. "" is always valid: it means Default.
export function reconcile(settings: SessionSettings, catalog: SettingsCatalog): SessionSettings {
  const offered = (key: SettingKey, against: SessionSettings) =>
    fieldStates(catalog, against)[key].choices.some((c) => c.value === settings[key]) ? settings[key] : "";
  const model = offered("model", settings);
  const withModel = { ...settings, model }; // effort and context size are judged against the kept model
  return { model, effort: offered("effort", withModel), tier: offered("tier", withModel) };
}

// Only chosen settings go on the wire; "Default" sends nothing.
export function toSendOptions(settings: SessionSettings): Partial<SessionSettings> {
  return Object.fromEntries(SETTING_KEYS.filter((k) => settings[k]).map((k) => [k, settings[k]]));
}
