export type LiveState = "idle" | "live" | "working";

export const liveState = (s: { live: boolean; working: boolean }): LiveState => (s.working ? "working" : s.live ? "live" : "idle");

const TIPS: Record<LiveState, string> = {
  working: "Working - wrote events in the last minute",
  live: "Live - open, waiting (active within 2h)",
  idle: "Idle - closed or inactive for 2h+",
};

// idle = amber, live = hollow green ring, working = pulsing green dot. Subagent badges drop the label.
export function LiveBadge({ state, label = true }: { state: LiveState; label?: boolean }) {
  return (
    <span className={`live live-${state}`} title={TIPS[state]} data-testid="live-badge" data-state={state}>
      <span className="dot" />
      {label && state}
    </span>
  );
}
