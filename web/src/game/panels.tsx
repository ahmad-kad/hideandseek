import { useEffect, useMemo, useState } from "react";
import { LineBadge } from "../common";
import { Tool } from "../MapView";
import { Icon } from "../icons";
import { CATEGORY_LABEL, clockTime, dur, fmtDist, haversine, teamOf } from "../util";
import { gpsLine } from "../gps";
import { DRAW_COLORS, KIND_LABEL } from "./shared";

export function TeamPanel({ view, now, role, run, myPos, gps, sharing, setSharing, tool, pickTool, mapData, regionKeys, carveKey, setCarveView, region }: any) {
  const r = view.round;
  const me = view.me;
  const myTeam = teamOf(view, me?.team);
  const nearest = useMemo(() => {
    if (!mapData || !r?.hider_pos) return [];
    return [...mapData.stations].sort((a: any, b: any) => haversine([a.lon, a.lat], r.hider_pos) - haversine([b.lon, b.lat], r.hider_pos)).slice(0, 6);
  }, [mapData, r?.hider_pos?.[0], r?.hider_pos?.[1]]);
  if (!r) return null;
  const committed = r.commit && mapData ? mapData.stations.find((s: any) => s.id === r.commit.station) : null;
  const distToZone = committed && r.hider_pos ? haversine([committed.lon, committed.lat], r.hider_pos) : null;
  return (
    <>
      <div className="row"><LineBadge team={myTeam} /><div><b>{me?.name}</b> · {role === "hider" ? "hiding" : role === "seeker" ? "seeking" : "spectating"}{myTeam ? ` · ${myTeam.name}` : ""}</div></div>
      <div className="clocks">
        {r.state === "hiding" && <span className="clock small-clock"><span className="lbl">Hiding ends</span>{dur(r.hide_end_t - now)}</span>}
        {Object.entries(r.clock).map(([t, c]: any) => (
          <span key={t} className="clock small-clock"><LineBadge team={teamOf(view, t)} size={14} /><span className="lbl">{c.found ? "Found" : c.capped ? "Cap" : c.paused || "Run"}</span>
            {dur(c.ended || c.paused || !r.seek_start_t ? c.elapsed_s : c.elapsed_s + (now - view.now))}</span>))}
      </div>
      <div className="small muted">Zone radius {view.zone_radius_label} · cap {dur(r.cap_s)}{r.commit_hash ? ` · commitment ${r.commit_hash}` : ""}</div>

      {role !== "spectator" && (
        <section className="sect">
          <span className="eyebrow">Location</span>
          <div className="btn-grid">
            <button className={tool === "position" ? "primary" : ""} onClick={() => pickTool("position")}>{Icon.pin} Tap map</button>
            {view.settings.location_mode === "live" && <button className={sharing ? "primary" : ""} onClick={() => setSharing(!sharing)}>{sharing ? "GPS on ●" : "Share GPS"}</button>}
          </div>
          {sharing && <div className="small">{gpsLine(gps)}</div>}
          <div className="small muted">{myPos ? `${myPos[1].toFixed(5)}, ${myPos[0].toFixed(5)}` : "No position yet."} · {view.settings.location_mode === "live" ? "live sharing" : "honor system"}</div>
        </section>
      )}

      {role === "hider" && r.state === "hiding" && view.free_anchor && (
        <section className="sect">
          <span className="eyebrow">Place your zone centre</span>
          <div className="small">{view.settings.travel_mode === "car" ? "Car" : "On-foot"} game: your {view.zone_radius_label} zone can be centred anywhere in the game area.</div>
          <button className={tool === "anchor" ? "primary" : ""} onClick={() => pickTool("anchor")}>Tap the map to commit</button>
          {myPos && <button onClick={() => run({ type: "commit_station", point: myPos }, "Zone centre committed").catch(() => {})}>Commit where I am</button>}
          {r.commit?.point && <div className="small">Committed ✓ {r.commit.point[1].toFixed(5)}, {r.commit.point[0].toFixed(5)}</div>}
        </section>
      )}
      {role === "hider" && r.state === "hiding" && !view.free_anchor && (
        <section className="sect">
          <span className="eyebrow">Choose your station</span>
          <button className={tool === "station" ? "primary" : ""} onClick={() => pickTool("station")}>Tap a station on the map</button>
          {nearest.map((s: any) => (
            <div className="row small" key={s.id}>
              <span className="grow">{s.name} <span className="muted">· {fmtDist(haversine([s.lon, s.lat], r.hider_pos), view.settings.units)}</span></span>
              <button className="chip" onClick={() => run({ type: "commit_station", station: s.id }, "Station committed").catch(() => {})}>{r.commit?.station === s.id ? "✓" : "Commit"}</button>
            </div>
          ))}
        </section>
      )}
      {role === "hider" && r.state === "seeking" && (
        <section className="sect">
          <span className="eyebrow">Your zone</span>
          <div>{committed ? <><b>{committed.name}</b> · {fmtDist(distToZone ?? 0, view.settings.units)} away</> : "No station."}</div>
          {distToZone !== null && distToZone > view.zone_radius && <div className="audit">Outside your zone.</div>}
          {r.endgame && <div className="audit">End game: you're frozen at your spot.</div>}
          <HiderCalls view={view} run={run} />
          {r.move_until && <div className="row small">Move: {dur(r.move_until - now)} left <button className="chip" onClick={() => pickTool(view.free_anchor ? "anchor" : "station")}>{view.free_anchor ? "Pick new zone centre" : "Pick new station"}</button></div>}
          <div className="btn-grid"><button onClick={() => run({ type: "photo_pause" }).catch(() => {})}>{r.paused === "photo" ? "End photo pause" : "Photo pause"}</button></div>
          {regionKeys.length > 1 && <>
            <span className="eyebrow">Whose map to show</span>
            <div className="btn-grid">{regionKeys.map((k: string) => <button key={k} className={`chip ${k === carveKey ? "on" : ""}`} onClick={() => setCarveView(k)}>{k === "shared" ? "Shared" : teamOf(view, k)?.name}</button>)}</div>
          </>}
        </section>
      )}
      {role === "seeker" && r.state === "seeking" && !r.clock[me.team]?.ended && (
        <section className="sect">
          <span className="eyebrow">Closing in</span>
          <div className="small">{r.endgame ? "End game: the hider is frozen. " : ""}It's a race: the first team to reach the hider ends every hunt. The hider calls the end game and confirms who found them.</div>
          {region && <div className="small muted">{region.stations.length} station zones still possible.</div>}
        </section>
      )}
    </>
  );
}

/** The hider's side of the race: who reached the zone (the end game) and who found them. */
export function HiderCalls({ view, run, compact = false, onDone }: any) {
  const r = view.round;
  const hunting = Object.entries(r?.clock || {}).filter(([, c]: any) => !c.ended).map(([t]) => t);
  if (r?.state !== "seeking" || !hunting.length) return null;
  const name = (t: string) => teamOf(view, t)?.name || t;
  return (
    <div className="hider-calls">
      {!compact && <span className="eyebrow">Seekers closing in</span>}
      {hunting.map((t) => (
        <div key={t} className="hider-call-row">
          <LineBadge team={teamOf(view, t)} size={22} />
          <b className="grow">{name(t)}</b>
          {!r.endgame && (
            <button className="danger outline" aria-label={`${name(t)} reached my zone`} onClick={() => {
              if (confirm(`${name(t)} is inside your zone? The end game starts and you freeze at your spot.`))
                run({ type: "enter_zone", team: t }, "End game declared").then(onDone).catch(() => {});
            }}>In my zone</button>
          )}
          <button className="danger" aria-label={`Found by ${name(t)}`} onClick={() => {
            if (confirm(`${name(t)} found you? They win the race and every hunt ends.`))
              run({ type: "call", team: t }, `Found by ${name(t)}`).then(onDone).catch(() => {});
          }}>Found me</button>
        </div>
      ))}
    </div>
  );
}

export function DrawPanel({ view, role, tool, pickTool, color, setColor, label, setLabel, run, layers, setLayers, units, circleRange, setCircleRange }: any) {
  const notes = view.round?.notes || [];
  const tools: [Tool, string, JSX.Element][] = [["pin", "Pin", Icon.pin], ["line", "Route", Icon.line], ["area", "Area", Icon.area],
    ["circle", "Circle", Icon.circle], ["free", "Sketch", Icon.free], ["measure", "Measure", Icon.measure], ["erase", "Erase", Icon.erase]];
  const areas = notes.filter((n: any) => n.geometry.type === "Polygon");
  return (
    <>
      <div className="small muted">Drawings are shared with your team only. Use them to plan routes, mark guesses and preview questions.</div>
      <div className="cat-grid tools">
        {tools.map(([t, name, icon]) => (
          <button key={t} className={`cat-tile slim ${tool === t ? "on" : ""}`} onClick={() => pickTool(t)}><span className="ci">{icon}</span><span className="cn">{name}</span></button>
        ))}
      </div>
      <div className="row">
        {DRAW_COLORS.map((c) => <button key={c} className={`swatch ${color === c ? "on" : ""}`} style={{ background: c }} onClick={() => setColor(c)} aria-label={`Colour ${c}`} />)}
      </div>
      <label className="field">Pin label<input value={label} onChange={(e) => setLabel(e.target.value)} placeholder="e.g. Diridon? / meet here" maxLength={40} /></label>
      {tool === "circle" && (
        <label className="field">Circle range ({units === "us" ? "miles" : "km"})
          <input value={circleRange} onChange={(e) => setCircleRange(e.target.value)} placeholder={units === "us" ? "1.5" : "2"} inputMode="decimal" />
        </label>
      )}
      {tool === "circle" && <div className="small muted">{circleRange ? "Tap once. The circle is centred on the tap, at this range." : "Leave this blank to tap the centre, then the edge."}</div>}
      {role === "seeker" && areas.length > 0 && (
        <section className="sect">
          <span className="eyebrow">Rule out an area</span>
          <div className="small muted">Cross a drawn area or circle off your search map (e.g. after a photo answer).</div>
          {areas.slice(-5).map((n: any) => (
            <div key={n.properties.id} className="row small"><span className="swatch tiny" style={{ background: n.properties.color }} /> <span className="grow">{n.properties.kind}{n.properties.radius ? ` · r ${n.properties.radius} m` : ""} by {n.properties.by}</span>
              <button className="chip" onClick={() => run({ type: "manual_carve", polygon: n.geometry }, "Area ruled out").catch(() => {})}>Rule out</button></div>
          ))}
          <button className="chip ghost" onClick={() => run({ type: "undo_carve" }, "Last rule-out undone").catch(() => {})}>Undo last rule-out</button>
        </section>
      )}
      <div className="row"><span className="small muted grow">{notes.length} drawing{notes.length === 1 ? "" : "s"}</span>
        {notes.length > 0 && <button className="chip danger" onClick={() => { if (confirm(`Erase all ${notes.length} drawing${notes.length > 1 ? "s" : ""}? Your whole team loses them.`)) run({ type: "annotate", op: "clear" }).catch(() => {}); }}>Clear all</button>}</div>
      <label className="row small"><input type="checkbox" style={{ width: "auto" }} checked={layers.hatch} onChange={(e) => setLayers({ ...layers, hatch: e.target.checked })} /> Fade ruled-out area</label>
    </>
  );
}

export function CursesPanel({ view, now, role, run }: any) {
  const r = view.round;
  const [notes, setNotes] = useState<Record<string, string>>({});
  const list = (r?.curses || []).slice().reverse();
  if (!list.length) return <div className="muted small">No curses yet. {role === "hider" ? "Cast them from Cards." : "Lucky you."}</div>;
  return (
    <>
      {list.map((c: any) => (
        <div key={c.id} className="sect curse-row">
          <div className="eyebrow">{c.status} · on {teamOf(view, c.target)?.name}</div>
          <b>{c.name}</b>
          <div className="small">{c.text}</div>
          {c.note && <div className="small"><b>Hider:</b> {c.note}</div>}
          {c.expires_t && c.status !== "expired" && <div className="small muted">Expires in {dur(c.expires_t - now)}</div>}
          {c.category && <div className="small"><b>Off right now:</b> {CATEGORY_LABEL[c.category]} questions</div>}
          {c.bonus_won && <div className="small"><b>Hider earned +{c.bonus_min} min</b></div>}
          {c.proof && <div className="small"><b>Proof:</b> {c.proof}</div>}
          {role === "seeker" && c.status === "active" && c.blocks && (
            <div className="row" style={{ marginTop: 8 }}>
              <input className="grow" placeholder="Proof (link, description)" value={notes[c.id] || ""} onChange={(e) => setNotes({ ...notes, [c.id]: e.target.value })} />
              <button className="chip primary" onClick={() => run({ type: "curse_proof", curse: c.id, note: notes[c.id] || "done" }, "Proof sent").catch(() => {})}>Send proof</button>
            </div>)}
          {role === "hider" && c.status === "proof" && (
            <div className="row" style={{ marginTop: 8 }}>
              <button className="chip primary" onClick={() => run({ type: "curse_resolve", curse: c.id, accept: true }, "Curse cleared").catch(() => {})}>Accept</button>
              <button className="chip danger" onClick={() => run({ type: "curse_resolve", curse: c.id, accept: false }).catch(() => {})}>Reject</button>
            </div>)}
          {role === "hider" && r.state === "seeking" && c.bonus_min && !c.bonus_won && (
            <button className="chip" style={{ marginTop: 8 }} onClick={() => { if (confirm(`Did the seekers slip up on this curse? You get ${c.bonus_min} minutes, once.`)) run({ type: "curse_bonus", curse: c.id }, `+${c.bonus_min} min`).catch(() => {}); }}>Claim +{c.bonus_min} min</button>)}
        </div>
      ))}
    </>
  );
}

export function Journal({ view }: any) {
  const log: any[] = view.log || [];
  const kinds = Array.from(new Set(log.map((e) => e.kind || "info")));
  const [cat, setCat] = useState("all");
  const [cursor, setCursor] = useState<number | null>(null);
  const [playing, setPlaying] = useState(false);
  const shown = cat === "all" ? log : log.filter((e) => (e.kind || "info") === cat);
  useEffect(() => { setCursor(null); setPlaying(false); }, [cat, log.length]);
  useEffect(() => {
    if (!playing) return;
    const t = setInterval(() => {
      setCursor((n) => {
        const i = n == null ? 0 : n + 1;
        if (i >= shown.length - 1) setPlaying(false);
        return Math.min(i, Math.max(0, shown.length - 1));
      });
    }, 800);
    return () => clearInterval(t);
  }, [playing, shown.length]);
  const rows = cursor == null ? shown.slice().reverse() : shown.slice(0, cursor + 1);
  return (
    <div className="journal">
      <div className="row">
        <button type="button" className="chip" disabled={!shown.length} onClick={() => { setCursor(0); setPlaying(true); }}>{playing ? "Playing" : "Play"}</button>
        <button type="button" className="chip" disabled={!shown.length} onClick={() => { setPlaying(false); setCursor((n) => n == null ? 0 : Math.max(0, n - 1)); }}>Back</button>
        <button type="button" className="chip" disabled={!shown.length} onClick={() => { setPlaying(false); setCursor((n) => n == null ? 0 : Math.min(shown.length - 1, n + 1)); }}>Step</button>
        {cursor != null && <button type="button" className="chip" onClick={() => { setPlaying(false); setCursor(null); }}>Latest</button>}
      </div>
      <div className="btn-grid">
        <button type="button" className={`chip ${cat === "all" ? "on" : ""}`} onClick={() => setCat("all")}>All</button>
        {kinds.map((k) => <button key={k} type="button" className={`chip ${cat === k ? "on" : ""}`} onClick={() => setCat(k)}>{KIND_LABEL[k] || k}</button>)}
      </div>
      {rows.map((e: any, i: number) => (
        <div key={`${e.t}-${i}`} className={`entry k-${e.kind} ${cursor != null && i === rows.length - 1 ? "on" : ""}`}>
          <span className="t">{clockTime(e.t)}</span>
          <span><span className="formno">{KIND_LABEL[e.kind] || e.kind || "Note"}</span> {e.text}</span>
        </div>
      ))}
      {!rows.length && <div className="small muted">Nothing in this category yet.</div>}
    </div>
  );
}
