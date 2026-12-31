import { createContext, useContext, useEffect, useRef, useState } from "react";

// What the in-session search currently points at. Components compare by object identity.
export interface FindState {
  target: object | null;
  reveal: ReadonlySet<object>;
}

export const FindContext = createContext<FindState>({ target: null, reveal: new Set() });

// ``data-find`` marks the block the search is on (used for styling and scrolling).
export function useFindMark(item: object): "current" | undefined {
  return useContext(FindContext).target === item ? "current" : undefined;
}

// Open/closed state that the search can force open. What the search opened it also closes again when
// it moves to another match (so typing does not leave a trail of open sections). Anything the person
// opened or toggled is left alone, and closing the search keeps the current match open to read.
export function useRevealable(item: object): [boolean, (open: boolean) => void] {
  const { target, reveal } = useContext(FindContext);
  const [open, setOpen] = useState(() => reveal.has(item));
  const bySearch = useRef(reveal.has(item));
  useEffect(() => {
    if (reveal.has(item)) {
      setOpen((was) => {
        if (!was) bySearch.current = true;
        return true;
      });
    } else if (target && bySearch.current) {
      bySearch.current = false;
      setOpen(false);
    }
  }, [target, reveal, item]);
  const toggle = (next: boolean) => {
    bySearch.current = false;
    setOpen(next);
  };
  return [open, toggle];
}
