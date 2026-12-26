import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import { Session, api } from "./api";
import { LineBadge, useToast } from "./common";
import MapView, { Basemap, loadBasemap, saveBasemap } from "./MapView";

const Timetables = lazy(() => import("./Timetables"));
const CardMaker = lazy(() => import("./CardMaker"));
import { Icon } from "./icons";
import { Tilt, sparkAt } from "./fx";
import { forTravelMode, mapQuery } from "./util";

const PRESETS: [string, string, string][] = [
  ["coalition", "Coalition", "One shared hunt. Closest to the show."],
  ["shared_pressure", "Shared pressure", "One hider hand vs rival hunts racing to the find."],
  ["three_hunts", "Three hunts", "A deck per seeker team; the teams race to the find."],
];
const PROFILES: [string, string][] = [["budget", "Budget"], ["accessible", "Accessible"], ["no_tracking", "No tracking"], ["urban_core", "Urban core"], ["winter", "Winter"]];
const PAGES: [string, string, JSX.Element][] = [["teams", "Teams", Icon.team], ["rules", "Rules", Icon.ask], ["map", "Map", Icon.layers],
  ["places", "Card maker", Icon.cards], ["times", "Timetables", Icon.log], ["deck", "Deck", Icon.cards], ["discord", "Discord", Icon.answer]];
