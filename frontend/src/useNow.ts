import { useEffect, useState } from "react";

// The current time, refreshed on an interval, so a state that depends on "how long ago" keeps
// itself right even when no new data arrives.
export function useNow(intervalMs: number): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), intervalMs);
    return () => clearInterval(timer);
  }, [intervalMs]);
  return now;
}
