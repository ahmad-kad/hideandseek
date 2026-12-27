import { AppMark } from "./icons";

// Show-style cards: white stock, a hexagon icon, a heavy two-line title. Curses are text cards.
const S = { fill: "none", stroke: "currentColor", strokeWidth: 3.2, strokeLinecap: "round" as const, strokeLinejoin: "round" as const };
const HEX = "M32 4 56 18v28L32 60 8 46V18z";

function Hex({ children, badge, corner }: { children: React.ReactNode; badge?: string | number; corner?: string }) {
  return (
    <span className="hexicon">
      <svg viewBox="0 0 64 64" aria-hidden="true"><path d={HEX} {...S} />{children}</svg>
      {badge !== undefined && <b className="hex-badge">{badge}</b>}
      {corner && <b className="hex-corner">{corner}</b>}
    </span>
  );
}

const Glyph = {
  veto: <><rect x="23" y="18" width="18" height="26" rx="3" {...S} /><path d="M18 48 46 16" {...S} /></>,
  randomize: <><path d="M32 16 47 24v16l-15 8-15-8V24z" {...S} /><path d="M17 24l15 8 15-8M32 32v16" {...S} /><circle cx="24" cy="36" r="1.8" fill="currentColor" /><circle cx="40" cy="36" r="1.8" fill="currentColor" /><path d="M29.5 22.5a2.5 2.5 0 1 1 3.5 2.2c-.7.3-1 .8-1 1.4" {...S} strokeWidth={2.2} /></>,
  duplicate: <><rect x="20" y="20" width="16" height="22" rx="3" {...S} /><rect x="27" y="15" width="16" height="22" rx="3" {...S} fill="#fff" /><path d="M35 22v8M31 26h8" {...S} /></>,
  stack: <><rect x="26" y="15" width="15" height="21" rx="3" {...S} /><rect x="22" y="19" width="15" height="21" rx="3" {...S} fill="#fff" /><rect x="18" y="23" width="15" height="21" rx="3" {...S} fill="#fff" /></>,
  expand: <><rect x="20" y="18" width="16" height="23" rx="3" {...S} /><path d="M41 22v14M34 29h14" {...S} /></>,
  move: <><path d="M32 15v12l13 7v3l-13-4v8l5 3v2l-5-1.5-5 1.5v-2l5-3v-8l-13 4v-3l13-7V15" {...S} /></>,
  clock: <><circle cx="32" cy="32" r="15" {...S} /><path d="M32 32V17a15 15 0 0 1 15 15z" fill="currentColor" /></>,
  star: <><path d="M32 17l4.4 9 9.6 1.4-7 6.8 1.7 9.6L32 39.3l-8.7 4.5 1.7-9.6-7-6.8 9.6-1.4z" {...S} /></>,
};

function powerupFace(card: any): [JSX.Element, string, string, string | number | undefined, string | undefined] {
  const d = String(card.def || "");
  if (d === "veto") return [Glyph.veto, "Veto", "question", undefined, undefined];
  if (d === "randomize") return [Glyph.randomize, "Randomize", "question", undefined, undefined];
  if (d === "duplicate") return [Glyph.duplicate, "Duplicate", "another card", undefined, undefined];
  if (d === "move") return [Glyph.move, "Move", "new hiding zone", undefined, undefined];
  if (card.expand) return [Glyph.expand, `Draw ${card.draw || 1},`, `expand +${card.expand}`, undefined, undefined];
  if (card.discard && card.draw) return [Glyph.stack, `Discard ${card.discard},`, `draw ${card.draw}`, `+${card.draw}`, `-${card.discard}`];
  return [Glyph.star, card.name, "", undefined, undefined];
}

export function DeckBack() {
  return (
    <div className="card back" aria-label="Deck">
      <AppMark size={48} />
    </div>
  );
}

export function GameCard({ card, selected, onClick }: { card: any; selected?: boolean; onClick?: () => void }) {
  const cls = `card ${onClick ? "selectable" : ""} ${selected ? "selected" : ""}`;
  const role = onClick ? "button" : undefined;
  if (card.type === "curse") {
    return (
      <div className={`${cls} curse`} onClick={onClick} role={role} title={card.text}>
        <div className="curse-title">{card.name}</div>
        <div className="ctext">{card.text}</div>
        {(card.duration_min || card.blocks) && (
          <div className="cmeta">{card.duration_min ? `${card.duration_min} min` : ""}{card.duration_min && card.blocks ? " · " : ""}{card.blocks ? `blocks ${String(card.blocks).replace("+", " and ")}` : ""}</div>
        )}
        <div className="cost"><b>Casting cost:</b> {card.cost_label}</div>
      </div>
    );
  }
  if (card.type === "time_bonus") {
    return (
      <div className={`${cls} face tier-${card.tier}`} onClick={onClick} role={role} title={`${card.minutes} minute time bonus. Keep it in hand.`}>
        <Hex badge={card.minutes}>{Glyph.clock}</Hex>
        <div className="ctitle">{card.minutes} minute</div>
        <div className="ctitle">bonus</div>
      </div>
    );
  }
  const [glyph, title, sub, badge, corner] = powerupFace(card);
  return (
    <div className={`${cls} face powerup`} onClick={onClick} role={role} title={card.text}>
      <Hex badge={badge} corner={corner}>{glyph}</Hex>
      <div className="ctitle">{title}</div>
      {sub && <div className="csub">{sub}</div>}
    </div>
  );
}
