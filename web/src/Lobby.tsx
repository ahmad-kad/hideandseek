import { lazy, Suspense, useState } from "react";
import { LineBadge, useToast } from "./common";

const Timetables = lazy(() => import("./Timetables"));
const CardMaker = lazy(() => import("./CardMaker"));
import { HowToPlay } from "./HowToPlay";
import { Icon } from "./icons";
import { Tilt, sparkAt } from "./fx";
import { isHost as seatIsHost } from "./util";
import { nextStep } from "./invite";
import { Invite } from "./lobby/Invite";
import { DeckPage } from "./lobby/DeckPage";
import { MapPage } from "./lobby/MapPage";
import { Group, Seg } from "./lobby/ui";

const PRESETS: [string, string, string][] = [
  ["coalition", "Coalition", "One shared hunt. Closest to the show."],
  ["shared_pressure", "Shared pressure", "One hider hand vs rival hunts racing to the find."],
  ["three_hunts", "Three hunts", "A deck per seeker team; the teams race to the find."],
];
const PAGES: [string, string, JSX.Element][] = [["teams", "Teams", Icon.team], ["rules", "Rules", Icon.ask], ["map", "Map", Icon.layers]];
const MORE_PAGES: [string, string, JSX.Element][] = [["places", "Card maker", Icon.cards], ["times", "Timetables", Icon.log], ["deck", "Deck", Icon.cards], ["discord", "Discord", Icon.answer]];
const TRAVEL: [string, string, string][] = [
  ["transit", "Rail transit", "Zones centred on rail/light-rail stations. The show's rules."],
  ["transit_bus", "Rail + bus", "Bus stops count as stations too: many more possible zones."],
  ["car", "Car", "Zone centred anywhere you can drive to. Station questions are dropped."],
  ["foot", "On foot", "Zone centred anywhere you can walk to. Best on a small map."],
];
export default function Lobby({ game }: { game: any }) {
  const { view, send } = game;
  const toast = useToast();
  const [page, setPage] = useState("teams");
  const [more, setMore] = useState(false);
  const [help, setHelp] = useState(false);
  const me = view.me;
  const isHost = seatIsHost(view);
  const s = view.settings;
  const myTeam = view.teams.find((t: any) => t.id === me?.team);
  const ready = !!myTeam?.approved && myTeam.players.some((p: any) => p.id === me?.id && p.ready);
  const run = (cmd: any, okText?: string) => send(cmd).then(() => okText && toast.ok(okText)).catch(toast.error);
  const set = (patch: any) => run({ type: "update_settings", settings: patch });
  /** The hash makes the server refuse if the rules changed since this screen was drawn. */
  const setReady = async (on: boolean) => {
    try {
      if (on && !myTeam.approved) await send({ type: "approve", hash: view.settings_hash });
      await send({ type: "ready", value: on });
    } catch (e) { toast.error(e); }
  };
  const allGo = view.teams.every((t: any) => t.players.length > 0 && t.approved && t.players.every((p: any) => p.ready));

  return (
    <div className="lobby2">
      <aside className="lobby-nav">
        <div className="stack" style={{ gap: 2 }}>
          <span className="eyebrow">{view.sandbox ? "Practice game" : "Game"}</span>
          <h2>{view.name}</h2>
        </div>
        <Tilt className="codebox-tilt"><div className="codebox small-code" title="Game code">{view.code}</div></Tilt>
        <nav className="lobby-tabs">
          {[...PAGES, ...(more ? MORE_PAGES : [])].map(([k, label, icon]) => (
            <button key={k} className={`nav-btn ${page === k ? "on" : ""}`} onClick={() => setPage(k)}><span className="ri">{icon}</span>{label}</button>
          ))}
          {!more && <button className="nav-btn" onClick={() => setMore(true)}><span className="ri">{Icon.gear}</span>More</button>}
          <button className="nav-btn" onClick={() => setHelp(true)}><span className="ri">{Icon.ask}</span>How to play</button>
        </nav>
        <span className="grow" />
        <div className="stack lobby-actions" style={{ gap: 8 }}>
          <div className="next-step" role="status">{nextStep(view, isHost)}</div>
          {myTeam && <button className={ready ? "" : "primary"} title="Being ready also approves these rules and this map for your team"
                             onClick={(e) => { if (!ready) sparkAt(e.currentTarget, "#3f9a6a"); setReady(!ready); }}>{ready ? "Not ready" : "I'm ready"}</button>}
          {isHost && <button className={`primary depart ${allGo ? "fx-shimmer all-go" : ""}`} onClick={() => { if (view.sandbox || confirm("Start the game for everyone? You can't change the settings after that.")) run({ type: "start", force: view.sandbox }); }}>Start game →</button>}
          <button className="ghost" onClick={() => { location.hash = ""; }}>Leave</button>
        </div>
      </aside>

      <main className="lobby-page">
        {page === "teams" && (
          <div className="stack">
            <h1 className="page-title">Teams</h1>
            <div className="board">
              <div className="board-head"><span>Teams</span><span>{view.map.name}</span></div>
              {view.teams.map((t: any) => {
                const allReady = t.players.length > 0 && t.players.every((p: any) => p.ready);
                const st = !t.players.length ? ["off", "Empty"] : t.approved && allReady ? ["go", "Ready"] : t.approved ? ["wait", "Approved"] : ["wait", "Not ready"];
                return (
                  <div className={`board-row fx-flash ${me?.team === t.id ? "mine" : ""}`} style={{ ["--c" as any]: t.color }}
                       key={`${t.id}:${t.players.map((p: any) => p.id + (p.ready ? "r" : "")).join(",")}:${t.approved}`}>
                    <LineBadge team={t} />
                    <span className="line-name" style={{ color: "#d1dce8" }}>{t.name}</span>
                    <span className="who">{t.players.map((p: any) => `${p.name}${p.bot ? " (bot)" : ""}${p.ready ? " ✓" : ""}`).join(", ") || "—"}</span>
                    <span className="row"><span className={`flap fx-pop ${st[0]}`} key={st[1]}>{st[1]}</span>
                      {me?.team !== t.id && <button className="chip" onClick={(e) => { sparkAt(e.currentTarget, t.color); run({ type: "join_team", team: t.id }); }}>Join</button>}</span>
                  </div>
                );
              })}
              <div className="board-row"><span className="spec-eye">{Icon.eye}</span><span>Just watching</span><span className="who">{view.spectators.map((p: any) => p.name).join(", ") || "—"}</span>
                <span>{me?.team && <button className="chip" onClick={() => run({ type: "join_team", team: null })}>Just watch</button>}</span></div>
            </div>
            <div className="row">
              {myTeam && <>
                <LineBadge team={myTeam} />
                <input style={{ maxWidth: 240 }} defaultValue={myTeam.name} key={myTeam.id + myTeam.name} aria-label="Team name"
                       onBlur={(e) => e.target.value !== myTeam.name && run({ type: "rename_team", name: e.target.value })} />
              </>}
              {isHost && view.sandbox && <button onClick={() => run({ type: "add_bots", per_team: 1 }, "Empty teams filled with bots")}>Fill empty teams with bots</button>}
              {isHost && <div className="btn-grid">{[2, 3, 4].map((n) => <button key={n} className={`chip ${s.teams === n ? "on" : ""}`} onClick={() => set({ teams: n })}>{n} teams</button>)}</div>}
            </div>
            <Invite code={view.code} lobbyName={view.name} toast={toast} />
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
      {help && <HowToPlay onClose={() => setHelp(false)} />}
      {toast.node}
    </div>
  );
}
