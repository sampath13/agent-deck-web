import { useState } from "react";
import { releaseSession, retrySession } from "./api";
import { startingLabel, type StartView } from "./startStatus";

interface Props {
  provider: string;
  id: string;
  view: Extract<StartView, { kind: "starting" | "failed" }>;
  onGone: () => void; // the failed session was dismissed: leave its page
}

// Replaces the composer while a session starts, and when a start failed: shows the reason, with
// Retry (same settings, new session) and Dismiss. A failure must never look like "Not running".
export function StartBar({ provider, id, view, onGone }: Props) {
  const [error, setError] = useState("");
  const fail = (e: unknown) => setError(e instanceof Error ? e.message : String(e));

  if (view.kind === "starting") {
    return (
      <div className="control">
        <div className="ownerbar" data-testid="starting">
          <span className="chip idle">{startingLabel(view.seconds)}</span>
          <span className="dim">Starting the agent. You can send a message when it is ready.</span>
        </div>
      </div>
    );
  }
  const retry = () => retrySession(provider, id).then((r) => { window.location.hash = `${provider}/${r.id}`; }).catch(fail);
  const dismiss = () => releaseSession(provider, id).then(onGone).catch(fail);
  return (
    <div className="control">
      <div className="ownerbar start-failed" role="alert" data-testid="start-failed">
        <span className="chip fail">Could not start</span>
        <span className="start-reason" data-testid="start-reason">{view.reason}</span>
        <span className="spacer" />
        <button className="primary" data-testid="start-retry" onClick={retry}>Retry</button>
        <button data-testid="start-dismiss" onClick={dismiss}>Dismiss</button>
        {error && <span className="error">{error}</span>}
      </div>
    </div>
  );
}
