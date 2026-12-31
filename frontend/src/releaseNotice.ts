import type { ReleaseNotice } from "./api";
import { fmtClock } from "./format";

// One plain sentence for why the web let go of a session by itself. It must say whether work was lost.
export function noticeText(n: ReleaseNotice): string {
  const when = fmtClock(n.at);
  const who = n.holder ? ` (${n.holder})` : "";
  const head = `A terminal opened this session${when ? ` at ${when}` : ""}${who}, so the web let go of it.`;
  return n.cancelled
    ? `${head} The turn that was running here was cancelled, and any approval cards were dismissed.`
    : `${head} Nothing was running here, so nothing was cancelled.`;
}
