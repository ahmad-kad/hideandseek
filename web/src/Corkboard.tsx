import "@fontsource/permanent-marker/400.css";
import "@fontsource/caveat/600.css";
import { useEffect, useMemo, useRef, useState } from "react";
import { TeamFace } from "./common";
import { Icon } from "./icons";
import { CATEGORY_LABEL, CAT_COLOR, dur, fmtDist, haversine, teamOf, whoOf } from "./util";

/** The seekers' case board from the show: a pinned paper map, photos, analysis notes and a case file. */

const M_PER_DEG = 111320;
const MIN_SPAN = 0.04;         // degrees; keeps a tiny remaining area from filling the paper
const FRAME_PAD = 1.5;
const TILT = [-2.2, 1.6, -1.1, 2.4, -2.6, 0.9];
const CAT_TINT: Record<string, string> = {
  matching: "#cfdae6", measuring: "#dde3c4", thermometer: "#f4e2b4", radar: "#f3d3b4", tentacles: "#e6d3dd", weather: "#d4e2f2", photo: "#d4e3e2",
};

type Proj = (c: number[]) => number[];

function ringsOf(g: any): number[][][] {
  if (!g) return [];
  if (g.type === "Polygon") return g.coordinates;
  if (g.type === "MultiPolygon") return g.coordinates.flat();
  if (g.type === "GeometryCollection") return g.geometries.flatMap(ringsOf);
  return [];
}

function linesOf(g: any): number[][][] {
  if (!g) return [];
  if (g.type === "LineString") return [g.coordinates];
  if (g.type === "MultiLineString") return g.coordinates;
  return [];
}

function pathOf(pts: number[][], p: Proj, close: boolean) {
  return pts.map((c, i) => { const [x, y] = p(c); return `${i ? "L" : "M"}${x.toFixed(1)} ${y.toFixed(1)}`; }).join("") + (close ? "Z" : "");
}

/** Equirectangular projection that frames `coords` with margin and fills a `width` x `height` pixel box. */
function fitProjection(coords: number[][], width: number, height: number) {
  let w = Infinity, s = Infinity, e = -Infinity, n = -Infinity;
  for (const [x, y] of coords) { w = Math.min(w, x); e = Math.max(e, x); s = Math.min(s, y); n = Math.max(n, y); }
  if (!isFinite(w)) return null;
  const kx = Math.cos(((s + n) / 2) * Math.PI / 180);
  let spanX = Math.max((e - w) * kx, MIN_SPAN) * FRAME_PAD, spanY = Math.max(n - s, MIN_SPAN) * FRAME_PAD;
  if (spanY / spanX < height / width) spanY = (spanX * height) / width;
  else spanX = (spanY * width) / height;
  const left = (w + e) / 2 - spanX / kx / 2, top = (s + n) / 2 + spanY / 2;
  const scale = width / spanX;
  const proj: Proj = ([x, y]) => [(x - left) * kx * scale, (top - y) * scale];
  return { proj, metres: (m: number) => (m / M_PER_DEG) * scale };
}

function nearestStation(mapData: any, pos: number[]) {
  let best: any = null, bestD = Infinity;
  for (const s of mapData.stations) {
    const d = haversine(pos, [s.lon, s.lat]);
    if (d < bestD) { bestD = d; best = s; }
  }
  return best;
}

function Tag({ x, y, text, dark = true, anchor = "start" }: { x: number; y: number; text: string; dark?: boolean; anchor?: "start" | "middle" }) {
  const w = text.length * 7.4 + 12;
  const left = anchor === "middle" ? x - w / 2 : x;
  return (
    <g className="pm-tag">
      <rect x={left} y={y - 11} width={w} height={20} rx={2} fill={dark ? "#172231" : "#fff"} />
      <text x={left + w / 2} y={y + 4} textAnchor="middle" fill={dark ? "#fff" : "#172231"}>{text}</text>
    </g>
  );
}

