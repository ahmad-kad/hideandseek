import { useEffect, useMemo, useRef, useState } from "react";
import { api, apiReq } from "./api";
import MapView, { loadBasemap } from "./MapView";
import { Icon } from "./icons";
import { forTravelMode, mapQuery } from "./util";

// Card maker: turn a US brand, a kind of place, or your own file into matching / measuring /
// tentacles question cards. Places are fetched once, merged across sources, frozen beside the map.

const SOURCES: [string, string, string][] = [
  ["osm", "OpenStreetMap", "Community map, via Overpass. Good for categories and most chains."],
  ["atp", "All the Places", "Scraped from each chain's own store locator. Best for brands."],
  ["overture", "Overture Maps", "Large open places dataset (brands by Wikidata id)."],
  ["imls", "IMLS libraries", "Federal survey of every US public library outlet (attach its CSV)."],
  ["census", "US Census", "Official campus outlines (colleges, national parks, military)."],
  ["file", "My file", "Any GeoJSON or CSV with latitude/longitude columns."],
];
const VERDICT: Record<string, string> = { great: "Great", ok: "OK", weak: "Weak", useless: "Useless" };
const MI = 1609.344;

export default function CardMaker({ view, isHost, set, toast }: any) {
  const mapId = view.settings.map_id;
  const units = view.settings.units;
  const [mode, setMode] = useState<"brand" | "category" | "file">("brand");
  const [q, setQ] = useState("");
  const [brands, setBrands] = useState<any[]>([]);
  const [cats, setCats] = useState<any[]>([]);
  const [picks, setPicks] = useState<any[]>([]);            // brands or categories to fetch, one card each
  const [label, setLabel] = useState("");
  const [srcs, setSrcs] = useState<string[]>(["osm"]);
  const [file, setFile] = useState<{ name: string; text: string } | null>(null);
  const [job, setJob] = useState<any>(null);
  const [layers, setLayers] = useState<any[]>([]);
  const [atpOk, setAtpOk] = useState(false);
  const [focus, setFocus] = useState<string | null>(null);
  const [mapData, setMapData] = useState<any>(null);
  const poll = useRef<any>(null);

  const loadLayers = () => api(`/api/maps/${mapId}/layers`).then((r) => { setLayers(r.layers); setAtpOk(r.atp_available); }).catch(() => {});
  const loadMap = () => api(`/api/maps/${mapId}${mapQuery(view.settings.travel_mode)}`).then(setMapData).catch(() => {});
  const refreshPlaces = () => api(`/api/maps/${mapId}/places`).then((p) => {
    setMapData((d: any) => d ? { ...d, pois: p.pois, poi_meta: p.poi_meta } : d);
  }).catch(() => {});
  useEffect(() => { loadLayers(); loadMap(); api("/api/places/categories").then(setCats).catch(() => {}); }, [mapId, view.settings.travel_mode]);
  useEffect(() => {
    const t = setTimeout(() => api(`/api/places/brands?q=${encodeURIComponent(q)}`).then((r) => setBrands(r.brands)).catch(() => {}), 180);
    return () => clearTimeout(t);
  }, [q]);
  useEffect(() => () => clearInterval(poll.current), []);
  useEffect(() => {   // sensible default sources for what was picked
    if (mode === "brand") setSrcs(atpOk ? ["atp", "osm"] : ["osm"]);
    if (mode === "category") setSrcs(["osm"]);
    if (mode === "file") setSrcs(["file"]);
    setPicks([]); setFile(null);
  }, [mode, atpOk]);

  const inPlay: string[] = view.settings.custom_layers ?? layers.map((l) => l.key);
  const toggleInPlay = (k: string) => set({ custom_layers: inPlay.includes(k) ? inPlay.filter((x) => x !== k) : [...inPlay, k] });

  function specFor(item: any) {
    if (mode === "brand") return item && { type: "brand", wikidata: item.wikidata, name: item.name, tags: item.tags };
    if (mode === "category") return item && { type: "category", preset: item.key };
    return label.trim() && { type: "file", label: label.trim() };
  }
  function togglePick(item: any) {
    const id = item.wikidata || item.key;
    setPicks((xs) => xs.some((x) => (x.wikidata || x.key) === id) ? xs.filter((x) => (x.wikidata || x.key) !== id) : [...xs, item]);
  }
  function waitJob(key: string) {
    return new Promise<any>((resolve) => {
      const t = setInterval(async () => {
        try {
          const s2 = await api(`/api/maps/${mapId}/layers/jobs/${key}`);
          setJob(s2);
          if (s2.state !== "running") { clearInterval(t); resolve(s2); }
        } catch (e) { clearInterval(t); resolve({ state: "error", error: String(e) }); }
      }, 900);
    });
  }
  async function fetchLayer() {
    const batch = mode === "file" ? [null] : picks;
    if (mode === "file" && !label.trim()) return toast.error("Name the places first");
    if (mode !== "file" && !batch.length) return toast.error("Pick one or more brands or kinds of place");
    if ((srcs.includes("file") || srcs.includes("imls")) && !file) return toast.error("Attach the file");
    let lastKey: string | null = null;
    for (let i = 0; i < batch.length; i++) {
      const sp = specFor(batch[i]);
      if (!sp) continue;
      const name = sp.name || sp.preset || sp.label;
      try {
        setJob({ state: "running", log: [`${i + 1} of ${batch.length}: ${name}`] });
        const st = await api(`/api/maps/${mapId}/layers`, { spec: sp, sources: srcs, file_text: file?.text, file_name: file?.name });
        setJob({ ...st, log: [`${i + 1} of ${batch.length}: ${name}`, ...(st.log || [])] });
        const key = st.id.split(":").slice(1).join(":");
        const done = await waitJob(key);
        if (done.state === "done") lastKey = done.key;
        else toast.error(done.error || `${name} failed`);
      } catch (e) { toast.error(e); }
    }
    loadLayers();
    refreshPlaces();
    if (lastKey) { setFocus(lastKey); toast.ok(batch.length > 1 ? `${batch.length} place layers frozen` : "Places frozen and rated"); }
  }
  async function patch(key: string, body: any) {
    try { await apiReq("PATCH", `/api/maps/${mapId}/layers/${key}`, body); loadLayers(); } catch (e) { toast.error(e); }
  }
  async function remove(key: string) {
    if (!confirm("Delete this place layer and its questions?")) return;
    try { await apiReq("DELETE", `/api/maps/${mapId}/layers/${key}`); loadLayers(); refreshPlaces(); if (focus === key) setFocus(null); } catch (e) { toast.error(e); }
  }

  const reachLabel = (m: number) => units === "us" ? `${+(m / MI).toFixed(2)} mi` : `${+(m / 1000).toFixed(2)} km`;
  const parseReach = (v: string) => { const n = parseFloat(v); return isFinite(n) && n > 0 ? n * (units === "us" ? MI : 1000) : null; };

  const shownMap = useMemo(() => forTravelMode(mapData, view.settings.travel_mode), [mapData, view.settings.travel_mode]);
  return (
    <div className="map-page">
      <div className="stack">
        <h1 className="page-title">card maker</h1>
        <span className="small muted">Turn any chain, kind of place or your own list into question cards: "Is your nearest In-N-Out the same as mine?", "closer to or further from a library?", "which McDonald's within 1 mile are you closest to?". Places are fetched once and frozen with the map.</span>

        {isHost && (
          <section className="sect">
            <div className="seg">{([["brand", "A chain"], ["category", "A kind of place"], ["file", "My own list"]] as const).map(([k, l]) => (
              <button key={k} className={mode === k ? "on" : ""} onClick={() => setMode(k)}>{l}</button>))}</div>

            {mode === "brand" && <>
              <input placeholder="Search US brands: In-N-Out, Starbucks, Costco…" value={q} onChange={(e) => setQ(e.target.value)} />
              <div className="chip-wrap">{brands.map((b) => (
                <button key={b.wikidata} className={`chip ${picks.some((x) => x.wikidata === b.wikidata) ? "on" : ""}`} onClick={() => togglePick(b)} title={`${b.category} · ${b.wikidata}${b.states ? " · " + b.states.join(", ") : ""}`}>{b.name}</button>))}</div>
              {picks.length > 0 && <span className="small">{picks.length} selected. Each one is fetched as its own card.</span>}
            </>}

            {mode === "category" && <div className="chip-wrap">{cats.map((c) => (
              <button key={c.key} className={`chip ${picks.some((x) => x.key === c.key) ? "on" : ""}`} onClick={() => { togglePick(c); if (c.imls) setSrcs(["osm"]); }}>{c.label}{c.area ? " (area)" : ""}</button>))}</div>}
            {mode === "category" && picks.some((c) => c.area) && <span className="small muted">Areas: distance is measured to the edge, and standing inside counts as being at it.</span>}
            {mode === "category" && picks.length > 1 && <span className="small">{picks.length} kinds selected. Each becomes its own card.</span>}

            {mode === "file" && <input placeholder="What are they? e.g. Boba shop" value={label} onChange={(e) => setLabel(e.target.value)} />}

            <span className="eyebrow">Sources</span>
            <div className="src-list">{SOURCES.filter(([k]) => mode === "file" ? k === "file" : k !== "file" && (k !== "imls" || picks.some((c) => c.key === "library")) && (k !== "census" || picks.some((c) => c.census)) && (k !== "overture" || mode === "brand")).map(([k, name, d]) => {
              const disabled = k === "atp" && !atpOk;
              return (
                <label key={k} className={`src ${srcs.includes(k) ? "on" : ""} ${disabled ? "off" : ""}`}>
                  <input type="checkbox" disabled={disabled} checked={srcs.includes(k)} onChange={() => setSrcs(srcs.includes(k) ? srcs.filter((x) => x !== k) : [...srcs, k])} />
                  <span><b>{name}</b><span className="small muted"> {disabled ? "Download a weekly run and set HIDESEEK_ATP_ZIP to use it." : d}</span></span>
                </label>);
            })}</div>
            {(srcs.includes("file") || srcs.includes("imls")) && <label className="small">{srcs.includes("imls") ? "IMLS outlet CSV" : "GeoJSON or CSV"}: <input type="file" accept=".csv,.json,.geojson"
              onChange={async (e) => { const f = e.target.files?.[0]; if (f) setFile({ name: f.name, text: await f.text() }); }} /></label>}
            <span className="small muted">More than one source? The same place seen twice (within 80 m) is merged, so they fill each other's gaps. The search widens until the nearest one is found for every spot on the map.</span>
            <button className="primary" disabled={job?.state === "running"} onClick={fetchLayer}>{job?.state === "running" ? "Fetching…" : picks.length > 1 ? `Fetch ${picks.length} cards` : "Fetch, freeze and rate"}</button>
            {job && <pre className="joblog">{(job.log || []).join("\n")}{job.state === "error" ? `\n✗ ${job.error}` : ""}</pre>}
          </section>
        )}

        <section className="sect">
          <span className="eyebrow">Place layers on this map</span>
          {!layers.length && <span className="small muted">None yet.</span>}
          {layers.map((l) => {
            const qs = l.questions || {}, qual = l.quality || {};
            const t = qs.tentacles || {};
            return (
              <div key={l.key} className={`layer-card ${focus === l.key ? "on" : ""}`}>
                <div className="row">
                  <button className={`icon-btn ${focus === l.key ? "on" : ""}`} onClick={() => setFocus(focus === l.key ? null : l.key)} aria-label="Show on map">{Icon.eye}</button>
                  <span className="grow"><b>{l.label}</b> <span className="small muted">· {l.count} places, {l.counts?.inside} in the play area{l.area ? " · areas" : ""}</span></span>
                  <label className="row small"><input type="checkbox" style={{ width: "auto" }} disabled={!isHost} checked={inPlay.includes(l.key)} onChange={() => toggleInPlay(l.key)} /> In play</label>
                </div>
                <div className="small muted">{(l.provenance || []).map((p: any) => p.error ? `${p.source}: failed` : `${p.source} ${p.kept}/${p.raw}`).join(" · ")} · {l.counts?.multi_source} seen by 2+ sources · {l.coverage?.complete ? "coverage complete" : "coverage incomplete"}</div>
                <div className="qrate">
                  {(["matching", "measuring", "tentacles"] as const).map((c) => {
                    const on = c === "tentacles" ? !!t.enabled : !!qs[c];
                    const r = qual[c] || {};
                    return (
                      <label key={c} className={`qr ${c} ${on ? "on" : ""}`}>
                        <input type="checkbox" disabled={!isHost} checked={on} onChange={() => patch(l.key, { questions: c === "tentacles" ? { ...qs, tentacles: { ...t, enabled: !on } } : { ...qs, [c]: !on } })} />
                        <span className="qr-cat">{c}</span>
                        <span className={`verdict ${r.verdict}`}>{VERDICT[r.verdict] || "?"}</span>
                        <span className="small">{r.bits ?? "–"} bits</span>
                        {c === "tentacles" && <input className="reach" defaultValue={reachLabel(t.reach_m || MI)} disabled={!isHost} title="Tentacles reach"
                          onBlur={(e) => { const m = parseReach(e.target.value); if (m && Math.abs(m - (t.reach_m || 0)) > 1) patch(l.key, { questions: { ...qs, tentacles: { ...t, reach_m: m } } }); }} />}
                      </label>);
                  })}
                </div>
                {(qual.notes || []).map((n: string, i: number) => <div key={i} className="small warnline">{n}</div>)}
                <div className="cardrow">
                  {qs.matching && <MiniCard cat="matching" text={`Is your nearest ${l.singular} the same as mine?`} />}
                  {qs.measuring && <MiniCard cat="measuring" text={`Compared to me, are you closer to or further from a ${l.singular}?`} />}
                  {t.enabled && <MiniCard cat="tentacles" text={`Of all the ${l.plural} within ${reachLabel(t.reach_m)} of me, which are you closest to?`} />}
                </div>
                {isHost && <button className="linkish small" onClick={() => remove(l.key)}>Delete layer</button>}
              </div>);
          })}
        </section>
        <span className="small muted">Data: brand list from the Name Suggestion Index; OpenStreetMap © contributors (ODbL); All the Places (CC0); Overture Maps (CDLA-Permissive-2.0); IMLS (public domain).</span>
      </div>
      <div className="map-preview">
        {mapData && <MapView mapData={shownMap} region={null} alive={null} zone={null} commitStation={null} markers={[]} thermoStart={null} tool={null}
          drawColor="#b02e4a" notes={[]} preview={null} layers={{ places: !focus, districts: false, labels: true, hatch: false }} units={units}
          basemap={loadBasemap()} placeFocus={focus} onPick={() => {}} onStation={() => {}} onDraw={() => {}} onErase={() => {}} />}
      </div>
    </div>
  );
}

function MiniCard({ cat, text }: { cat: string; text: string }) {
  return <div className={`mini-card ${cat}`}><span className="band">{cat}</span><span className="body">{text}</span></div>;
}