const TRAVEL: [string, string, string][] = [
  ["transit", "Rail transit", "Zones centred on rail/light-rail stations. The show's rules."],
  ["transit_bus", "Rail + bus", "Bus stops count as stations too: many more possible zones."],
  ["car", "Car", "Zone centred anywhere you can drive to. Station questions are dropped."],
  ["foot", "On foot", "Zone centred anywhere you can walk to. Best on a small map."],
];
export default function Lobby({ game, session }: { game: any; session: Session }) {
  const { view, send } = game;
  const toast = useToast();
  const [page, setPage] = useState("teams");
  const me = view.me;
  const isHost = me?.id === view.host;
  const s = view.settings;
  const myTeam = view.teams.find((t: any) => t.id === me?.team);
  const ready = view.teams.some((t: any) => t.players.some((p: any) => p.id === me?.id && p.ready));
  const run = (cmd: any, okText?: string) => send(cmd).then(() => okText && toast.ok(okText)).catch(toast.error);
  const set = (patch: any) => run({ type: "update_settings", settings: patch });
  const approvals = view.teams.filter((t: any) => t.approved).length;
  const allGo = view.teams.every((t: any) => t.players.length > 0 && t.approved && t.players.every((p: any) => p.ready));

  return (
    <div className="lobby2">
      <aside className="lobby-nav">
        <div className="stack" style={{ gap: 2 }}>
          <span className="eyebrow">{view.sandbox ? "Sandbox lobby" : "Lobby"}</span>
          <h2>{view.name}</h2>
        </div>
        <Tilt className="codebox-tilt"><div className="codebox small-code" title="Boarding code">{view.code}</div></Tilt>
        <nav className="lobby-tabs">
          {PAGES.map(([k, label, icon]) => (
            <button key={k} className={`nav-btn ${page === k ? "on" : ""}`} onClick={() => setPage(k)}><span className="ri">{icon}</span>{label}</button>
          ))}
        </nav>
        <span className="grow" />
        <div className="stack lobby-actions" style={{ gap: 8 }}>
          <div className="small">{approvals}/{view.teams.length} teams approved</div>
          {myTeam && <button onClick={(e) => { sparkAt(e.currentTarget, "#4a9cc4"); run({ type: "approve", hash: view.settings_hash }, "Approved"); }} disabled={myTeam.approved}>{myTeam.approved ? "Approved ✓" : "Approve setup"}</button>}
          {myTeam && <button className={ready ? "" : "primary"} onClick={(e) => { if (!ready) sparkAt(e.currentTarget, "#3f9a6a"); run({ type: "ready", value: !ready }); }}>{ready ? "Not ready" : "I'm ready"}</button>}
          {isHost && <button className={`primary depart ${allGo ? "fx-shimmer all-go" : ""}`} onClick={() => { if (view.sandbox || confirm("Start the game for everyone? Settings lock once you depart.")) run({ type: "start", force: view.sandbox }); }}>Depart →</button>}
          <button className="ghost" onClick={() => { location.hash = ""; }}>Leave lobby</button>
        </div>
      </aside>

      <main className="lobby-page">
        {page === "teams" && (
          <div className="stack">
            <h1 className="page-title">Teams</h1>
            <div className="board">
              <div className="board-head"><span>Lines in service</span><span>{view.map.name}</span></div>
              {view.teams.map((t: any) => {
                const allReady = t.players.length > 0 && t.players.every((p: any) => p.ready);
                const st = !t.players.length ? ["off", "Empty"] : t.approved && allReady ? ["go", "Ready"] : t.approved ? ["wait", "Approved"] : ["wait", "Boarding"];
                return (
                  <div className={`board-row fx-flash ${me?.team === t.id ? "mine" : ""}`} style={{ ["--c" as any]: t.color }}
                       key={`${t.id}:${t.players.map((p: any) => p.id + (p.ready ? "r" : "")).join(",")}:${t.approved}`}>
                    <LineBadge team={t} />
                    <span className="line-name" style={{ color: "#d1dce8" }}>{t.name}</span>
                    <span className="who">{t.players.map((p: any) => `${p.name}${p.bot ? " (bot)" : ""}${p.ready ? " ✓" : ""}`).join(", ") || "—"}</span>
                    <span className="row"><span className={`flap fx-pop ${st[0]}`} key={st[1]}>{st[1]}</span>
                      {me?.team !== t.id && <button className="chip" onClick={(e) => { sparkAt(e.currentTarget, t.color); run({ type: "join_team", team: t.id }); }}>Board</button>}</span>
                  </div>
                );
              })}
              <div className="board-row"><span className="spec-eye">{Icon.eye}</span><span>Spectators</span><span className="who">{view.spectators.map((p: any) => p.name).join(", ") || "—"}</span>
                <span>{me?.team && <button className="chip" onClick={() => run({ type: "join_team", team: null })}>Spectate</button>}</span></div>
            </div>
            <div className="row">
              {myTeam && <>
                <LineBadge team={myTeam} />
                <input style={{ maxWidth: 240 }} defaultValue={myTeam.name} key={myTeam.id + myTeam.name} aria-label="Team name"
                       onBlur={(e) => e.target.value !== myTeam.name && run({ type: "rename_team", name: e.target.value })} />
              </>}
              {isHost && view.sandbox && <button onClick={() => run({ type: "add_bots", per_team: 1 }, "Empty lines filled with bots")}>Fill empty lines with bots</button>}
              {isHost && <div className="btn-grid">{[2, 3, 4].map((n) => <button key={n} className={`chip ${s.teams === n ? "on" : ""}`} onClick={() => set({ teams: n })}>{n} teams</button>)}</div>}
            </div>
          </div>
        )}

        {page === "rules" && (
          <fieldset disabled={!isHost} className="stack plain-fieldset">
            <h1 className="page-title">Rules {isHost ? "" : <span className="small muted">(host edits)</span>}</h1>
            <Group title="Preset">
              <div className="cat-grid three">{PRESETS.map(([k, name, desc]) => (
                <button key={k} className={`cat-tile tall ${s.preset === k ? "on" : ""}`} onClick={() => set({ preset: k })}><span className="cn">{name}</span><span className="small">{desc}</span></button>))}</div>
            </Group>
            <Group title="Game size"><Seg value={s.size} options={[["small", "Small"], ["medium", "Medium"], ["large", "Large"]]} onChange={(v) => set({ size: v })} />
              <span className="small muted">Map suggests {view.map.suggested_size}.</span></Group>
            <Group title="Units"><Seg value={s.units} options={[["us", "US · miles"], ["metric", "Metric · km"]]} onChange={(v) => set({ units: v })} /></Group>
            <Group title="Travel">
              <div className="cat-grid four">{TRAVEL.map(([k, name, desc]) => (
                <button key={k} className={`cat-tile tall ${(s.travel_mode || "car") === k ? "on" : ""}`} onClick={() => set({ travel_mode: k })}><span className="cn">{name}</span><span className="small">{desc}</span></button>))}</div>
            </Group>
            <Group title="Location"><Seg value={s.location_mode} options={[["honor", "Honor system (pins)"], ["live", "Live GPS sharing"]]} onChange={(v) => set({ location_mode: v })} /></Group>
            <Group title="Weather questions">
              <Seg value={s.weather_questions === false ? "off" : "on"} options={[["on", "On"], ["off", "Off"]]} onChange={(v) => set({ weather_questions: v === "on" })} />
              <span className="small muted">Measuring questions on live Open-Meteo readings (warmer, windier, UV, rain odds, pressure, air quality), frozen when the question is asked.</span>
            </Group>
            <Group title="Repeat limit (house rule)">
              <Seg value={String(s.repeat_limit ?? "off")} options={[["off", "Off"], ["1", "Once"], ["2", "Twice"], ["3", "3×"]]}
                   onChange={(v) => set({ repeat_limit: v === "off" ? null : Number(v) })} />
              <span className="small muted">How often the same question may be asked in a round. Vetoed asks count; a repeat pays the hider more each time.</span>
            </Group>
            <Group title="Question suggestions">
              <Seg value={s.advisor ? "on" : "off"} options={[["off", "Off"], ["on", "On"]]} onChange={(v) => set({ advisor: v === "on" })} />
              <span className="small muted">On ranks every question by how much of the map it would rule out, and scores thermometer headings. Off leaves the strategy to the seekers.</span>
            </Group>
            {s.deck_mode === "shared" && s.question_lock !== "global" && (
              <Group title="Shared hand income">
                <Seg value={s.shared_income || "full"} options={[["split", "Split"], ["sqrt", "Partial"], ["full", "Full"]]} onChange={(v) => set({ shared_income: v })} />
                <span className="small muted">Every hunt asks at once and feeds one hider hand. Split gives it one hunt's worth of draws, as a deck per seeker would.</span>
              </Group>
            )}
            <Group title="Finding the hider">
              <span className="small">The seeker teams race. The first team to find the hider ends every hunt; the rest head to the hider's spot, where the next round starts. The hider calls the end game and confirms the find.</span>
            </Group>
            <Group title="Timing">
              <div className="grid3">
                <label className="field">Hiding period (min)<input type="number" placeholder="by size" value={s.hiding_period_min ?? ""} onChange={(e) => set({ hiding_period_min: e.target.value ? Number(e.target.value) : null })} /></label>
                <label className="field">Hide cap (min)<input type="number" placeholder="by size" value={s.cap_minutes ?? ""} onChange={(e) => set({ cap_minutes: e.target.value ? Number(e.target.value) : null })} /></label>
                <label className="field">Zone radius<input placeholder={view.zone_radius_label} defaultValue={s.zone_radius ?? ""} onBlur={(e) => set({ zone_radius: e.target.value || null })} /></label>
              </div>
            </Group>
          </fieldset>
        )}

        {page === "map" && <MapPage view={view} isHost={isHost} set={set} toast={toast} />}
        <Suspense fallback={<p className="eyebrow">Loading…</p>}>
          {page === "places" && <CardMaker view={view} isHost={isHost} set={set} toast={toast} />}
          {page === "times" && <Timetables mapId={s.map_id} />}
        </Suspense>

        {page === "deck" && <DeckPage view={view} isHost={isHost} set={set} />}

        {page === "discord" && (
          <div className="stack">
            <h1 className="page-title">Discord</h1>
            <p className="muted">Paste a channel webhook (Channel settings → Integrations → Webhooks). Public events go to announcements; each team's private feed goes to its own channel.</p>
            {isHost ? ["announce", ...view.teams.map((t: any) => t.id)].map((k: string) => (
              <label className="field" key={k}>{k === "announce" ? "Announcements" : view.teams.find((t: any) => t.id === k)?.name}
                <input placeholder="https://discord.com/api/webhooks/…" defaultValue={s.webhooks?.[k] || ""}
                       onBlur={(e) => set({ webhooks: { ...(s.webhooks || {}), [k]: e.target.value.trim() || undefined } })} /></label>
            )) : <div className="muted">Only the host sets webhooks.</div>}
          </div>
        )}
        <div className="small mono muted" style={{ marginTop: 18 }}>settings {view.settings_hash} · map {view.map.hash}</div>
      </main>
      {toast.node}
    </div>
  );
}