function PersonPin({ x, y, team, tag, label }: { x: number; y: number; team: any; tag: string; label?: string }) {
  return (
    <g className="pm-person">
      <path d={`M${x} ${y}c-6-9-17-17-17-29a17 17 0 1 1 34 0c0 12-11 20-17 29z`} fill={team?.color || "#1e2a3a"} stroke="#fff" strokeWidth={2.5} />
      <circle cx={x} cy={y - 29} r={12} fill="#fff" />
      <text x={x} y={y - 24} textAnchor="middle" className="pm-letter" fill={team?.color || "#1e2a3a"}>{team?.letter || "?"}</text>
      <Tag x={x} y={y - 56} text={tag.toUpperCase()} anchor="middle" />
      {label && <Tag x={x + 10} y={y + 2} text={label} />}
    </g>
  );
}

function useBoxSize() {
  const ref = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState<{ w: number; h: number } | null>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => {
      const { width, height } = e.contentRect;
      if (width > 0 && height > 0) setSize({ w: Math.round(width), h: Math.round(height) });
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, size] as const;
}

function PinMap({ view, role, mapData, region, asks }: any) {
  const r = view.round;
  const [box, size] = useBoxSize();
  const people: any[] = Object.entries(r?.positions || {}).map(([t, pos]: any) => ({ id: t, pos, team: teamOf(view, t), tag: r.seekers.includes(t) ? "Seekers" : "Team" }));
  if (role === "hider" && (r?.hider_spot || r?.hider_pos)) people.push({ id: "hider", pos: r.hider_spot || r.hider_pos, team: teamOf(view, r.hider), tag: "Hider" });
  const commitStation = r?.commit?.station && mapData?.stations.find((s: any) => s.id === r.commit.station);
  const zone = r?.commit?.point || (commitStation ? [commitStation.lon, commitStation.lat] : null);
  const framed: number[][] = [...people.map((m) => m.pos), ...asks.filter((a: any) => a.pos).map((a: any) => a.pos)];
  if (zone) framed.push(zone);
  const frameKey = framed.map((c) => c.join(",")).join(";");

  const base = useMemo(() => {
    if (!mapData || !size) return null;
    const regionRings = region ? ringsOf(region.geojson) : [];
    const coords = [...regionRings.flat(), ...framed];
    const fit = fitProjection(coords.length ? coords : mapData.stations.map((s: any) => [s.lon, s.lat]), size.w, size.h);
    if (!fit) return null;
    const byId: Record<string, any> = Object.fromEntries(mapData.stations.map((s: any) => [s.id, s]));
    const lines = mapData.lines.map((l: any) => {
      const geom = linesOf(mapData.line_geometry?.[l.id]);
      const paths = geom.length ? geom : [l.stations.filter((x: string) => byId[x]).map((x: string) => [byId[x].lon, byId[x].lat])];
      return { id: l.id, color: l.color || "#1e2a3a", bus: l.mode === "bus", d: paths.map((p: number[][]) => pathOf(p, fit.proj, false)).join("") };
    });
    return {
      ...fit, lines,
      region: regionRings.map((ring) => pathOf(ring, fit.proj, true)).join(""),
      stations: mapData.stations.map((s: any) => ({ id: s.id, name: s.name, xy: fit.proj([s.lon, s.lat]) })),
    };
  }, [mapData?.hash, region?.rev, size?.w, size?.h, frameKey]);

  if (!base || !size) return <div className="pinmap" ref={box}><div className="pm-loading">Unfolding the map</div></div>;
  const alive = region && !view.free_anchor ? new Set<string>(region.stations) : null;
  const p = base.proj;

  return (
    <div className="pinmap" ref={box}>
    <svg viewBox={`0 0 ${size.w} ${size.h}`} role="img" aria-label="Pinned map of the remaining area">
      <defs>
        <pattern id="pm-hatch" width="9" height="9" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
          <rect width="9" height="9" fill="#9fbcc6" /><line x1="0" y1="0" x2="0" y2="9" stroke="#2f4f5e" strokeWidth="3" strokeOpacity=".55" />
        </pattern>
      </defs>
      <rect width={size.w} height={size.h} fill="url(#pm-hatch)" />
      {base.region && <path d={base.region} fill="#fbfdff" fillRule="evenodd" stroke="#172231" strokeWidth={2} />}
      {base.lines.map((l: any) => l.bus
        ? <path key={l.id} d={l.d} fill="none" stroke={l.color} strokeWidth={1.4} strokeDasharray="4 3" opacity={0.7} />
        : <g key={l.id}><path d={l.d} fill="none" stroke="#fff" strokeWidth={5.5} strokeLinecap="round" strokeLinejoin="round" />
            <path d={l.d} fill="none" stroke={l.color} strokeWidth={3.2} strokeLinecap="round" strokeLinejoin="round" /></g>)}
      {base.stations.map((s: any) => {
        const on = !alive || alive.has(s.id);
        return <circle key={s.id} cx={s.xy[0]} cy={s.xy[1]} r={on ? 3 : 1.8} fill={on ? "#fff" : "#757f8a"} stroke={on ? "#1e2a3a" : "none"} strokeWidth={1.2} />;
      })}
      {zone && <circle cx={p(zone)[0]} cy={p(zone)[1]} r={Math.max(9, base.metres(view.zone_radius))} fill="none" stroke="#b02e4a" strokeWidth={2} strokeDasharray="5 4" />}
      {asks.map((a: any) => {
        if (!a.pos) return null;
        const [x, y] = p(a.pos);
        const ring = a.category === "radar" && a.distance_m && a.status !== "open"
          ? <circle cx={x} cy={y} r={base.metres(a.distance_m)} fill="none" stroke={CAT_COLOR.radar} strokeWidth={1.6} strokeDasharray="4 3" /> : null;
        const trip = a.category === "thermometer" && a.extra?.start
          ? <line x1={p(a.extra.start)[0]} y1={p(a.extra.start)[1]} x2={x} y2={y} stroke={CAT_COLOR.thermometer} strokeWidth={2.4} strokeLinecap="round" /> : null;
        return (
          <g key={a.id} className="pm-q">
            {ring}{trip}
            <circle cx={x} cy={y} r={9} fill={CAT_COLOR[a.category] || "#1e2a3a"} stroke="#fff" strokeWidth={2} />
            <text x={x} y={y + 4} textAnchor="middle" className="pm-num">{a.n}</text>
          </g>
        );
      })}
      {people.map((m) => {
        const [x, y] = p(m.pos);
        const near = nearestStation(mapData, m.pos);
        return <PersonPin key={m.id} x={x} y={y} team={m.team} tag={m.tag} label={near?.name} />;
      })}
    </svg>
    </div>
  );
}

