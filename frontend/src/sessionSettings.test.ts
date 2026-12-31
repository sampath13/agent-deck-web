import { describe, expect, it } from "vitest";
import { NO_SETTINGS, type SettingsCatalog, fieldStates, reconcile, toSendOptions } from "./sessionSettings";
import { loadSettings, saveSettings } from "./settingsStorage";

const catalog: SettingsCatalog = {
  models: [
    { id: "small", name: "Small", efforts: ["low", "high"], tiers: [] },
    { id: "large", name: "Large", efforts: ["high", "max"], tiers: [{ id: "default", name: "Standard" }, { id: "long_context", name: "Long context" }] },
  ],
};
const memory = () => {
  const data = new Map<string, string>();
  return { getItem: (k: string) => data.get(k) ?? null, setItem: (k: string, v: string) => void data.set(k, v) };
};

describe("fieldStates", () => {
  it("lists models and, with the model on Default, the union of what any model offers", () => {
    const s = fieldStates(catalog, NO_SETTINGS);
    expect(s.model.choices.map((c) => c.label)).toEqual(["Small", "Large"]);
    expect(s.effort.choices.map((c) => c.value)).toEqual(["low", "high", "max"]);
    expect(s.tier.choices.map((c) => c.label)).toEqual(["Standard", "Long context"]);
    expect(s.effort.disabledReason).toBe("");
  });
  it("narrows to the chosen model and disables a select the model has no choices for", () => {
    const s = fieldStates(catalog, { ...NO_SETTINGS, model: "small" });
    expect(s.effort.choices.map((c) => c.value)).toEqual(["low", "high"]);
    expect(s.tier.choices).toEqual([]);
    expect(s.tier.disabledReason).toMatch(/this model offers no choice of context sizes/i);
  });
  it("shows the provider's reason when a setting cannot change mid-session", () => {
    const fixed = { ...catalog, settings: { effort: { changeable: false, reason: "Set when the session starts." } } };
    const s = fieldStates(fixed, NO_SETTINGS);
    expect(s.effort.disabledReason).toBe("Set when the session starts.");
    expect(s.effort.choices).toEqual([]);
    expect(s.model.disabledReason).toBe(""); // unspecified means changeable
  });
});

describe("reconcile and toSendOptions", () => {
  it("drops choices the current model or catalog no longer offers", () => {
    expect(reconcile({ model: "small", effort: "max", tier: "long_context" }, catalog)).toEqual({ model: "small", effort: "", tier: "" });
    expect(reconcile({ model: "gone", effort: "low", tier: "" }, catalog)).toEqual({ model: "", effort: "low", tier: "" });
  });
  it("never keeps a value for a disabled select", () => {
    const fixed = { ...catalog, settings: { effort: { changeable: false, reason: "x" } } };
    expect(reconcile({ model: "", effort: "high", tier: "" }, fixed).effort).toBe("");
  });
  it("sends only what was chosen", () => {
    expect(toSendOptions(NO_SETTINGS)).toEqual({});
    expect(toSendOptions({ model: "large", effort: "", tier: "long_context" })).toEqual({ model: "large", tier: "long_context" });
  });
});

describe("settings storage", () => {
  it("remembers a choice per session", () => {
    const store = memory();
    saveSettings(store, "copilot", "a", { model: "m", effort: "low", tier: "" });
    expect(loadSettings(store, "copilot", "a")).toEqual({ model: "m", effort: "low", tier: "" });
    expect(loadSettings(store, "copilot", "b")).toEqual(NO_SETTINGS);
  });
  it("falls back to Default on junk or failing storage", () => {
    const store = memory();
    store.setItem("session-settings:x:y", "{not json");
    expect(loadSettings(store, "x", "y")).toEqual(NO_SETTINGS);
    expect(loadSettings({ getItem: () => { throw new Error("blocked"); }, setItem: () => {} }, "x", "y")).toEqual(NO_SETTINGS);
    store.setItem("session-settings:x:z", JSON.stringify({ model: 5, effort: "high" }));
    expect(loadSettings(store, "x", "z")).toEqual({ model: "", effort: "high", tier: "" });
  });
});