function Group({ title, children }: any) {
  return <section className="sect"><span className="eyebrow">{title}</span>{children}</section>;
}
function Seg({ value, options, onChange }: { value: string; options: [string, string][]; onChange: (v: string) => void }) {
  return <div className="seg">{options.map(([k, label]) => <button key={k} className={value === k ? "on" : ""} onClick={() => onChange(k)}>{label}</button>)}</div>;
}

const BOUNDS_PRESET = { label: "San Jose to Palo Alto", south: 37.19, west: -122.21, north: 37.48, east: -121.72 };
const CALIFORNIA = { label: "California", south: 32.53, west: -124.48, north: 42.01, east: -114.13 };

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

function DeckPage({ view, isHost, set }: any) {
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
                        <label className="field">Blocks
                          <select value={draft.blocks || ""} onChange={(e) => setDraft({ ...draft, blocks: e.target.value })}>
                            <option value="">Nothing</option>
                            <option value="questions">Questions</option>
                            <option value="transit">Transit</option>
                            <option value="questions+transit">Questions and transit</option>
                          </select></label>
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
          <label className="field">Blocks
            <select value={blocks} onChange={(e) => setBlocks(e.target.value)}>
              <option value="">Nothing</option>
              <option value="questions">Questions</option>
              <option value="transit">Transit</option>
              <option value="questions+transit">Questions and transit</option>
            </select></label>
          <label className="field">Minutes (blank = until cleared)<input inputMode="numeric" value={duration} onChange={(e) => setDuration(e.target.value.replace(/[^0-9]/g, ""))} /></label>
        </div>)}
      <div><button type="button" className="primary" onClick={add}>Add to deck</button></div>
    </Group>
  );
}

