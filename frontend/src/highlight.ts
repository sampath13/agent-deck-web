// Paint every occurrence of the query inside ``root`` with the CSS Custom Highlight API. It styles
// text ranges without changing the page's markup; where the API is missing, the block outline that
// marks the current match still works.
export function paintHighlights(root: HTMLElement | null, query: string): void {
  if (typeof CSS === "undefined" || !("highlights" in CSS)) return;
  CSS.highlights.delete("find");
  const q = query.trim().toLowerCase();
  if (!root || !q) return;
  const ranges: Range[] = [];
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (node.parentElement?.closest(".find-bar")) continue; // not the search box itself
    const text = (node.textContent ?? "").toLowerCase();
    for (let at = text.indexOf(q); at >= 0; at = text.indexOf(q, at + q.length)) {
      const range = document.createRange();
      range.setStart(node, at);
      range.setEnd(node, at + q.length);
      ranges.push(range);
    }
  }
  if (ranges.length) CSS.highlights.set("find", new Highlight(...ranges));
}
