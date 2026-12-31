import type { PickerItem } from "./api";

export type PickerKind = "prompts" | "skills" | "agents";
export const KIND_LABEL: Record<PickerKind, string> = { prompts: "Prompts", skills: "Skills", agents: "Agents" };

// Case-insensitive match on name and description; an empty query keeps everything.
export function filterItems(items: PickerItem[], query: string): PickerItem[] {
  const q = query.trim().toLowerCase();
  if (!q) return items;
  return items.filter((i) => `${i.name} ${i.description ?? ""}`.toLowerCase().includes(q));
}

// What picking an item puts in the message box. A prompt brings its whole text, a skill its slash
// command, an agent a plain request to use it. Existing text is kept, on a new line.
export function insertion(kind: PickerKind, item: PickerItem): string {
  if (kind === "prompts") return (item.body ?? "").trim() || item.name;
  if (kind === "skills") return `${item.command || `/${item.name}`} `;
  return `Use the ${item.name} agent: `;
}

export function applyPick(current: string, kind: PickerKind, item: PickerItem): string {
  const add = insertion(kind, item);
  return current.trim() ? `${current.replace(/\s+$/, "")}\n${add}` : add;
}
