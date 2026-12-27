import { useEffect, useState } from "react";
import { Modal } from "../common";
import { DeckBack, GameCard } from "../Cards";
import { CATEGORY_LABEL, teamOf } from "../util";
import { Tilt, sparkAt } from "../fx";

const FAN_SPREAD_MAX = 5;   // past this many cards the fan tightens instead of running off the panel

/** The hand held as a fan: tap lifts a card (selected), tap again drops it. */
export function HandFan({ cards, limit, selected, onPick }: any) {
  const n = cards.length;
  const tight = n > FAN_SPREAD_MAX ? FAN_SPREAD_MAX / n : 1;
  if (!n) return <div className="hand-fan empty"><span className="small muted">No cards yet. Answering questions draws them.</span></div>;
  return (
    <div className="hand-fan" style={{ ["--tight" as any]: tight }} aria-label={`Hand: ${n} of ${limit} cards`}>
      {cards.map((c: any, i: number) => {
        const on = selected?.includes(c.uid);
        return (
          <button type="button" key={c.uid} className={`hand-fan-slot ${on ? "picked" : ""}`} aria-pressed={on}
                  style={{ ["--i" as any]: i - (n - 1) / 2, zIndex: on ? 50 + i : i }}
                  onClick={(e) => { if (!on) sparkAt(e.currentTarget); onPick(c.uid); }}>
            <Tilt className="fan-card" max={10}><GameCard card={c} /></Tilt>
          </button>
        );
      })}
    </div>
  );
}

/** A peek at the hand on the map; tapping it opens the Cards panel. */
export function HandDock({ cards, onOpen }: { cards: any[]; onOpen: () => void }) {
  if (!cards.length) return null;
  const shown = cards.slice(0, FAN_SPREAD_MAX);
  return (
    <button type="button" className="hand-dock" onClick={onOpen} aria-label={`Open your hand (${cards.length} cards)`}>
      {shown.map((c, i) => (
        <span key={c.uid} className="hand-dock-card" style={{ ["--i" as any]: i - (shown.length - 1) / 2 }}><GameCard card={c} /></span>
      ))}
      <b className="hand-dock-count">{cards.length}</b>
    </button>
  );
}

export function HandTray({ cards, limit, selected, onPick, felt = "grey" }: any) {
  const slots = Math.max(limit, cards.length);
  return (
    <div className={`tray felt-${felt}`}>
      {Array.from({ length: slots }, (_, i) => cards[i]
        ? <GameCard key={cards[i].uid} card={cards[i]} selected={selected?.includes(cards[i].uid)} onClick={onPick ? () => onPick(cards[i].uid) : undefined} />
        : <span key={`slot-${i}`} className="slot" aria-hidden="true" />)}
    </div>
  );
}