function answerStamp(a: any) {
  if (a.status === "open") return "Waiting";
  if (a.status === "vetoed") return "Vetoed";
  if (a.status === "randomized") return "Randomized";
  return a.answer?.label || "Answered";
}

export default function Corkboard({ view, role, mapData, region, now, onShowAsk, onShowNote, onClose }: any) {
  const r = view.round;
  useEffect(() => {
    // a dialog opened over the board takes Escape first
    const k = (e: KeyboardEvent) => e.key === "Escape" && !document.querySelector(".modal-back") && onClose();
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);

  const asks = useMemo(() => (r?.asks || []).slice().sort((a: any, b: any) => a.t - b.t).map((a: any, i: number) => ({ ...a, n: i + 1 })), [r?.asks]);
  const photos = asks.filter((a: any) => a.category === "photo");
  const findings = asks.filter((a: any) => a.category !== "photo");
  const notes = (r?.notes || []).filter((f: any) => f.properties?.label && f.geometry?.type === "Point");
  const hider = r ? teamOf(view, r.hider) : null;
  const clock = r?.clock?.[view.me?.team] || Object.values(r?.clock || {})[0] as any;
  const seeking = clock ? (clock.ended || clock.paused ? clock.elapsed_s : clock.elapsed_s + (now - view.now)) : 0;
  const curses = (r?.curses || []).filter((c: any) => ["active", "proof"].includes(c.status));
  const answered = asks.filter((a: any) => a.status === "answered").length;
  const units = view.settings.units;

  return (
    <div className="cork" role="dialog" aria-label="Case board">
      <button type="button" className="cork-close" onClick={onClose}>Back to map</button>

      <section className="cork-map pinned">
        <PinMap view={view} role={role} mapData={mapData} region={region} asks={asks} />
        {hider && (
          <figure className="wanted">
            <i className="clip" aria-hidden="true" />
            <span className="marker">Wanted</span>
            <div className="wanted-photo" style={{ ["--c" as any]: hider.color }}><TeamFace team={hider} size={70} /></div>
            <figcaption>{role === "hider" ? "that's you" : whoOf(hider)}</figcaption>
          </figure>
        )}
        <div className="pm-key"><i className="k-live" /> still possible <i className="k-out" /> ruled out <i className="k-q" /> question asked</div>
      </section>

      <section className="cork-photos">
        <h3 className="tape">Photos</h3>
        <div className="polaroids">
          {photos.map((a: any, i: number) => (
            <figure key={a.id} className={`polaroid ${a.status === "answered" && a.answer?.value === "photo" ? "sent" : ""}`} style={{ rotate: `${TILT[i % TILT.length]}deg` }}>
              <i className="tack" aria-hidden="true" />
              <div className="pol-shot">{Icon.photo}<span className="pol-stamp">{answerStamp(a)}</span></div>
              <figcaption>{a.label}</figcaption>
            </figure>
          ))}
          {!photos.length && <p className="cork-empty">No photos requested yet.</p>}
        </div>
      </section>

      <section className="cork-analysis pinned">
        <h3 className="tape">Analysis</h3>
        <div className="stickies">
          {findings.map((a: any, i: number) => {
            const can = a.pos && a.status === "answered";
            return (
              <button key={a.id} type="button" className="sticky" disabled={!can} onClick={() => can && onShowAsk(a)}
                      style={{ background: CAT_TINT[a.category] || "#fff6b8", rotate: `${TILT[(i + 2) % TILT.length]}deg` }}
                      title={can ? "Show both sides of this answer on the map" : undefined}>
                <span className="st-head"><b style={{ background: CAT_COLOR[a.category] }}>{a.n}</b>{CATEGORY_LABEL[a.category]}{a.category === "radar" && a.distance_m ? ` · ${fmtDist(a.distance_m, units)}` : ""}</span>
                <span className="st-text">{a.prompt}</span>
                <span className="st-answer">{answerStamp(a)}</span>
              </button>
            );
          })}
          {notes.map((f: any, i: number) => (
            <button key={f.id || i} type="button" className="sticky note" onClick={() => onShowNote(f.geometry.coordinates)}
                    style={{ rotate: `${TILT[(i + 4) % TILT.length]}deg` }} title="Show this note on the map">
              <span className="st-head">Map note</span>
              <span className="st-text">{f.properties.label}</span>
            </button>
          ))}
          {!findings.length && !notes.length && <p className="cork-empty">Answers land here as sticky notes. Labelled pins from the Draw panel do too.</p>}
        </div>
      </section>

      <section className="cork-file">
        <h3 className="marker">Case file</h3>
        <dl>
          <dt>Round</dt><dd>{r ? `${r.idx + 1} of ${view.order.length}` : "None"}</dd>
          <dt>Hider</dt><dd>{hider ? whoOf(hider) : "Unknown"}</dd>
          <dt>{role === "hider" ? "Hidden for" : "Seeking for"}</dt><dd>{r?.state === "hiding" ? `Hiding, ${dur(r.hide_end_t - now)} left` : dur(seeking)}</dd>
          {region && !view.free_anchor && <><dt>Zones left</dt><dd>{region.stations.length}</dd></>}
          {region && <><dt>Area possible</dt><dd>{region.area_km2} km²</dd></>}
          <dt>Questions</dt><dd>{answered} answered of {asks.length}</dd>
          <dt>{role === "hider" ? "Curses cast" : "Curses on you"}</dt><dd>{curses.length || "None"}</dd>
        </dl>
      </section>
    </div>
  );
}
