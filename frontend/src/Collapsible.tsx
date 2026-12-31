import { type KeyboardEvent, type ReactNode, useState } from "react";

interface Props {
  head: ReactNode; // the one-line summary shown next to the +/- toggle
  children: ReactNode; // the body: rendered only while open (lazy)
  defaultOpen?: boolean;
  open?: boolean; // pass these two to control it from outside (the side panel does)
  onOpenChange?: (open: boolean) => void;
  className?: string;
  testid?: string;
}

// The universal pattern: a head row with a +/- toggle, and a body that exists only while open.
// The head is clickable anywhere, and is a real keyboard control (role, tabIndex, Enter/Space,
// aria-expanded). Changes are instant: no animation.
export function Collapsible({ head, children, defaultOpen = false, open, onOpenChange, className = "", testid }: Props) {
  const [inner, setInner] = useState(defaultOpen);
  const isOpen = open ?? inner;
  const set = (next: boolean) => {
    onOpenChange?.(next);
    if (open === undefined) setInner(next);
  };
  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    // Ignore keys pressed inside a nested control (the Copy button), only react to the head itself.
    if (e.target === e.currentTarget && (e.key === "Enter" || e.key === " ")) {
      e.preventDefault();
      set(!isOpen);
    }
  };
  return (
    <div className={`collapsible ${className}`.trim()} data-open={isOpen}>
      <div className="head" role="button" tabIndex={0} aria-expanded={isOpen} data-testid={testid ?? "collapsible-head"} onClick={() => set(!isOpen)} onKeyDown={onKeyDown}>
        <span className="toggle" aria-hidden="true">{isOpen ? "−" : "+"}</span>
        {head}
      </div>
      {isOpen && <div className="body">{children}</div>}
    </div>
  );
}
