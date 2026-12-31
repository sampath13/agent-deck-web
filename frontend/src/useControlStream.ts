import { useEffect, useState } from "react";
import { type PermissionCard, type StreamEvent, streamUrl } from "./api";

export interface ControlState {
  working: boolean;
  mode: string;
  auto: number;
  pending: PermissionCard[];
  released: boolean;
  error: string; // why the last message failed ("" = nothing wrong); cleared when the next one is sent
}

const TURN_STARTS = ["ui.sent", "turn.start"];
const initial: ControlState = { working: false, mode: "manual", auto: 0, pending: [], released: false, error: "" };

// Pure reducer so the stream logic is easy to test without a browser.
export function reduce(state: ControlState, e: StreamEvent): ControlState {
  switch (e.type) {
    case "snapshot":
      return { ...state, working: e.working, mode: e.mode, auto: e.auto, error: e.error ?? "", pending: e.pending };
    case "permission.request": {
      const { type: _t, ...card } = e;
      return { ...state, pending: [...state.pending.filter((p) => p.id !== card.id), card] };
    }
    case "permission.resolved":
      return { ...state, pending: state.pending.filter((p) => p.id !== e.id) };
    case "permission.auto":
      return { ...state, auto: e.count };
    case "permission.mode":
      return { ...state, mode: e.mode, auto: 0 };
    case "event":
      return {
        ...state,
        ...(e.working !== undefined && { working: e.working }),
        ...(e.error ? { error: e.error } : TURN_STARTS.includes(e.event) && { error: "" }),
      };
    case "released":
      return { ...state, released: true, pending: [], working: false };
  }
}

// Subscribe to the session's server-sent events while it is controlled by the web.
export function useControlStream(provider: string, id: string, active: boolean, onEvent: () => void) {
  const [state, setState] = useState<ControlState>(initial);
  useEffect(() => {
    if (!active) return;
    setState(initial);
    const source = new EventSource(streamUrl(provider, id));
    source.onmessage = (m) => {
      const event = JSON.parse(m.data) as StreamEvent;
      setState((s) => reduce(s, event));
      if (event.type === "event" || event.type === "released" || event.type === "permission.mode") window.setTimeout(onEvent, 600);
    };
    return () => source.close();
  }, [provider, id, active]); // eslint-disable-line react-hooks/exhaustive-deps
  return state;
}
