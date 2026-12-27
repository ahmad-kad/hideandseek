import { useState } from "react";
import { Group } from "./ui";

const PROFILES: [string, string][] = [["budget", "Budget"], ["accessible", "Accessible"], ["no_tracking", "No tracking"], ["urban_core", "Urban core"], ["winter", "Winter"]];

const BLOCKS: [string, string][] = [["", "Nothing"], ["questions", "Questions"], ["transit", "Transit"], ["questions+transit", "Questions and transit"]];

function BlocksField({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  return (
    <label className="field">Blocks
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        {BLOCKS.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
      </select>
    </label>
  );
}

function comb(n: number, k: number) {
  if (k < 0 || k > n) return 0;
  k = Math.min(k, n - k);
  let r = 1;
  for (let i = 1; i <= k; i++) r = (r * (n - k + i)) / i;
  return r;
}
function hyper(N: number, K: number, n: number, k: number) {
  const draw = Math.min(Math.max(n, 0), N);
  if (draw <= 0 || N < 1) return 0;
  const ways = comb(N, draw);
  return ways ? (comb(K, k) * comb(N - K, draw - k)) / ways : 0;
}
function atLeastOne(N: number, K: number, n: number) {
  if (K <= 0 || n <= 0 || N <= 0) return 0;
  const draw = Math.min(n, N);
  if (draw > N - K) return 1;
  let none = 1;
  for (let i = 0; i < draw; i++) none *= (N - K - i) / (N - i);
  return 1 - none;
}
function Balance({ cards, size }: { cards: any[]; size: number }) {
  const [hand, setHand] = useState(6);
  const [cardId, setCardId] = useState("");
  const n = Math.max(0, Math.min(size || 0, Number(hand) || 0));
  const card = cards.find((c) => c.id === cardId);
  const pct = (p: number) => `${Math.round(p * 1000) / 10}%`;
  const kinds: [string, string][] = [["time_bonus", "time bonus"], ["powerup", "powerup"], ["curse", "curse"]];
  return (
    <div className="stack">
      <span className="eyebrow">Balance</span>
      <span className="small muted">Hypergeometric odds for a hand drawn from this {size}-card deck.</span>
      <label className="field">Hand size<input type="number" min={1} max={Math.max(1, size)} value={hand} onChange={(e) => setHand(Number(e.target.value) || 0)} /></label>
      {kinds.map(([k, label]) => {
        const K = cards.filter((c) => c.type === k).reduce((a, c) => a + (c.count || 0), 0);
        return <div key={k} className="deck-row"><span className="grow">At least one {label}</span><b>{pct(atLeastOne(size, K, n))}</b><span className="small muted">{K} in the deck</span></div>;
      })}
      <label className="field">One card
        <select value={cardId} onChange={(e) => setCardId(e.target.value)}>
          <option value="">Pick a card</option>
          {cards.filter((c) => c.count > 0).map((c) => <option key={c.id} value={c.id}>{c.name} ({c.count})</option>)}
        </select>
      </label>
      {card && card.count > 0 && (
        <div className="small">
          {Array.from({ length: Math.min(card.count, n) + 1 }, (_, k) => (
            <div key={k}>{k === 1 ? "1 copy" : `${k} copies`}: {pct(hyper(size, card.count, n, k))}</div>
          ))}
        </div>
      )}
    </div>
  );
}

export function DeckPage({ view, isHost, set }: any) {
  const s = view.settings;
  const cards = view.deck_cards || [];
  const [filter, setFilter] = useState("all");
  const [edit, setEdit] = useState<string | null>(null);
  const [draft, setDraft] = useState<any>(null);
  const shown = cards.filter((c: any) => filter === "all" || c.type === filter);
  const report = view.deck_report;

  function setCount(card: any, n: number) {
    const next = { ...(s.deck_counts || {}) };
    if (n === card.base_count) delete next[card.id];
    else next[card.id] = n;
    set({ deck_counts: Object.keys(next).length ? next : null });
  }
  function saveEdit(card: any) {
    if (!draft) return;
    if (card.custom) {
      const next = (s.custom_cards || []).map((c: any) => c.id !== card.id ? c : {
        ...c, name: draft.name, text: draft.text,
        ...(card.type === "time_bonus" ? { minutes: draft.minutes } : {}),
        ...(card.type === "curse" ? { cost: draft.cost, blocks: draft.blocks || null, duration_min: draft.duration_min === "" || draft.duration_min == null ? null : Number(draft.duration_min) } : {}),
      });
      set({ custom_cards: next });
    } else {
      const patch: any = { name: draft.name, text: draft.text };
      if (card.type === "time_bonus") patch.minutes = draft.minutes;
      set({ card_edits: { ...(s.card_edits || {}), [card.id]: { ...(s.card_edits?.[card.id] || {}), ...patch } } });
    }
    setEdit(null);
  }
  function addCard(c: any) {
    const id = `c_${Math.random().toString(36).slice(2, 10)}`;
    set({ custom_cards: [...(s.custom_cards || []), { ...c, id }] });
  }
  function removeCustom(id: string) {
    const counts = { ...(s.deck_counts || {}) };
    delete counts[id];
    set({ custom_cards: (s.custom_cards || []).filter((c: any) => c.id !== id), deck_counts: Object.keys(counts).length ? counts : null });
  }

  return (
    <fieldset disabled={!isHost} className="stack plain-fieldset">
      <h1 className="page-title">Deck</h1>
      <Group title="Constraints">
        <div className="btn-grid">{PROFILES.map(([k, v]) => (
          <button key={k} type="button" className={`chip ${s.profiles.includes(k) ? "on" : ""}`}
                  onClick={() => set({ profiles: s.profiles.includes(k) ? s.profiles.filter((x: string) => x !== k) : [...s.profiles, k] })}>{v}</button>))}</div>
        <span className="small muted">Budget drops curses that make seekers buy things; Accessible drops physical ones; No tracking drops curses whose cost needs seeker positions. A count below overrides that.</span>
      </Group>
      <Group title="Packs">
        <label className="row small"><input type="checkbox" style={{ width: "auto" }} checked={s.packs.includes("expansion_1")} onChange={(e) => set({ packs: e.target.checked ? ["expansion_1"] : [] })} /> Home Game Expansion 1 (partial)</label>
      </Group>
      {report && (
        <Group title="In the deck">
          <div className="cat-grid three">
            {[["time_bonus", "Time bonuses"], ["powerup", "Powerups"], ["curse", "Curses"]].map(([k, label]) => (
              <div key={k} className="cat-tile static"><span className="big-num">{report.composition[k]}</span><span className="cn">{label}</span></div>))}
          </div>
          <Balance cards={cards} size={report.size} />
          {report.removed.length > 0 && <div className="small muted">Removed by a profile: {report.removed.join(", ")}</div>}
          {report.warnings.map((w: string) => <div key={w} className="audit">{w}</div>)}
          <div className="seg">{([["all", "All"], ["time_bonus", "Time"], ["powerup", "Powerups"], ["curse", "Curses"]] as const).map(([k, label]) => (
            <button key={k} type="button" className={filter === k ? "on" : ""} onClick={() => setFilter(k)}>{label}</button>))}</div>
          <div className="deck-list">
            {shown.map((c: any) => (
              <div key={c.id} className="deck-row">
                <span><b>{c.name}</b>{c.custom ? " · custom" : ""}{c.count === 0 ? " · out" : ""}
                  <span className="small muted"> {c.type === "time_bonus" && c.minutes ? `${c.minutes.small}/${c.minutes.medium}/${c.minutes.large} min` : c.text}</span></span>
                <label className="field inline">Copies<input type="number" min={0} max={40} value={c.count} onChange={(e) => setCount(c, Math.max(0, Math.min(40, Number(e.target.value) || 0)))} /></label>
                <span className="row">
                  <button type="button" className="chip" onClick={() => { setEdit(edit === c.id ? null : c.id); setDraft({ name: c.name, text: c.text || "", minutes: c.minutes || { small: 5, medium: 5, large: 5 }, cost: c.cost || { kind: "honor", text: "" }, blocks: c.blocks || "", duration_min: c.duration_min || "" }); }}>Edit</button>
                  {c.custom && <button type="button" className="chip danger" onClick={() => { if (confirm(`Remove "${c.name}" from the deck?`)) removeCustom(c.id); }}>Remove</button>}
                </span>
                {edit === c.id && draft && (
                  <div className="stack deck-edit">
                    <label className="field">Name<input value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} /></label>
                    {c.type !== "time_bonus" && <label className="field">Rules<textarea value={draft.text} onChange={(e) => setDraft({ ...draft, text: e.target.value })} rows={3} /></label>}
                    {c.type === "time_bonus" && (
                      <div className="grid3">
                        {(["small", "medium", "large"] as const).map((sz) => (
                          <label key={sz} className="field">{sz}<input type="number" min={1} max={180} value={draft.minutes[sz]} onChange={(e) => setDraft({ ...draft, minutes: { ...draft.minutes, [sz]: Number(e.target.value) } })} /></label>))}
                      </div>)}
                    {c.custom && c.type === "curse" && (
                      <>
                        <label className="field">Cost
                          <select value={draft.cost?.kind || "honor"} onChange={(e) => setDraft({ ...draft, cost: e.target.value === "discard" ? { kind: "discard", n: 1 } : e.target.value === "none" ? { kind: "none" } : { kind: "honor", text: draft.cost?.text || "" } })}>
                            <option value="honor">Honor system</option>
                            <option value="discard">Discard cards</option>
                            <option value="none">No extra cost</option>
                          </select></label>
                        {draft.cost?.kind === "honor" && <label className="field">What they confirm<input value={draft.cost.text || ""} onChange={(e) => setDraft({ ...draft, cost: { kind: "honor", text: e.target.value } })} /></label>}
                        {draft.cost?.kind === "discard" && <label className="field">Cards to discard<input type="number" min={1} max={6} value={draft.cost.n || 1} onChange={(e) => setDraft({ ...draft, cost: { kind: "discard", n: Number(e.target.value) } })} /></label>}
                        <BlocksField value={draft.blocks || ""} onChange={(blocks) => setDraft({ ...draft, blocks })} />
                        <label className="field">Minutes (blank = until cleared)<input value={draft.duration_min} onChange={(e) => setDraft({ ...draft, duration_min: e.target.value })} /></label>
                      </>)}
                    <div className="row"><button type="button" className="primary" onClick={() => saveEdit(c)}>Save card</button></div>
                  </div>)}
              </div>))}
          </div>
        </Group>)}
      {isHost && <NewCard onAdd={addCard} />}
    </fieldset>
  );
}

function NewCard({ onAdd }: { onAdd: (c: any) => void }) {
  const [type, setType] = useState("curse");
  const [name, setName] = useState("");
  const [text, setText] = useState("");
  const [minutes, setMinutes] = useState(5);
  const [cost, setCost] = useState("honor");
  const [blocks, setBlocks] = useState("");
  const [duration, setDuration] = useState("");
  function add() {
    if (!name.trim()) return;
    if (type !== "time_bonus" && !text.trim()) return;
    const card: any = { type, name: name.trim(), count: 1 };
    if (type === "time_bonus") card.minutes = minutes;
    else card.text = text.trim();
    if (type === "curse") {
      card.cost = cost === "discard" ? { kind: "discard", n: 1 } : cost === "none" ? { kind: "none" } : { kind: "honor", text: text.trim() || "Do what the card says" };
      card.blocks = blocks || null;
      card.duration_min = duration.trim() === "" ? null : Number(duration);
    }
    onAdd(card);
    setName(""); setText(""); setBlocks(""); setDuration("");
  }
  return (
    <Group title="Add a card">
      <span className="small muted">House rules. A custom powerup is announced when the hider plays it. A custom curse is cast at a seeker team like the printed ones.</span>
      <div className="seg">{([["curse", "Curse"], ["powerup", "Powerup"], ["time_bonus", "Time bonus"]] as const).map(([k, label]) => (
        <button key={k} type="button" className={type === k ? "on" : ""} onClick={() => setType(k)}>{label}</button>))}</div>
      <label className="field">Name<input value={name} onChange={(e) => setName(e.target.value)} placeholder="Curse of the Patio Heater" maxLength={80} /></label>
      {type === "time_bonus"
        ? <label className="field">Minutes<input type="number" min={1} max={180} value={minutes} onChange={(e) => setMinutes(Number(e.target.value))} /></label>
        : <label className="field">Rules<textarea value={text} onChange={(e) => setText(e.target.value)} rows={3} placeholder="What the seekers have to do" /></label>}
      {type === "curse" && (
        <label className="field">Cost
          <select value={cost} onChange={(e) => setCost(e.target.value)}>
            <option value="honor">Honor system (the rules text)</option>
            <option value="discard">Discard 1 card</option>
            <option value="none">No extra cost</option>
          </select></label>)}
      {type === "curse" && (
        <div className="grid2">
          <BlocksField value={blocks} onChange={setBlocks} />
          <label className="field">Minutes (blank = until cleared)<input inputMode="numeric" value={duration} onChange={(e) => setDuration(e.target.value.replace(/[^0-9]/g, ""))} /></label>
        </div>)}
      <div><button type="button" className="primary" onClick={add}>Add to deck</button></div>
    </Group>
  );
}