export function CardsPanel({ view, run, onPlay }: any) {
  const r = view.round;
  const [sel, setSel] = useState<string[]>([]);
  const hands = Object.entries(r.hands) as [string, any][];
  const [hk, setHk] = useState(hands[0]?.[0]);
  const h = r.hands[hk] || hands[0]?.[1];
  useEffect(() => { setSel((s) => s.filter((u) => h?.cards.some((c: any) => c.uid === u))); }, [h?.cards.length]);
  if (!h) return null;
  const asks = r.asks || [];
  const paid = asks.filter((a: any) => a.status === "answered" && !a.overdue).length;
  const forfeited = asks.filter((a: any) => a.overdue).length;
  const one = sel.length === 1 ? h.cards.find((c: any) => c.uid === sel[0]) : null;
  const pick = (u: string) => setSel(sel.includes(u) ? sel.filter((x) => x !== u) : [...sel, u]);
  // Powerups with nothing to pick play on the first tap. Move keeps its dialog for the warning,
  // and Veto/Randomize only skip it when exactly one question could be the target.
  const openForHand = asks.filter((a: any) => a.status === "open" && a.hand_key === hk);
  const targetsAsk = ["veto", "randomize"].includes(one?.def);
  const direct = one?.type === "powerup" && !one.discard && one.def !== "duplicate" && !one.def?.startsWith("discard")
    && one.def !== "move" && (!targetsAsk || openForHand.length === 1);
  function play() {
    if (!direct) { onPlay({ card: one, hand: hk }); setSel([]); return; }
    const cmd: any = { type: "play", uid: one.uid };
    if (targetsAsk) cmd.ask = openForHand[0].id;
    run(cmd, `Played ${one.name}`).then(() => setSel([])).catch(() => {});
  }
  return (
    <>
      {hands.length > 1 && <div className="btn-grid">{hands.map(([k]) => <button key={k} className={`chip ${k === hk ? "on" : ""}`} onClick={() => { setHk(k); setSel([]); }}>vs {teamOf(view, k)?.name}</button>)}</div>}
      <div className="hand-head">
        <span><b>{h.cards.length}</b>/{h.limit} cards</span><span>Deck {h.deck_left}</span><span>+{Math.round(h.bonus_min)} min held</span>
      </div>
      <HandFan cards={h.cards} limit={h.limit} selected={sel} onPick={pick} />
      <div className="hand-actions">
        {one && one.type !== "time_bonus" && <button className="primary" onClick={play}>{one.type === "curse" ? "Cast curse…" : direct ? "Play card" : "Play card…"}</button>}
        {sel.length > 0 && <button className="danger" onClick={() => {
          if (!confirm(`Discard ${sel.length} card${sel.length > 1 ? "s" : ""}? Discarded cards don't come back.`)) return;
          run({ type: "discard", uids: sel }, "Discarded").then(() => setSel([])).catch(() => {});
        }}>Discard {sel.length}</button>}
        {sel.length > 0 && <button className="ghost" onClick={() => setSel([])}>Clear</button>}
        {!sel.length && <span className="small muted">Tap a card to play or discard it.</span>}
      </div>
      {one && one.type !== "curse" && one.text && <div className="suggest small">{one.text}</div>}
      <div className="small muted">An answer before the clock runs out pays a draw, and you keep part of it. {paid} paid. {forfeited} ran out and paid nothing. A full hand swaps a card instead of growing.</div>
    </>
  );
}

export function KeepDialog({ draw, hand, run }: any) {
  const [keep, setKeep] = useState<string[]>([]);
  const [replace, setReplace] = useState<string[]>([]);
  useEffect(() => { setKeep([]); setReplace([]); }, [draw.id]);
  useEffect(() => {
    setReplace((prev) => prev.filter((u) => hand?.cards?.some((c: any) => c.uid === u)));
  }, [hand?.cards]);
  const room = (hand?.limit ?? 6) - (hand?.cards?.length ?? 0);
  const overflow = Math.max(0, keep.length - room);
  const needSwap = Math.max(0, draw.keep - room);
  const toggle = (u: string) => setKeep(keep.includes(u) ? keep.filter((x) => x !== u) : keep.length < draw.keep ? [...keep, u] : [...keep.slice(1), u]);
  const swap = (u: string) => setReplace(replace.includes(u) ? replace.filter((x) => x !== u) : [...replace, u]);
  const canSubmit = replace.length === overflow;
  const submitLabel = keep.length === 0 ? "Skip (keep none)" : overflow > 0 ? "Swap and keep" : `Keep ${keep.length}`;
  return (
    <Modal onClose={() => {}} className="felt-modal">
      <div className="felt-head">
        <span className="felt-kicker">Reward for answering (optional)</span>
        <h2>Draw {draw.cards.length}, keep up to {draw.keep}</h2>
      </div>
      <div className="felt-body">
        <div className="draw-row">
          {draw.cards.map((c: any) => <GameCard key={c.uid} card={c} selected={keep.includes(c.uid)} onClick={() => toggle(c.uid)} />)}
        </div>
        {hand?.cards?.length > 0 && (needSwap > 0 || overflow > 0) && <>
          <div className="felt-note">
            Hand ({hand.cards.length}/{hand.limit}): {overflow > 0 ? `pick ${overflow} to swap out, or delete cards to make room.` : "tap cards to delete if you want room."}
          </div>
          <HandTray cards={hand.cards} limit={hand.limit} selected={replace} onPick={swap} felt="dark" />
        </>}
      </div>
      <div className="felt-foot">
        <span className="grow felt-note">
          {keep.length}/{draw.keep} kept{overflow > 0 ? ` · ${replace.length}/${overflow} to swap` : ""}.
        </span>
        {replace.length > 0 && (
          <button className="danger" onClick={() => run({ type: "discard", uids: replace }, "Deleted from hand").then(() => setReplace([])).catch(() => {})}>
            Delete {replace.length} from hand
          </button>
        )}
        <button className="primary" disabled={!canSubmit}
                onClick={() => run({ type: "keep", draw: draw.id, uids: keep, replace }, keep.length ? undefined : "Skipped drawn cards").catch(() => {})}>
          {submitLabel}
        </button>
      </div>
    </Modal>
  );
}

