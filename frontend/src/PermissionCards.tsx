import { useState } from "react";
import type { Decision, PermissionCard } from "./api";
import { CopyButton } from "./CopyButton";

function Perm({ card, onDecide }: { card: PermissionCard; onDecide: (id: string, d: Decision) => void }) {
  const [raw, setRaw] = useState(false);
  return (
    <div className={card.protected ? "perm protected" : "perm"} data-testid="permission-card">
      <CopyButton text={card.command} label="Copy command" />
      <div className="perm-head">
        <span>⚠ Permission requested</span>
        <span className="dim">{card.kind}</span>
        {card.sandbox_bypass && <span className="chip owner">sandbox bypass</span>}
      </div>
      {card.intention && <div className="dim">{card.intention}</div>}
      <pre>{card.command}</pre>
      {card.protected && <div className="why-fail">Protected operation: this always asks, even in Allow all.</div>}
      <div className="actions">
        <button className="ok" onClick={() => onDecide(card.id, "allow")}>Allow once</button>
        {card.session_option && <button className="ok" onClick={() => onDecide(card.id, "allow-session")}>{card.session_option}</button>}
        <button className="fail" onClick={() => onDecide(card.id, "deny")}>Deny</button>
        <button onClick={() => setRaw(!raw)}>Details</button>
      </div>
      {raw && <pre>{JSON.stringify(card, null, 2)}</pre>}
    </div>
  );
}

// Inline approval prompts, stacked above the owner bar. Protected cards never offer "for session".
export function PermissionCards({ cards, onDecide }: { cards: PermissionCard[]; onDecide: (id: string, d: Decision) => void }) {
  if (cards.length === 0) return null;
  return <div className="cards">{cards.map((c) => <Perm key={c.id} card={c} onDecide={onDecide} />)}</div>;
}
