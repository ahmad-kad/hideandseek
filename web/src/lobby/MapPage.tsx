import { useEffect, useMemo, useRef, useState } from "react";
import { api, pollJob } from "../api";
import MapView, { Basemap, loadBasemap, saveBasemap } from "../MapView";
import { Icon } from "../icons";
import { forTravelMode, mapQuery, toggleKey } from "../util";

const BOUNDS_PRESET = { label: "San Jose to Palo Alto", south: 37.19, west: -122.21, north: 37.48, east: -121.72 };
const CALIFORNIA = { label: "California", south: 32.53, west: -124.48, north: 42.01, east: -114.13 };

export function MapPage({ view, isHost, set, toast }: any) {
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
  const toggleInPlay = (k: string) => set({ admin_layers: toggleKey(inPlay, k) });
  const stopPoll = useRef<(() => void) | null>(null);
  useEffect(() => () => stopPoll.current?.(), []);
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
      stopPoll.current?.();
      stopPoll.current = pollJob(`/api/maps/build/${id}`, (st) => {
        setStatus((x) => ({ ...x, [id]: st }));
        if (st.state === "running") return;
        load();
        if (st.state === "done") { toast.ok("Map built"); set({ map_id: id }); }
        else toast.error(st.error || "Build failed");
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
