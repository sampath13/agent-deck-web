// Pure helpers for the job results screen (kept out of the component so they are easy to test).
import type { JobColumn, JobFilter, JobItem } from "./api";

export { relativeTime } from "./format";

export function renderTemplate(template: string, values: Record<string, unknown>): string {
  return template.replace(/\{\{\s*([\w.-]+)\s*\}\}/g, (whole, name: string) =>
    name in values ? String(values[name] ?? "") : whole,
  );
}

export const storyLine = (template: string, item: JobItem) => renderTemplate(template, item);

export function sessionName(items: JobItem[]): string {
  const keys = items.slice(0, 3).map((i) => i.key);
  const more = items.length > 3 ? ` +${items.length - 3}` : "";
  return `Stories: ${keys.join(", ")}${more}`;
}

export function firstMessage(
  template: string,
  lineTemplate: string,
  instruction: string,
  items: JobItem[],
): string {
  const stories = items.map((i) => storyLine(lineTemplate, i)).join("\n");
  return renderTemplate(template, { instruction, stories });
}

export type Selected = Record<string, string[]>; // field -> chosen values

const valueOf = (item: JobItem, field: string): string => {
  const v = item[field];
  return v === undefined || v === null ? "" : String(v);
};

export function applyFilters(items: JobItem[], selected: Selected): JobItem[] {
  return items.filter((item) =>
    Object.entries(selected).every(([field, values]) => values.length === 0 || values.includes(valueOf(item, field))),
  );
}

// Chip filters: counts, most common first. Select filters: values sorted descending, numeric-aware.
export function filterOptions(items: JobItem[], filter: JobFilter): { value: string; count: number }[] {
  const counts = new Map<string, number>();
  for (const item of items) counts.set(valueOf(item, filter.field), (counts.get(valueOf(item, filter.field)) ?? 0) + 1);
  const rows = [...counts].map(([value, count]) => ({ value, count }));
  if (filter.kind === "select") {
    return rows.sort((a, b) => b.value.localeCompare(a.value, undefined, { numeric: true }));
  }
  return rows.filter((r) => r.value !== "").sort((a, b) => b.count - a.count || a.value.localeCompare(b.value));
}

export function matchesText(item: JobItem, columns: JobColumn[], text: string): boolean {
  const needle = text.trim().toLowerCase();
  if (!needle) return true;
  return columns.some((c) => valueOf(item, c.field).toLowerCase().includes(needle)) ||
    valueOf(item, "title").toLowerCase().includes(needle);
}

export const PRIORITY_CLASS: Record<string, string> = {
  highest: "p-highest", high: "p-high", medium: "p-medium", low: "p-low", lowest: "p-lowest",
};

// Which job to show: the person's last choice if it still exists, else the conventional "work-items",
// else the first one. Jobs with a broken config are never chosen automatically.
export function chooseJob(jobs: { name: string; problem: string }[], saved: string): string {
  const usable = jobs.filter((j) => !j.problem);
  return [saved, "work-items"].find((n) => usable.some((j) => j.name === n)) ?? usable[0]?.name ?? "";
}
