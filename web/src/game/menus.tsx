import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { useToast } from "../common";
import { isHost } from "../util";
import { HowToPlay } from "../HowToPlay";
import { Icon } from "../icons";
import { alertsEnabled, setAlertsEnabled } from "../alerts";
import { PushState, disablePush, enablePush, pushState } from "../push";
import { HiderCalls } from "./panels";

/** A menu that closes on a map tap, Escape (via `dismiss`), or any press outside its own wrapper. */
export function useDismiss(dismiss: number) {
  const [open, setOpen] = useState(false);
  const seen = useRef(dismiss);
  const wrap = useRef<HTMLDivElement>(null);
  useEffect(() => { if (seen.current !== dismiss) { seen.current = dismiss; setOpen(false); } }, [dismiss]);
  useEffect(() => {
    if (!open) return;
    const away = (e: PointerEvent) => { if (!wrap.current?.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("pointerdown", away);
    return () => document.removeEventListener("pointerdown", away);
  }, [open]);
  return [open, setOpen, wrap] as const;
}

const PUSH_NOTE: Partial<Record<PushState, string>> = {
  install: "On iPhone and iPad: Share, then Add to Home Screen, then open the game from there.",
  denied: "Notifications are blocked for this site in the browser's settings.",
};

/** Notifications when the app is closed or the phone is locked; the server never pushes while it is in front. */
function LockScreenAlerts({ session }: any) {
  const [state, setState] = useState<PushState | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => { pushState().then(setState).catch(() => setState("unsupported")); }, []);
  if (!state || state === "unsupported") return null;
  const toggle = () => {
    setBusy(true); setError("");
    (state === "on" ? disablePush(session) : enablePush(session))
      .then(setState).catch((e) => setError(e instanceof Error ? e.message : String(e))).finally(() => setBusy(false));
  };
  return (
    <>
      <button role="switch" aria-checked={state === "on"} disabled={busy || state === "install" || state === "denied"} onClick={toggle}>
        Lock-screen alerts: {state === "on" ? "On" : "Off"}</button>
      {(PUSH_NOTE[state] || error) && <span className="small muted">{error || PUSH_NOTE[state]}</span>}
    </>
  );
}

export function GameMenu({ tips, showTips, view, role, run, dismiss, session }: any) {
  const [open, setOpen, wrap] = useDismiss(dismiss);
  const seeking = view.round?.state === "seeking";
  const host = isHost(view);
  const [alerts, setAlerts] = useState(alertsEnabled);
  const [help, setHelp] = useState(false);
  return (
    <div className="menu-wrap" ref={wrap}>
      <button className="chip hud-chip" onClick={() => setOpen(!open)}>Menu</button>
      {help && <HowToPlay onClose={() => setHelp(false)} />}
      {open && (
        <div className="menu">
          {role === "hider" && seeking && <HiderCalls view={view} run={run} compact onDone={() => setOpen(false)} />}
          {role === "seeker" && seeking && <span className="small muted">The hider confirms who found them; the first find ends every hunt.</span>}
          {host && <button className="danger" onClick={() => { if (confirm("End the game for everyone?")) run({ type: "end_game" }, "Game ended").then(() => setOpen(false)).catch(() => {}); }}>End the game</button>}
          <button onClick={() => { setOpen(false); setHelp(true); }}>How to play</button>
          <button role="switch" aria-checked={tips} onClick={() => showTips(!tips)}>What to do next: {tips ? "On" : "Off"}</button>
          <button role="switch" aria-checked={alerts} onClick={() => { setAlertsEnabled(!alerts); setAlerts(!alerts); }}>
            Sound and alerts: {alerts ? "On" : "Off"}</button>
          <LockScreenAlerts session={session} />
          <button onClick={() => { location.hash = ""; }}>Leave</button>
          <span className="small muted">Leave takes you to the home page; the game keeps going and you can come back. End the game stops it for everyone.</span>
        </div>
      )}
    </div>
  );
}

export function LocateMenu({ myPos, zone, mapData, onFocus, dismiss }: any) {
  const [open, setOpen, wrap] = useDismiss(dismiss);
  const [q, setQ] = useState("");
  const hits = useMemo(() => {
    const s = q.trim().toLowerCase();
    if (!mapData || s.length < 2) return [];
    const stations = (mapData.stations || []).filter((st: any) => st.name.toLowerCase().includes(s)).slice(0, 6)
      .map((st: any) => ({ name: st.name, pos: [st.lon, st.lat], kind: "Station" }));
    const places = Object.entries(mapData.pois || {}).flatMap(([, items]: any) =>
      items.filter((p: any) => (p.name || "").toLowerCase().includes(s)).slice(0, 3)
        .map((p: any) => ({ name: p.name, pos: [p.lon, p.lat], kind: "Place" })));
    return [...stations, ...places].slice(0, 8);
  }, [q, mapData]);
  const go = (pos: number[], radius = 650) => { onFocus({ center: pos, radius, maxZoom: 16 }); setOpen(false); };
  return (
    <div className="menu-wrap" ref={wrap}>
      <button className={`tool-fab ${open ? "on" : ""}`} aria-label="Find a place" onClick={() => setOpen(!open)}>{Icon.locate}<span className="fab-l">Find</span></button>
      {open && (
        <div className="menu menu-left" style={{ width: 260 }}>
          <span className="eyebrow">Find</span>
          <button className="chip" disabled={!myPos} onClick={() => myPos && go(myPos, 450)}>Center on me</button>
          <button className="chip" disabled={!zone} onClick={() => zone && go(zone.center, Math.max(zone.radius, 400))}>Center on the zone</button>
          <label className="field">Place or station<input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Diridon, a park…" /></label>
          {hits.map((h) => (
            <button key={`${h.kind}:${h.name}:${h.pos[0]}`} className="chip" onClick={() => go(h.pos)}>{h.name} <span className="small muted">{h.kind}</span></button>
          ))}
        </div>
      )}
    </div>
  );
}

export function DevMenu({ view, session, viewAs, run, dismiss }: any) {
  const [open, setOpen, wrap] = useDismiss(dismiss);
  if (!(view.sandbox && view.real_pid === view.host)) return <span className="hud-code">{view.code}</span>;
  const toast = useToast();
  const setClock = (body: any) => api(`/api/lobbies/${view.id}/clock`, { token: session.token, ...body }).catch(toast.error);
  return (
    <div className="menu-wrap" ref={wrap}>
      <button className="chip hud-chip" onClick={() => setOpen(!open)}>{Icon.gear} <span className="hide-sm">Sandbox · </span>{view.speed}×</button>
      {open && (
        <div className="menu">
          <span className="eyebrow">Clock</span>
          <div className="btn-grid">{[1, 10, 30, 60, 120].map((x) => <button key={x} className={`chip ${view.speed === x ? "on" : ""}`} onClick={() => setClock({ speed: x })}>{x}×</button>)}</div>
          <button className="chip" onClick={() => run({ type: "admin_skip" }).catch(() => {})}>Skip hiding / intermission</button>
          <span className="eyebrow">Play as</span>
          <div className="btn-grid">
            {view.teams.flatMap((t: any) => t.players.map((p: any) => (
              <button key={p.id} className={`chip ${view.me?.id === p.id && !view.god ? "on" : ""}`} onClick={() => { viewAs(p.id, false); setOpen(false); }}>{t.letter} · {p.name}</button>)))}
          </div>
          <label className="row small"><input type="checkbox" style={{ width: "auto" }} checked={!!view.god} onChange={(e) => viewAs(view.me.id, e.target.checked)} /> God view (see everything)</label>
          <span className="small muted">Lobby {view.code}</span>
        </div>
      )}
    </div>
  );
}

export function LayerMenu({ layers, setLayers, basemap, setBasemap, sets, meta, shown, setShown, real, dismiss, wxMetric, setWxMetric }: any) {
  const [open, setOpen, wrap] = useDismiss(dismiss);
  const items: [string, string][] = [["hatch", "Hatch ruled-out area"], ["labels", "Station names"], ["districts", "Boundary sets"], ["coast", "Coastline"], ["rivers", "Rivers"], ["infra", "Freeways and power lines"], ["places", "Places (POIs)"], ["elevation", "Elevation"], ["density", "Population density"], ["weather", "Live weather gradient"], ["trails", "Route trails"]];
  const aqiOn = !!layers.weather && wxMetric === "aqi";
  return (
    <div className="menu-wrap" ref={wrap}>
      <button className={`tool-fab ${open ? "on" : ""}`} aria-label="Map layers" onClick={() => setOpen(!open)}>{Icon.layers}<span className="fab-l">Layers</span></button>
      {open && (
        <div className="menu menu-left">
          <span className="eyebrow">Layers</span>
          {items.map(([k, label]) => (
            <label key={k} className="row small"><input type="checkbox" style={{ width: "auto" }} checked={!!layers[k]} onChange={(e) => setLayers({ ...layers, [k]: e.target.checked })} /> {label}</label>
          ))}
          {setWxMetric && (
            <label className="row small"><input type="checkbox" style={{ width: "auto" }} checked={aqiOn} onChange={(e) => {
              if (e.target.checked) { setWxMetric("aqi"); setLayers({ ...layers, weather: true }); }
              else setLayers({ ...layers, weather: false });
            }} /> Air quality (AQI)</label>
          )}
          {sets.length > 0 && <>
            <span className="eyebrow">Boundaries shown</span>
            <div className="btn-grid">{sets.map((k: string) => (
              <button key={k} className={`chip ${shown.includes(k) ? "on" : ""}`} onClick={() => setShown(shown.includes(k) ? shown.filter((x: string) => x !== k) : [...shown, k])}>{meta[k]?.label || k}</button>))}</div>
          </>}
          {real && <>
            <span className="eyebrow">Base map</span>
            <div className="btn-grid">{[["atlas", "Atlas"], ["osm", "OpenStreetMap"], ["paper", "Paper"]].map(([k, l]) => (
              <button key={k} className={`chip ${basemap === k ? "on" : ""}`} onClick={() => setBasemap(k)}>{l}</button>))}</div>
          </>}
        </div>
      )}
    </div>
  );
}
