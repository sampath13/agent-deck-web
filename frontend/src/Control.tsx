import { useEffect, useState } from "react";
import { type Decision, type ReleaseNotice, abortSession, decide, releaseSession, sendPrompt, setPermissionMode, takeOver } from "./api";
import { copyToClipboard } from "./CopyButton";
import { resumeCommand } from "./format";
import { applyPick } from "./pickerItems";
import { PromptPicker } from "./PromptPicker";
import { noticeText } from "./releaseNotice";
import { PermissionCards } from "./PermissionCards";
import { SettingsBar } from "./SettingsBar";
import { StartBar } from "./StartBar";
import type { StartView } from "./startStatus";
import { toSendOptions } from "./sessionSettings";
import { useCanSteer } from "./useCanSteer";
import { useSessionSettings } from "./useSessionSettings";
import { useControlStream } from "./useControlStream";

interface Props {
  provider: string;
  id: string;
  owner: "web" | "cli" | null;
  held: boolean; // this server holds the session for the web
  start: StartView; // starting, failed to start, ready, or not held here
  onGone: () => void; // a failed session was dismissed
  notice?: ReleaseNotice | null; // why the web let go of this session by itself
  cwd?: string; // the session's folder, so project-level prompts and skills are listed
  holder?: string; // when a terminal holds it: which one, so the person can find and exit it
  onChanged: () => void;
}

const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));

