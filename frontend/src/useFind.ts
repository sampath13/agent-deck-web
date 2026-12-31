import { useCallback, useEffect, useMemo, useState } from "react";
import type { Subagent, Turn } from "./api";
import type { FindState } from "./findContext";
import { findMatches, step } from "./findMatches";

const NONE: Turn[] = [];
const NO_SUBS: Subagent[] = [];

// State of the in-session search: whether it is open, the query, and which match is current.
export function useFind(turns: Turn[] = NONE, subagents: Subagent[] = NO_SUBS) {
  const [open, setOpen] = useState(false);
  const [query, setQueryText] = useState("");
  const [index, setIndex] = useState(0);
  const [nonce, setNonce] = useState(0); // bumps on every move, so the page scrolls again
  const matches = useMemo(() => (open ? findMatches(turns, subagents, query) : []), [open, turns, subagents, query]);
  const at = matches.length ? Math.min(index, matches.length - 1) : 0; // a live refresh can shrink the list
  const current = matches[at] ?? null;
  const state: FindState = useMemo(
    () => ({ target: current?.target ?? null, reveal: new Set(current?.reveal ?? []) }),
    [current?.target], // eslint-disable-line react-hooks/exhaustive-deps
  );

  const setQuery = useCallback((q: string) => { setQueryText(q); setIndex(0); setNonce((n) => n + 1); }, []);
  const move = useCallback((delta: number) => { setIndex((i) => step(Math.min(i, matches.length - 1), delta, matches.length)); setNonce((n) => n + 1); }, [matches.length]);
  const close = useCallback(() => { setOpen(false); setQueryText(""); setIndex(0); }, []);

  // Cmd/Ctrl+F opens this search, which (unlike the browser's) also sees collapsed content. Pressed
  // again inside the box, it falls through to the browser's own find.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.metaKey || e.ctrlKey) || e.key.toLowerCase() !== "f") return;
      const box = document.querySelector<HTMLInputElement>("[data-testid=find-input]");
      if (box && document.activeElement === box) return;
      e.preventDefault();
      setOpen(true);
      box?.focus();
      box?.select();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return { open, setOpen, query, setQuery, matches, index: at, current, state, nonce, move, close };
}
