// The backend marks matches with [[ ]]. Escape everything first, then turn the markers into
// <mark>, so text from a session can never inject HTML.
export function snippetToHtml(snippet: string): string {
  const escaped = snippet
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
  return escaped.replace(/\[\[/g, "<mark>").replace(/\]\]/g, "</mark>");
}