// The sticky bottom bar: permission cards, the owner bar, and the composer. Other states
// (read-only, not running, released) replace the composer.
export function Control({ provider, id, owner, held, start, onGone, holder, notice, cwd = "", onChanged }: Props) {
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const [prompt, setPrompt] = useState("");
  const [steer, setSteer] = useState(true);
  const [resume, setResume] = useState("");
  const [picking, setPicking] = useState(false);
  const [waiting, setWaiting] = useState(""); // sent into a running turn, not yet known to be read
  const stream = useControlStream(provider, id, held, onChanged);
  const settings = useSessionSettings(provider, id);
  const command = resumeCommand(provider, id);

  useEffect(() => { setError(""); setNote(""); setWaiting(""); }, [id]);
  useEffect(() => { if (!stream.working) setWaiting(""); }, [stream.working]);
  const canSteer = useCanSteer(provider);

  const run = (action: () => Promise<unknown>) => action().then(onChanged).catch((e) => setError(errorText(e)));
  const copyCommand = (cmd: string) => copyToClipboard(cmd).then((ok) => setNote(ok ? `Copied: ${cmd}` : "Could not copy"));

  // Shown above whichever state follows a release the web did not ask for, so it is never silent.
  const why = notice ? <div className="release-notice" role="status" data-testid="release-notice"><b>⚠</b> {noticeText(notice)}</div> : null;

  if (start.kind === "failed" || start.kind === "starting") {
    return <StartBar provider={provider} id={id} view={start} onGone={onGone} />;
  }
  if (resume) {
    return (
      <div className="control">
        <div className="ownerbar" data-testid="released">
          <span className="chip idle">released</span>
          <span>Resume in a terminal: <code>{resume}</code></span>
          <span className="spacer" />
          <button onClick={() => copyCommand(resume)}>Copy CLI command</button>
          {note && <span className="msg">{note}</span>}
        </div>
      </div>
    );
  }
  if (owner === "cli") {
    return (
      <div className="control">
        {why}
        <div className="ownerbar" data-testid="readonly-note">
          <span className="chip cli">Open in a terminal</span>
          <span className="banner">
            Read-only here.{holder && <> Held by <b data-testid="holder">{holder}</b>.</>} Exit it there and it becomes available again.
          </span>
        </div>
      </div>
    );
  }
  if (!held) {
    return (
      <div className="control">
        {why}
        <div className="ownerbar">
          <span className="chip idle">Not running</span>
          <span className="dim">Take it over to send messages from here.</span>
          <span className="spacer" />
          <button className="primary" data-testid="take-over" onClick={() => run(() => takeOver(provider, id))}>Take over &amp; continue here</button>
          {error && <span className="error">{error}</span>}
        </div>
      </div>
    );
  }

  const manualOn = stream.mode !== "allow-all";
  const enableAllowAll = () => {
    if (window.confirm("Allow all auto-approves everything except protected operations (git push, .env edits…). Continue?"))
      run(() => setPermissionMode(provider, id, "allow-all"));
  };
  const answer = (rid: string, d: Decision) => run(() => decide(provider, id, rid, d));
  // While a turn runs, a message can only go in if the provider can steer (or queue behind it).
  const blocked = stream.working && !canSteer;
  const steering = stream.working && canSteer && steer;
  const send = () => {
    const text = prompt.trim();
    if (!text || blocked) return;
    setPrompt("");
    setError("");
    sendWithSettings(text, false);
  };
  // A message that was not accepted goes back in the box, so it is never lost.
  const giveBack = (text: string) => setPrompt((now) => now || text);
  // Copilot may need the conversation compacted before a model or context-size switch: ask, then retry.
  const sendWithSettings = (text: string, compact: boolean): Promise<void> => {
    const midTurn = stream.working;
    return sendPrompt(provider, id, text, steering, { ...toSendOptions(settings.effective), ...(compact && { compact }) })
      .then(() => { if (midTurn) setWaiting(text); onChanged(); })
      .catch((e) => {
        const msg = errorText(e);
        if (!compact && msg.includes("NEEDS_COMPACTION:") && window.confirm("Switching needs the conversation compacted first. Compact it and send?"))
          return sendWithSettings(text, true);
        giveBack(text);
        setError(msg);
      });
  };

  return (
    <div className="control">
      <PermissionCards cards={stream.pending} onDecide={answer} />
      <div className="ownerbar" data-testid="owner-bar">
        <span className="chip web">web</span>
        {stream.working && <span className="working-label" data-testid="working"><span className="live live-working"><span className="dot" /></span> working…</span>}
        <span className="segmented">
          <span className="dim">Permissions:</span>
          <span className="group" role="group" aria-label="Permission mode">
            <button type="button" data-testid="mode-manual" aria-pressed={manualOn} className={manualOn ? "seg manual on" : "seg manual"} title="Ask me before each action" onClick={() => !manualOn && run(() => setPermissionMode(provider, id, "manual"))}>Manual</button>
            <button type="button" data-testid="mode-allow-all" aria-pressed={!manualOn} className={manualOn ? "seg allow-all" : "seg allow-all on"} title={`Approve everything except protected operations${manualOn ? "" : ` · ${stream.auto} auto-approved so far`}`} onClick={() => manualOn && enableAllowAll()}>Allow all</button>
          </span>
        </span>
        <span className="spacer" />
        {stream.working && <button className="fail" onClick={() => run(() => abortSession(provider, id))}>Stop</button>}
        <button onClick={() => copyCommand(command)}>Copy CLI command</button>
        <button data-testid="release" onClick={() => run(() => releaseSession(provider, id).then((r) => setResume(r.resume)))}>Release</button>
        {note && <span className="msg">{note}</span>}
        {error && <span className="error">{error}</span>}
      </div>
      {stream.error && <div className="error turn-error" role="alert" data-testid="turn-error">{stream.error}</div>}
      {waiting && (
        <div className="dim" role="status" data-testid="steer-waiting">
          Sent to the running turn: “{waiting}”. It appears in the conversation when the agent picks it up.
        </div>
      )}
      {settings.states && <SettingsBar states={settings.states} value={settings.effective} onChange={settings.change} />}
      {picking && (
        <PromptPicker provider={provider} cwd={cwd} onClose={() => setPicking(false)} onPick={(k, i) => { setPrompt(applyPick(prompt, k, i)); setPicking(false); }} />
      )}
      <div className="composer">
        <textarea
          data-testid="prompt" value={prompt} onChange={(e) => setPrompt(e.target.value)}
          placeholder={blocked ? "A turn is running. Type now, send when it ends (or press Stop)." : stream.working ? "Steer the running turn… (Ctrl+Enter)" : "Message… (Ctrl+Enter to send)"}
          onKeyDown={(e) => e.key === "Enter" && (e.metaKey || e.ctrlKey) && send()}
        />
        <div className="col">
          <button className="primary" data-testid="send" onClick={send} disabled={blocked} title={blocked ? "This agent cannot take a message during a turn" : undefined}>{steering ? "Steer" : "Send"}</button>
          <button data-testid="open-picker" onClick={() => setPicking(true)}>Prompts &amp; skills</button>
          {stream.working && canSteer && <label className="toggle-label"><input type="checkbox" checked={steer} onChange={(e) => setSteer(e.target.checked)} /> Steer</label>}
        </div>
      </div>
    </div>
  );
}
