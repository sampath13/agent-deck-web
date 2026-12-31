import { type MouseEvent, useEffect, useRef, useState } from "react";

// Copy text to the clipboard. The async Clipboard API needs a secure context (localhost counts);
// if it is refused, fall back to the old select-and-copy trick. Returns whether it worked.
export async function copyToClipboard(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    // fall through to the legacy path
  }
  try {
    const area = document.createElement("textarea");
    area.value = text;
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    const ok = document.execCommand("copy");
    area.remove();
    return ok;
  } catch {
    return false;
  }
}

type State = "idle" | "done" | "failed";

// A small "Copy" button for a card. `text` may be a function so large content is only built on
// click. It works inside a <summary> too: the click does not toggle the surrounding <details>.
export function CopyButton({ text, label = "Copy" }: { text: string | (() => string); label?: string }) {
  const [state, setState] = useState<State>("idle");
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(timer.current), []);

  const onClick = (e: MouseEvent) => {
    e.preventDefault();
    e.stopPropagation();
    void copyToClipboard(typeof text === "function" ? text() : text).then((ok) => {
      setState(ok ? "done" : "failed");
      window.clearTimeout(timer.current);
      timer.current = window.setTimeout(() => setState("idle"), 1500);
    });
  };

  return (
    <button
      type="button"
      className={`copy-btn ${state}`}
      data-testid="copy"
      aria-label={label}
      title={label}
      onClick={onClick}
    >
      {state === "done" ? "Copied ✓" : state === "failed" ? "Couldn't copy" : label}
    </button>
  );
}