const REVEAL_FLIP_MS = 420;
const rarityOf = (c: any) => c.type === "curse" ? "curse" : c.type === "powerup" ? "powerup" : c.minutes >= 10 ? "gold" : "bonus";
const rarityLabel = (c: any) => c.type === "curse" ? "Curse" : c.type === "powerup" ? "Powerup" : `+${c.minutes} min`;

// Face-down cards flip one after another; tapping anywhere flips the rest, a second tap closes.
export function DrawReveal({ title, cards, onDone }: { title: string; cards: any[]; onDone: () => void }) {
  const [shown, setShown] = useState(0);
  useEffect(() => {
    if (shown >= cards.length) return;
    const t = window.setTimeout(() => setShown(shown + 1), shown === 0 ? 350 : REVEAL_FLIP_MS);
    return () => clearTimeout(t);
  }, [shown, cards.length]);
  const done = shown >= cards.length;
  return (
    <div className="gacha" role="dialog" aria-label={title} onClick={() => (done ? onDone() : setShown(cards.length))}>
      <div className="gacha-rays" aria-hidden="true" />
      <span className="gacha-kicker">{title}</span>
      <h2 className="gacha-title">{cards.length === 1 ? "New card" : `${cards.length} new cards`}</h2>
      <div className="gacha-row">
        {cards.map((c, i) => (
          <div key={c.uid} className={`gacha-card r-${rarityOf(c)} ${i < shown ? "flipped" : ""}`}>
            <div className="gacha-inner">
              <div className="gacha-back"><DeckBack /></div>
              <div className="gacha-face"><GameCard card={c} /><i className="gacha-shine" aria-hidden="true" /></div>
            </div>
            <span className="gacha-tag">{rarityLabel(c)}</span>
          </div>
        ))}
      </div>
      <button className="primary gacha-go" onClick={(e) => { e.stopPropagation(); done ? onDone() : setShown(cards.length); }}>
        {done ? "Add to hand" : "Reveal all"}
      </button>
    </div>
  );
}

