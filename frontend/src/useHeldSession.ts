import { useCallback, useEffect, useRef, useState } from "react";
import { type HeldSession, fetchHeld } from "./api";
import { type StartView, startView } from "./startStatus";

const POLL_STARTING_MS = 1000;

// Follows one session in the server's list of sessions it holds. While it is starting it polls
// every second (to show "Starting… N s" and to notice a failure); otherwise `refresh` reads it on
// demand, so a quiet session costs nothing.
export function useHeldSession(provider: string, id: string) {
  const [held, setHeld] = useState<HeldSession | undefined>(undefined);
  const [now, setNow] = useState(Date.now());
  const seenAt = useRef(Date.now());

  const refresh = useCallback(() => {
    fetchHeld()
      .then((all) => {
        seenAt.current = Date.now();
        setNow(Date.now());
        setHeld(all.find((h) => h.provider === provider && h.id === id));
      })
      .catch(() => undefined);
  }, [provider, id]);

  useEffect(() => { setHeld(undefined); refresh(); }, [refresh]);

  const starting = held?.state === "starting";
  useEffect(() => {
    if (!starting) return;
    const poll = setInterval(refresh, POLL_STARTING_MS);
    const tick = setInterval(() => setNow(Date.now()), 500); // smooth seconds between polls
    return () => { clearInterval(poll); clearInterval(tick); };
  }, [starting, refresh]);

  const view: StartView = startView(held, now, seenAt.current);
  return { held, view, refresh };
}