function MapPage({ view, isHost, set, toast }: any) {
  const [maps, setMaps] = useState<any[]>([]);
  const [data, setData] = useState<any>(null);
  const [basemap, setBasemap] = useState<Basemap>(loadBasemap());
  const [peek, setPeek] = useState<string[]>([]);
  const s = view.settings;
  const [status, setStatus] = useState<Record<string, any>>({});
  const [mode, setMode] = useState<null | "draw" | "box" | "pick">(null);
  const [box, setBox] = useState({ south: "32.53", west: "-124.48", north: "42.01", east: "-114.13" });
  const area = view.play_area;
  const bounds = s.play_bounds;
  const [pickSet, setPickSet] = useState<string>(bounds?.regions?.set || "");
  const [picks, setPicks] = useState<string[]>(bounds?.regions?.ids || []);
  const toggleMode = (m: "draw" | "box" | "pick") => setMode((cur) => (cur === m ? null : m));
  const applyPreset = (b: any) => { setMode(null); set({ play_bounds: b }); };
  const applyBox = (b: { south: number; west: number; north: number; east: number }, label: string) => {
    setBox({ south: b.south.toFixed(4), west: b.west.toFixed(4), north: b.north.toFixed(4), east: b.east.toFixed(4) });
    set({ play_bounds: { label, ...b } });
  };
  const load = () => api("/api/maps").then(setMaps).catch(() => {});
  useEffect(() => { load(); }, []);
  const [rev, setRev] = useState(0);
  useEffect(() => { api(`/api/maps/${view.settings.map_id}${mapQuery(s.travel_mode)}`).then((d) => { setData(d); setPeek(Object.keys(d.admin_meta || {}).slice(0, 1)); }).catch(() => setData(null)); }, [view.settings.map_id, maps.length, rev, s.travel_mode]);
  const meta = data?.admin_meta || {};
  const allSets = Object.keys(meta);
  const activePick = pickSet || allSets.find((k) => k === "city") || allSets[0] || "";
  const shownSets = [...new Set([...peek, ...(mode === "pick" && activePick ? [activePick] : [])])];
  const inPlay: string[] = s.admin_layers ?? allSets;
  const toggleInPlay = (k: string) => set({ admin_layers: inPlay.includes(k) ? inPlay.filter((x) => x !== k) : [...inPlay, k] });
  async function upload(file: File) {
    try {
      const gj = JSON.parse(await file.text());
      const label = prompt("Name for this boundary set (e.g. City council district)", file.name.replace(/\.(geo)?json$/i, "")) || "Custom";
      const res = await api(`/api/maps/${view.settings.map_id}/boundaries`, { key: label, label, geojson: gj });
      toast.ok(`Added ${res.regions} areas`);
      setRev(rev + 1);
    } catch (e) { toast.error(e); }
  }
  async function build(id: string) {
    try {
      await api(`/api/maps/build/${id}`, {});
      const poll = setInterval(async () => {
        const st = await api(`/api/maps/build/${id}`);
        setStatus((x) => ({ ...x, [id]: st }));
        if (st.state !== "running") { clearInterval(poll); load(); if (st.state === "done") { toast.ok("Map built"); set({ map_id: id }); } else toast.error(st.error || "Build failed"); }
      }, 1500);
    } catch (e) { toast.error(e); }
  }
  const shownMap = useMemo(() => forTravelMode(data, s.travel_mode), [data, s.travel_mode]);
  return (
    <div className="map-page">
      <div className="stack">
        <h1 className="page-title">Map</h1>
        {maps.map((m) => {
          const st = status[m.id] || m.status;
          return (
            <div key={m.id} className={`map-card ${view.settings.map_id === m.id ? "on" : ""}`}>
              <div className="grow"><b>{m.name}</b><div className="small muted">{m.description}</div>
                {m.built ? <div className="small">{m.stations} stations · frozen snapshot</div> : <div className="small">Not built yet. Building pulls stations, lines and places from OpenStreetMap (needs internet, ~1–3 min).</div>}
                {st?.state === "running" && <div className="small mono">{st.log?.slice(-1)[0] || "Starting…"}</div>}
                {st?.state === "error" && <div className="audit small">{st.error}</div>}
              </div>
              {isHost && (m.built
                ? <button className={view.settings.map_id === m.id ? "primary" : ""} onClick={() => set({ map_id: m.id })}>{view.settings.map_id === m.id ? "Selected" : "Use"}</button>
                : <button className="primary" disabled={st?.state === "running"} onClick={() => build(m.id)}>{st?.state === "running" ? "Building…" : "Build map"}</button>)}
            </div>
          );
        })}
        {data && <div className="small">{data.summary.stations} stations · {data.lines.length} lines · {data.summary.area_km2} km² · {Object.values(data.pois).reduce((a: number, b: any) => a + b.length, 0)} places · suggested size {view.map.suggested_size}</div>}
        {data?.meta?.source && <div className="small muted">Data: {data.meta.source}, frozen {data.meta.frozen_at}</div>}

        <section className="sect">
          <span className="eyebrow">Play bounds</span>
          <span className="small muted">The hider has to stay inside this, clipped to the frozen map. California is the default and covers this whole snapshot. San Jose to Palo Alto is the smaller peninsula, without Morgan Hill.</span>
          <div className="row">
            <button type="button" className={`chip ${bounds?.label === "California" ? "on" : ""}`} disabled={!isHost} onClick={() => applyPreset(CALIFORNIA)}>California</button>
            <button type="button" className={`chip ${!bounds ? "on" : ""}`} disabled={!isHost} onClick={() => applyPreset(null)}>Whole map</button>
            <button type="button" className={`chip ${bounds?.label === "San Jose to Palo Alto" ? "on" : ""}`} disabled={!isHost} onClick={() => applyPreset(BOUNDS_PRESET)}>San Jose to Palo Alto</button>
          </div>
          <span className="eyebrow">Build your own</span>
          <div className="row">
            <button type="button" className={`chip ${mode === "pick" ? "on" : ""}`} disabled={!isHost || !allSets.length} onClick={() => toggleMode("pick")}>Pick areas</button>
            <button type="button" className={`chip ${mode === "box" ? "on" : ""}`} disabled={!isHost} onClick={() => toggleMode("box")}>Drag a box</button>
            <button type="button" className={`chip ${mode === "draw" ? "on" : ""}`} disabled={!isHost} onClick={() => toggleMode("draw")}>Draw outline</button>
          </div>
          {mode === "draw" && <span className="small">Click corners on the map. Double-click, or press Finish, to close the area.</span>}
          {mode === "box" && <span className="small">Press and drag across the map. Let go to use that box.</span>}
          {mode === "pick" && (
            <div className="stack builder-pick">
              <span className="small">Tap areas on the map to add or remove them. The bounds become exactly those areas.</span>
              <div className="btn-grid">{allSets.map((k) => (
                <button key={k} type="button" className={`chip ${activePick === k ? "on" : ""}`}
                        onClick={() => { setPickSet(k); setPicks(bounds?.regions?.set === k ? bounds.regions.ids : []); }}>{meta[k]?.label || k}</button>))}</div>
              <div className="row">
                <span className="small grow">{meta[activePick]?.label || "Areas"}: {picks.length} picked</span>
                <button type="button" className="chip ghost" disabled={!picks.length} onClick={() => setPicks([])}>Clear</button>
                <button type="button" className="chip primary" disabled={!picks.length}
                        onClick={() => set({ play_bounds: { label: `${meta[activePick]?.label || "Areas"} × ${picks.length}`, regions: { set: activePick, ids: picks } } })}>
                  Use these areas</button>
              </div>
            </div>
          )}
          <div className="grid2">
            {([["south", "South"], ["west", "West"], ["north", "North"], ["east", "East"]] as const).map(([k, label]) => (
              <label key={k} className="field">{label}<input value={box[k]} onChange={(e) => setBox({ ...box, [k]: e.target.value })} /></label>))}
          </div>
          <div><button type="button" disabled={!isHost} onClick={() => set({ play_bounds: { label: "Custom box", south: Number(box.south), west: Number(box.west), north: Number(box.north), east: Number(box.east) } })}>Use this box</button></div>
          {area && (
            <div className="inplay">
              <b>{area.custom ? (area.label || "Custom bounds") : "Whole map"}</b>
              <span><b>{area.km2}</b> km² to hide in</span>
              {area.stations != null && <span><b>{area.stations}</b> station zones</span>}
              {area.lines != null && <span><b>{area.lines}</b> lines</span>}
              <span><b>{inPlay.length}</b> boundary sets in play</span>
            </div>
          )}
        </section>

        <section className="sect">
          <span className="eyebrow">Base map</span>
          <div className="cat-grid three">{([["atlas", "Atlas streets", "Recoloured street map"], ["osm", "OpenStreetMap", "Standard OSM tiles"], ["paper", "Plain paper", "Frozen layers only"]] as const).map(([k, name, d]) => (
            <button key={k} className={`cat-tile tall ${basemap === k ? "on" : ""}`} onClick={() => { setBasemap(k); saveBasemap(k); }}><span className="cn">{name}</span><span className="small">{d}</span></button>))}</div>
          <span className="small muted">Your own choice; each player can pick theirs. The demo city has no street tiles.</span>
        </section>

        <section className="sect">
          <span className="eyebrow">Boundary sets</span>
          <span className="small muted">The eye button previews a set on the map. "In play" sets become matching ("same county as me?") and border-measuring questions.</span>
          {allSets.map((k) => (
            <div key={k} className="row bset">
              <button className={`icon-btn ${peek.includes(k) ? "on" : ""}`} onClick={() => setPeek(peek.includes(k) ? peek.filter((x) => x !== k) : [...peek, k])} aria-label={`Preview ${k}`}>{Icon.eye}</button>
              <span className="swatch tiny" style={{ background: meta[k]?.color }} />
              <span className="grow"><b>{meta[k]?.label || k}</b> <span className="small muted">· {meta[k]?.count ?? "?"} areas · {meta[k]?.source}</span></span>
              <label className="row small"><input type="checkbox" style={{ width: "auto" }} disabled={!isHost} checked={inPlay.includes(k)} onChange={() => toggleInPlay(k)} /> In play</label>
            </div>
          ))}
          {!allSets.length && <span className="small muted">This map has no boundary sets.</span>}
          {isHost && <label className="small">Add a set from GeoJSON (e.g. city council districts): <input type="file" accept=".json,.geojson" onChange={(e) => e.target.files?.[0] && upload(e.target.files[0])} /></label>}
          <label className="row small"><input type="checkbox" style={{ width: "auto" }} disabled={!isHost} checked={!!s.extra_questions} onChange={(e) => set({ extra_questions: e.target.checked })} /> House-rule questions: landmarks, stadiums, universities, places of worship, closer to a district border</label>
          <label className="row small"><input type="checkbox" style={{ width: "auto" }} disabled={!isHost} checked={!!s.infra_questions} onChange={(e) => set({ infra_questions: e.target.checked })} /> Infrastructure questions: fire and police stations, post offices, power plants, substations, water treatment, dams, landfills, closer to a freeway or power line</label>
        </section>
      </div>
      <div className="map-preview">
        {data && <MapView mapData={shownMap} region={area?.custom ? area.outline : null} alive={null} zone={null} commitStation={null} markers={[]} thermoStart={null}
                          tool={mode === "draw" ? "area" : mode === "box" ? "box" : mode === "pick" ? "pick-region" : null} drawColor="#b02e4a" notes={[]} preview={null}
                          regionPick={mode === "pick" ? { set: activePick, picked: picks } : null}
                          onRegionPick={(k, id) => { if (k === activePick) setPicks((ps) => (ps.includes(id) ? ps.filter((x) => x !== id) : [...ps, id])); }}
                          layers={{ places: false, districts: true, labels: true, hatch: !!area?.custom }} units={view.settings.units}
                          regionRev={area?.custom ? `${area.label}:${area.km2}` : ""}
                          basemap={basemap} boundaries={shownSets.map((k) => ({ key: k, color: meta[k]?.color || "#555", label: meta[k]?.label || k }))}
                          onPick={() => {}} onStation={() => {}} onErase={() => {}}
                          onDraw={(f) => {
                            setMode(null);
                            if (f.properties?.kind !== "box") { set({ play_bounds: { label: "Drawn outline", polygon: f.geometry } }); return; }
                            const ring = f.geometry.coordinates[0];
                            const xs = ring.map((c: number[]) => c[0]), ys = ring.map((c: number[]) => c[1]);
                            applyBox({ south: Math.min(...ys), west: Math.min(...xs), north: Math.max(...ys), east: Math.max(...xs) }, "Dragged box");
                          }} />}
      </div>
    </div>
  );
}