export function PlayDialog({ view, card, hand, run, onClose }: any) {
  const r = view.round;
  const h = r.hands[hand];
  const payWith = card.cost?.kind === "discard_type" ? card.cost.type : card.cost?.kind === "discard_bonus_minutes" ? "time_bonus" : null;
  const others = h.cards.filter((c: any) => c.uid !== card.uid && (!payWith || c.type === payWith));
  const asks = r.asks.filter((a: any) => a.status === "open" && a.hand_key === hand);
  const targets = h.teams.filter((t: string) => !r.clock[t]?.ended);
  const [sel, setSel] = useState<string[]>([]);
  const [ask, setAsk] = useState(asks[0]?.id || "");
  const [target, setTarget] = useState(targets[0] || "");
  const [confirmCost, setConfirmCost] = useState(false);
  const [note, setNote] = useState("");
  const [bans, setBans] = useState<string[]>(["", "", ""]);
  const need = card.type === "powerup" ? card.discard || (card.def === "duplicate" ? 1 : 0) : card.cost?.kind === "discard" ? card.cost.n : card.cost?.kind === "discard_type" ? 1 : card.cost?.kind === "discard_bonus_minutes" ? 99 : 0;
  const pick = (u: string) => setSel(sel.includes(u) ? sel.filter((x) => x !== u) : need === 99 ? [...sel, u] : sel.length < need ? [...sel, u] : [...sel.slice(1), u]);
  function submit() {
    const cmd: any = { type: "play", uid: card.uid };
    if (["veto", "randomize"].includes(card.def)) cmd.ask = ask;
    if (card.def === "duplicate") cmd.target = sel[0];
    if (card.def?.startsWith("discard")) cmd.uids = sel;
    if (card.type === "curse") { cmd.target = target; cmd.uids = sel; cmd.cost_confirmed = confirmCost; cmd.note = note; if (card.effect === "ban3") cmd.bans = bans; }
    run(cmd, card.type === "curse" ? "Curse cast" : "Played").then(onClose).catch(() => {});
  }
  return (
    <Modal onClose={onClose}>
      <span className="eyebrow">{card.type === "curse" ? "Send a telegram" : "Use a powerup"}</span>
      <div className="grid2"><div className="play-card"><GameCard card={card} /></div><div className="stack">
        {card.type !== "curse" && card.text && <div className="suggest">{card.text}</div>}
        {["veto", "randomize"].includes(card.def) && (
          <label className="field">Question<select value={ask} onChange={(e) => setAsk(e.target.value)}>
            {asks.length === 0 && <option value="">No open question</option>}
            {asks.map((a: any) => <option key={a.id} value={a.id}>{teamOf(view, a.team)?.letter}: {a.prompt}</option>)}</select></label>)}
        {card.type === "curse" && (
          <>
            <span className="eyebrow">Target team</span>
            <div className="btn-grid">{targets.map((t: string) => <button key={t} className={`chip ${target === t ? "on" : ""}`} onClick={() => setTarget(t)}>{teamOf(view, t)?.name}</button>)}</div>
            {["honor", "seekers_far", "seekers_near_water"].includes(card.cost.kind) && (
              <label className="row small"><input type="checkbox" style={{ width: "auto" }} checked={confirmCost} onChange={(e) => setConfirmCost(e.target.checked)} /> I've met the cost: {card.cost_label}</label>)}
            {card.cost.kind === "roll" && <div className="small">The app rolls the die when you cast.</div>}
            {card.cost.kind === "discard_hand" && <div className="audit">Casting discards your whole hand.</div>}
            {card.effect === "ban3" && [0, 1, 2].map((i) => (
              <label className="field" key={i}>Ban #{i + 1}<select value={bans[i]} onChange={(e) => setBans(bans.map((b, j) => (j === i ? e.target.value : b)))}>
                <option value="">Choose…</option>
                {view.catalog.map((q: any) => <option key={q.id} value={q.id}>{CATEGORY_LABEL[q.category]}: {q.label}</option>)}</select></label>))}
            <label className="field">Note to seekers<input value={note} onChange={(e) => setNote(e.target.value)} placeholder="e.g. link to your maze photo" /></label>
          </>
        )}
        {card.def === "move" && <div className="audit">Discards your hand{view.settings.deck_mode === "independent" ? "s" : ""}, freezes seekers, reveals your old station.</div>}
      </div></div>
      {need > 0 && (<>
        <div className="eyebrow">{card.def === "duplicate" ? "Card to copy" : need === 99 ? "Time bonuses to discard" : payWith ? `Discard a ${payWith.replace("_", " ")}` : `Discard ${need}`}{others.length === 0 && ": you have none to pay with"}</div>
        <div className="cards">{others.map((c: any) => <GameCard key={c.uid} card={c} selected={sel.includes(c.uid)} onClick={() => pick(c.uid)} />)}</div>
      </>)}
      <div className="row"><span className="grow" /><button className="ghost" onClick={onClose}>Cancel</button><button className="primary" onClick={submit}>{card.type === "curse" ? "Cast curse" : "Play"}</button></div>
    </Modal>
  );
}
