import { memo, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import maplibregl, { GeoJSONSource, Map as MLMap, Marker } from "maplibre-gl";
import { api } from "./api";
import { bearingDeg, cutLine, destination } from "./util";
import { densityColor } from "./weatherLayer";
import { baseLayers, densityLayers, DENSITY_LAYERS, INFRA_LINE_KINDS, NO_HOVER, OVERLAY_OPACITY, PAPER, SEA, stationLabelLayer, weatherLayer } from "./mapLayers";
import { poiBadgeSvg, poiIconKey, poiLabel, registerPoiIcons } from "./poiIcons";

const STREET_STYLE = "https://tiles.openfreemap.org/styles/positron";

export type Tool =
  | null | "position" | "station" | "pin" | "line" | "area" | "circle" | "free" | "measure" | "erase"
  | "preview-point" | "preview-thermo" | "thermo-aim" | "anchor" | "box" | "pick-region";
export type Basemap = "atlas" | "osm" | "paper";
export function loadBasemap(): Basemap { try { return (localStorage.getItem("hs-basemap") as Basemap) || "atlas"; } catch { return "atlas"; } }
export function saveBasemap(b: Basemap) { try { localStorage.setItem("hs-basemap", b); } catch { /* ignore */ } }

export type MapProps = {
  mapData: any;
  region: any | null;
  alive: Set<string> | null;
  zone: { center: number[]; radius: number } | null;
  commitStation: string | null;
  markers: { id: string; pos: number[]; team: any; label?: string; me?: boolean }[];
  thermoStart: number[] | null;
  tool: Tool;
  drawColor: string;
  notes: any[];
  preview: { shape?: any; outcome?: any; live?: any; miss?: any; missLive?: any; point: number[] | null; start: number[] | null } | null;
  aim?: { start: number[]; end: number[]; radius: number; rev: number } | null;
  onAim?: (end: number[]) => void;
  aimSpots?: { end: number[]; bits: number; label: string; ride?: boolean }[] | null;   // scored thermometer ends
  onBackground?: () => void;
  regionRev?: string;
  circleRadius?: number | null;
  rings?: { center: number[]; radius: number }[];
  trails?: { team: string; color: string; path: number[][] }[] | null;   // each team's route this round
  heading?: { start: number[]; end: number[]; radius?: number; rev?: number } | null;
  guides?: { keys?: string[]; coast?: boolean; rivers?: boolean; water?: boolean; line?: string | null } | null;
  focus?: { rev: number; geom?: any; center?: number[]; radius?: number; maxZoom?: number; pad?: number | { top: number; bottom: number; left: number; right: number } } | null;
  fitPad?: { top: number; bottom: number; left: number; right: number };   // map edges hidden under panels, for the opening view
  layers: { places: boolean; districts: boolean; labels: boolean; hatch: boolean; elevation?: boolean; coast?: boolean; rivers?: boolean; infra?: boolean };
  units: string;
  basemap?: Basemap;
  boundaries?: { key: string; color: string; label: string }[];
  placeFocus?: string | null;      // show only this place layer (card maker preview)
  weather?: { url: string; bounds: number[] } | null;   // a gradient image over [w, s, e, n]
  density?: Record<string, number> | null;              // tract id -> people/km² choropleth
  overlayOpacity?: number;                              // weather + density layers, 0..1
  legendSlot?: HTMLElement | null;                      // render the map's legends here (the game's legend column)
  onHoverPos?: (pos: [number, number] | null) => void;
  onDensityHover?: (tract: { name: string; value: number } | null) => void;
  regionPick?: { set: string; picked: string[] } | null;
  onRegionPick?: (set: string, id: string) => void;
  onPick: (lonlat: number[]) => void;
  onStation: (id: string) => void;
  onDraw: (feature: any) => void;
  onErase: (id: string) => void;
  onMeasure?: (meters: number) => void;
  onPreviewPoints?: (pts: number[][]) => void;
  onExitTool?: () => void;
};

// ---------------------------------------------------------------- geometry helpers
// Below this share of the play area the possible ground is too small to read as an outline alone.
const SMALL_POSSIBLE_SHARE = 0.15;
// Pins glide between position updates (the server pushes about once a second); a jump bigger than
// this (a fresh round, a replay seek) teleports instead of sweeping across the map.
const PIN_GLIDE_MS = 900;
const PIN_JUMP_DEG = 0.15;

/** Planar area in squared degrees (longitude scaled by cos(lat)); only ever compared as a ratio. */
function geomAreaDeg(g: any): number {
  const ring = (r: number[][]) => {
    let a = 0;
    for (let i = 0, j = r.length - 1; i < r.length; j = i++) a += (r[j][0] - r[i][0]) * (r[j][1] + r[i][1]);
    const k = Math.cos(((r[0]?.[1] || 0) * Math.PI) / 180);
    return Math.abs(a / 2) * k;
  };
  const poly = (rs: number[][][]) => rs.length ? ring(rs[0]) - rs.slice(1).reduce((s, h) => s + ring(h), 0) : 0;
  if (!g) return 0;
  if (g.type === "Feature") return geomAreaDeg(g.geometry);
  if (g.type === "Polygon") return poly(g.coordinates);
  if (g.type === "MultiPolygon") return g.coordinates.reduce((s: number, p: number[][][]) => s + poly(p), 0);
  if (g.type === "GeometryCollection") return g.geometries.reduce((s: number, x: any) => s + geomAreaDeg(x), 0);
  return 0;
}
function circlePoly(center: number[], radiusM: number, n = 72) {
  const [lon, lat] = center;
  const kx = Math.cos((lat * Math.PI) / 180) * 111320, ky = 110574;
  const ring = [];
  for (let i = 0; i <= n; i++) {
    const a = (i / n) * 2 * Math.PI;
    ring.push([lon + (radiusM * Math.cos(a)) / kx, lat + (radiusM * Math.sin(a)) / ky]);
  }
  return { type: "Polygon", coordinates: [ring] };
}
function boxPoly(a: number[], b: number[]) {
  const [w, e] = [Math.min(a[0], b[0]), Math.max(a[0], b[0])], [s, n] = [Math.min(a[1], b[1]), Math.max(a[1], b[1])];
  return { type: "Polygon", coordinates: [[[w, s], [e, s], [e, n], [w, n], [w, s]]] };
}
export function distM(a: number[], b: number[]) {
  const R = 6371000, r = Math.PI / 180;
  const s = Math.sin(((b[1] - a[1]) * r) / 2) ** 2 + Math.cos(a[1] * r) * Math.cos(b[1] * r) * Math.sin(((b[0] - a[0]) * r) / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(s));
}
function pathLen(pts: number[][]) { let t = 0; for (let i = 1; i < pts.length; i++) t += distM(pts[i - 1], pts[i]); return t; }
function bboxOf(geom: any): [[number, number], [number, number]] | null {
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  const walk = (c: any) => {
    if (!c) return;
    if (typeof c[0] === "number") { minX = Math.min(minX, c[0]); maxX = Math.max(maxX, c[0]); minY = Math.min(minY, c[1]); maxY = Math.max(maxY, c[1]); }
    else if (Array.isArray(c)) c.forEach(walk);
  };
  walk(geom?.coordinates);
  return isFinite(minX) ? [[minX, minY], [maxX, maxY]] : null;
}
const EMPTY = { type: "FeatureCollection", features: [] } as any;
const fc = (features: any[]) => ({ type: "FeatureCollection", features }) as any;
const feat = (geometry: any, properties: any = {}) => ({ type: "Feature", geometry, properties });

/** One point per polygon piece of `geom`, tagged with `side`. Zones a quarter mile across are
 *  specks once zoomed out to a whole metro; a dot per piece keeps each side of a split visible. */
function pieceDots(geom: any, side: string) {
  if (!geom) return [];
  const polys = geom.type === "Polygon" ? [geom.coordinates] : geom.type === "MultiPolygon" ? geom.coordinates : [];
  return polys.map((poly: number[][][]) => {
    const ring = poly[0];
    const x = ring.reduce((s, c) => s + c[0], 0) / ring.length, y = ring.reduce((s, c) => s + c[1], 0) / ring.length;
    return feat({ type: "Point", coordinates: [x, y] }, { side });
  });
}

function poiPoints(d: any) {
  const meta = d.poi_meta || {};
  return fc(Object.entries(d.pois || {}).flatMap(([layer, items]: any) => {
    const custom = !!meta[layer]?.custom;
    const icon = poiIconKey(layer, custom);
    const label = poiLabel(layer, meta[layer]?.label);
    return items.map((x: any) => feat({ type: "Point", coordinates: [x.lon, x.lat] },
      { name: x.name, layer, icon, addr: x.addr || "", label, custom }));
  }));
}
function poiAreas(d: any) {
  return fc(Object.entries(d.pois || {}).flatMap(([layer, items]: any) => items.filter((x: any) => x.geom).map((x: any) => feat(x.geom, { name: x.name, layer }))));
}

/** Outline and shade the regions under the pointer, so non-contiguous pieces light up together. */
function outlineDistricts(m: MLMap, feats: any[]) {
  const match = feats.map((f) => ["all", ["==", ["get", "key"], String(f.properties.key)],
    ["==", ["to-string", ["get", "id"]], String(f.properties.id)]]);
  const filter = match.length ? ["any", ...match] as any : NO_HOVER;
  for (const id of ["districts-hover", "districts-hover-fill"]) m.setFilter(id, filter);
}

function hatchImage(stroke: string, fill: string) {
  const s = 12, c = document.createElement("canvas");
  c.width = c.height = s;
  const g = c.getContext("2d")!;
  g.fillStyle = fill;
  g.fillRect(0, 0, s, s);
  g.strokeStyle = stroke;
  g.lineWidth = 1.4;
  g.beginPath(); g.moveTo(0, s); g.lineTo(s, 0); g.moveTo(-s / 2, s / 2); g.lineTo(s / 2, -s / 2); g.moveTo(s / 2, s * 1.5); g.lineTo(s * 1.5, s / 2); g.stroke();
  return g.getImageData(0, 0, s, s);
}

function zoomFor(radius: number) {
  const mpp = Math.max(radius * 2, 80) / 280;
  const zoom = Math.log2((156543.03 * Math.cos(37.4 * Math.PI / 180)) / mpp);
  return Math.max(10, Math.min(16, zoom));
}

/** World minus region → everything outside the region gets hatched. */
function maskFromRegion(region: any) {
  const world = [[-180, -85], [180, -85], [180, 85], [-180, 85], [-180, -85]];
  if (!region || region.type === "GeometryCollection") return null;
  const polys = region.type === "Polygon" ? [region.coordinates] : region.type === "MultiPolygon" ? region.coordinates : [];
  const holes = polys.map((p: any) => p[0]);
  const islands = polys.flatMap((p: any) => p.slice(1).map((ring: any) => feat({ type: "Polygon", coordinates: [ring] })));
  return fc([feat({ type: "Polygon", coordinates: [world, ...holes] }), ...islands]);
}

/** Recolour a vector street style into the atlas palette. */
function themeStreetStyle(m: MLMap) {
  for (const layer of m.getStyle().layers || []) {
    const id = layer.id.toLowerCase();
    try {
      if (layer.type === "background") m.setPaintProperty(layer.id, "background-color", PAPER);
      else if (layer.type === "fill" && id.includes("water")) m.setPaintProperty(layer.id, "fill-color", SEA);
      else if (layer.type === "line" && id.includes("water")) m.setPaintProperty(layer.id, "line-color", "#93b6cf");
      else if (layer.type === "fill" && (id.includes("park") || id.includes("wood") || id.includes("grass") || id.includes("landcover")))
        m.setPaintProperty(layer.id, "fill-color", "#dbe7e0");
      else if (layer.type === "fill" && id.includes("building")) m.setPaintProperty(layer.id, "fill-color", "#d6dee8");
      else if (layer.type === "fill" && (id.includes("landuse") || id.includes("residential"))) m.setPaintProperty(layer.id, "fill-color", "#e2e9f0");
      else if (layer.type === "line" && (id.includes("motorway") || id.includes("trunk") || id.includes("primary")))
        m.setPaintProperty(layer.id, "line-color", id.includes("casing") ? "#b9cbe0" : "#d3e2f2");
      else if (layer.type === "line" && (id.includes("road") || id.includes("highway") || id.includes("street") || id.includes("bridge") || id.includes("tunnel")))
        m.setPaintProperty(layer.id, "line-color", id.includes("casing") ? "#cfd9e4" : "#ffffff");
      else if (layer.type === "line" && id.includes("rail")) m.setPaintProperty(layer.id, "line-color", "#a9b6c6");
      else if (layer.type === "symbol") {
        m.setPaintProperty(layer.id, "text-color", id.includes("water") ? "#5a86a3" : "#3d4f66");
        m.setPaintProperty(layer.id, "text-halo-color", PAPER);
      }
    } catch { /* some layers don't have these paint props */ }
  }
}

async function streetStyleOrNull(): Promise<any | null> {
  try {
    const ctl = new AbortController();
    const t = setTimeout(() => ctl.abort(), 5000);
    const r = await fetch(STREET_STYLE, { signal: ctl.signal });
    clearTimeout(t);
    return r.ok ? await r.json() : null;
  } catch { return null; }
}

// ---------------------------------------------------------------- component
function MapView(p: MapProps) {
  const el = useRef<HTMLDivElement>(null);
  const map = useRef<MLMap | null>(null);
  const [ready, setReady] = useState(false);
  const [basemap, setBasemap] = useState<"streets" | "raster" | "paper">("paper");
  const props = useRef(p);
  props.current = p;
  const labelMarkers = useRef<Marker[]>([]);
  const teamMarkers = useRef<Record<string, Marker>>({});
  const pinGlides = useRef<Record<string, number>>({});

  /** Ease a team pin to its new spot so sped-up bots drive instead of hopping a block per update. */
  function glidePin(id: string, marker: Marker, to: [number, number]) {
    cancelAnimationFrame(pinGlides.current[id]);
    const from = marker.getLngLat();
    const far = Math.abs(to[0] - from.lng) + Math.abs(to[1] - from.lat) > PIN_JUMP_DEG;
    if (far || matchMedia("(prefers-reduced-motion: reduce)").matches) { marker.setLngLat(to); return; }
    const start = performance.now();
    const frame = (now: number) => {
      const k = Math.min(1, (now - start) / PIN_GLIDE_MS);
      const e = 1 - (1 - k) ** 3;
      marker.setLngLat([from.lng + (to[0] - from.lng) * e, from.lat + (to[1] - from.lat) * e]);
      if (k < 1) pinGlides.current[id] = requestAnimationFrame(frame);
    };
    pinGlides.current[id] = requestAnimationFrame(frame);
  }
  const noteMarkers = useRef<Marker[]>([]);
  const aimMarker = useRef<Marker | null>(null);
  const aiming = useRef(false);
  const scale = useRef<maplibregl.ScaleControl | null>(null);
  const draft = useRef<{ pts: number[][]; cursor?: number[]; down?: boolean }>({ pts: [] });
  const [measure, setMeasure] = useState<number | null>(null);
  const [hoverTip, setHoverTip] = useState<string | null>(null);
  const [elevAt, setElevAt] = useState<number | null>(null);
  const [hiddenPlaces, setHiddenPlaces] = useState<string[]>(() => {
    try { return JSON.parse(localStorage.getItem(HIDDEN_PLACES_KEY) || "[]"); } catch { return []; }
  });
  const togglePlaces = (keys: string[], hide: boolean) => setHiddenPlaces((cur) => {
    const next = hide ? [...new Set([...cur, ...keys])] : cur.filter((k) => !keys.includes(k));
    try { localStorage.setItem(HIDDEN_PLACES_KEY, JSON.stringify(next)); } catch { /* private mode */ }
    return next;
  });
  const elevReq = useRef<{ t: number; busy: boolean }>({ t: 0, busy: false });

  // ---------- build once per map
  useEffect(() => {
    if (!el.current || !p.mapData) return;
    let cancelled = false;
    let m: MLMap | null = null;
    (async () => {
      const d = p.mapData;
      const real = !d.land;
      let style: any = { version: 8, sources: {}, layers: [{ id: "bg", type: "background", paint: { "background-color": real ? PAPER : SEA } }] };
      let kind: "streets" | "raster" | "paper" = "paper";
      const want = p.basemap || "atlas";
      const osmRaster = (muted: boolean) => {
        style.sources.osm = { type: "raster", tiles: ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"], tileSize: 256, maxzoom: 19,
          attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors' };
        // winter palette: OSM tiles are images, so frost them (less colour, lifted shadows) instead of recolouring
        style.layers.push({ id: "osm", type: "raster", source: "osm", paint: muted
          ? { "raster-saturation": -0.75, "raster-opacity": 0.55 }
          : { "raster-saturation": -0.45, "raster-brightness-min": 0.06, "raster-contrast": -0.05 } });
        kind = "raster";
      };
      if (real && want === "atlas") {
        const s = await streetStyleOrNull();
        if (s) { style = s; kind = "streets"; } else osmRaster(true);
      } else if (real && want === "osm") osmRaster(false);
      if (cancelled) return;
      setBasemap(kind);
      m = new maplibregl.Map({ container: el.current!, style, attributionControl: { compact: true }, maxPitch: 0, dragRotate: false, pitchWithRotate: false });
      map.current = m;
      m.addControl(new maplibregl.NavigationControl({ showCompass: false }), "bottom-right");
      scale.current = new maplibregl.ScaleControl({ unit: p.units === "us" ? "imperial" : "metric", maxWidth: 120 });
      m.addControl(scale.current, "bottom-right");
      m.on("load", () => setup(m!, d, kind));
    })();
    return () => { cancelled = true; m?.remove(); map.current = null; setReady(false); };
  }, [p.mapData?.id, p.mapData?.hash, p.basemap]);

  function setup(m: MLMap, d: any, kind: string) {
    if (kind === "streets") themeStreetStyle(m);
    // Red means ruled out everywhere: faint hatch for what earlier answers removed, strong for what this one would.
    m.addImage("hatch-ruled", hatchImage("rgba(176, 46, 74, 0.38)", "rgba(230, 233, 238, 0.45)"), { pixelRatio: 2 });
    m.addImage("hatch-red", hatchImage("rgba(176, 46, 74, 0.85)", "rgba(176, 46, 74, 0.32)"), { pixelRatio: 2 });
    registerPoiIcons(m);
    const stationById: Record<string, any> = Object.fromEntries(d.stations.map((s: any) => [s.id, s]));
    if (d.land) m.addSource("land", { type: "geojson", data: feat(d.land) as any });
    m.addSource("boundary", { type: "geojson", data: feat(d.boundary) as any });
    m.addSource("water", { type: "geojson", data: fc((d.water || []).map((w: any) => feat(w))) });
    m.addSource("coast", { type: "geojson", data: fc((d.coastline || []).map((w: any) => feat(w))) });
    m.addSource("rivers", { type: "geojson", data: fc((d.rivers || []).map((w: any) => feat(w))) });
    m.addSource("infra", { type: "geojson", data: fc(Object.entries(d.infra_lines || {}).flatMap(([kind, ls]: any) => ls.map((g: any) => feat(g, { kind })))) });
    m.addSource("districts", { type: "geojson", data: EMPTY });
    const lineFeats = d.lines.map((l: any) => feat(d.line_geometry?.[l.id] ||
      { type: "LineString", coordinates: l.stations.filter((x: string) => stationById[x]).map((x: string) => [stationById[x].lon, stationById[x].lat]) },
      { color: l.color, name: l.name, bus: l.mode === "bus" }));
    m.addSource("lines", { type: "geojson", data: fc(lineFeats) });
    m.addSource("stations", { type: "geojson", data: EMPTY });
    m.addSource("pois", { type: "geojson", data: poiPoints(d) });
    m.addSource("poi-areas", { type: "geojson", data: poiAreas(d) });
    for (const id of ["mask", "possible", "zone", "thermo", "notes", "draft", "preview", "preview-miss", "preview-shape", "preview-pts", "preview-dots", "rings", "aim-spots", "trails"]) m.addSource(id, { type: "geojson", data: EMPTY });

    // elevation: live hillshade on real maps (AWS open terrain tiles) + the baked grid as colour bands
    const ev = d.summary?.elevation;
    if (!d.land) {
      m.addSource("dem", { type: "raster-dem", encoding: "terrarium", tileSize: 256, maxzoom: 14,
        tiles: ["https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"],
        attribution: "Terrain: Mapzen / AWS Open Data" } as any);
    }
    if (ev) {
      const [w, s0, e, n] = ev.bounds;
      m.addSource("elevation", { type: "image", url: `/api/maps/${d.id}/elevation.png`, coordinates: [[w, n], [e, n], [e, s0], [w, s0]] });
    }
    for (const layer of baseLayers({ land: !!d.land, hillshade: !d.land, elevation: !!ev })) m.addLayer(layer);
    if (kind === "streets") {
      let font: string[] = ["Open Sans Regular"];
      for (const layer of m.getStyle().layers || []) {
        const tf = (layer as any).layout?.["text-font"];
        if (Array.isArray(tf) && tf.length) { font = tf; break; }
      }
      try {
        m.addLayer(stationLabelLayer(font));
      } catch { /* this style has no glyphs; names fall back to on-screen markers */ }
    }

    const b = d.boundary.coordinates[0];
    const xs = b.map((c: number[]) => c[0]), ys = b.map((c: number[]) => c[1]);
    try {
      m.fitBounds([[Math.min(...xs), Math.min(...ys)], [Math.max(...xs), Math.max(...ys)]], { padding: props.current.fitPad || 40, duration: 0 });
    } catch { /* padding larger than the canvas */ }

    // Street styles draw names as a symbol layer. Paper and raster label only the stops on screen.
    const syncLabels = () => {
      labelMarkers.current.forEach((mk) => mk.remove());
      labelMarkers.current = [];
      const show = props.current.layers.labels && m.getZoom() >= 12.4;
      if (m.getLayer("station-labels")) {
        m.setLayoutProperty("station-labels", "visibility", props.current.layers.labels ? "visible" : "none");
        return;
      }
      if (!show) return;
      const seen = new Set<string>();
      for (const f of m.queryRenderedFeatures({ layers: ["stations"] })) {
        const id = String(f.properties?.id || "");
        if (!id || seen.has(id) || seen.size >= 40) continue;
        seen.add(id);
        const div = document.createElement("div");
        div.className = "st-label";
        div.textContent = String(f.properties?.name || "");
        const c = (f.geometry as any).coordinates;
        labelMarkers.current.push(new maplibregl.Marker({ element: div, anchor: "bottom", offset: [0, -8] }).setLngLat(c).addTo(m));
      }
    };
    m.on("moveend", syncLabels);
    (m as any)._syncLabels = syncLabels;
    syncLabels();

    const popup = new maplibregl.Popup({ closeButton: false, closeOnClick: false, offset: 14, anchor: "bottom", className: "stpop" });
    for (const layer of ["stations", "pois"]) {
      m.on("mouseenter", layer, (e: any) => {
        if (props.current.tool && !["station"].includes(props.current.tool)) return;
        const f = e.features[0];
        const sub = layer === "stations" ? d.lines.filter((l: any) => l.stations.includes(f.properties.id)).map((l: any) => l.name).join(", ")
          : (f.properties.label || String(f.properties.layer).replace("_", " ")) + (f.properties.addr ? ` · ${f.properties.addr}` : "");
        popup.setLngLat(f.geometry.coordinates).setHTML(`<b>${f.properties.name}</b><br/><span style="font-size:12px">${sub}</span>`).addTo(m);
      });
      m.on("mouseleave", layer, () => popup.remove());
    }
    m.on("mouseenter", "aim-spots", (e: any) => {
      const f = e.features[0];
      m.getCanvas().style.cursor = "pointer";
      popup.setLngLat(f.geometry.coordinates).setHTML(`<span style="font-size:12px">${f.properties.label}</span>`).addTo(m);
    });
    m.on("mouseleave", "aim-spots", () => { m.getCanvas().style.cursor = ""; popup.remove(); });
    let lastTip = "";
    m.on("mousemove", (e: any) => {
      const cur = props.current;
      cur.onHoverPos?.([e.lngLat.lng, e.lngLat.lat]);
      if (!cur.layers.elevation || !d.summary?.elevation) return;
      const now = performance.now();
      if (elevReq.current.busy || now - elevReq.current.t < 400) return;
      elevReq.current = { t: now, busy: true };
      fetch(`/api/maps/${d.id}/elevation?lon=${e.lngLat.lng}&lat=${e.lngLat.lat}`).then((r) => r.ok ? r.json() : null)
        .then((j) => setElevAt(j ? j.m : null)).catch(() => {}).finally(() => { elevReq.current.busy = false; });
    });
    m.on("mouseout", () => props.current.onHoverPos?.(null));
    m.on("click", (e: any) => props.current.onHoverPos?.([e.lngLat.lng, e.lngLat.lat]));
    m.on("mousemove", "districts-fill", (e: any) => {
      if (props.current.tool) return;
      const names = [...new Set(e.features.map((f: any) => `${f.properties.label}: ${f.properties.name}`))].join(" · ");
      if (names === lastTip) return;
      lastTip = names;
      setHoverTip(names);
      outlineDistricts(m, e.features);
    });
    m.on("mouseleave", "districts-fill", () => { lastTip = ""; setHoverTip(null); outlineDistricts(m, []); });
    wireTools(m);
    setReady(true);
  }

  // ---------- drawing tools
  function setDraft(m: MLMap) {
    const t = props.current.tool;
    const { pts, cursor } = draft.current;
    const all = cursor ? [...pts, cursor] : pts;
    const out: any[] = pts.map((c) => feat({ type: "Point", coordinates: c }));
    if ((t === "line" || t === "measure" || t === "free") && all.length >= 2) out.push(feat({ type: "LineString", coordinates: all }));
    if (t === "area" && all.length >= 2) out.push(feat({ type: "Polygon", coordinates: [[...all, all[0]]] }));
    const fixed = props.current.circleRadius;
    if (t === "circle" && fixed && fixed > 0 && !pts.length && cursor) out.push(feat(circlePoly(cursor, fixed)));
    if (t === "circle" && pts.length === 1 && cursor) out.push(feat(circlePoly(pts[0], distM(pts[0], cursor))));
    if (t === "preview-thermo" && all.length >= 2) out.push(feat({ type: "LineString", coordinates: all.slice(0, 2) }));
    if (t === "box" && pts.length === 1 && cursor) out.push(feat(boxPoly(pts[0], cursor)));
    (m.getSource("draft") as GeoJSONSource)?.setData(fc(out));
    if (t === "measure" || t === "line" || t === "free") { const L = pathLen(all); setMeasure(all.length >= 2 ? L : null); props.current.onMeasure?.(L); }
    else if (t === "circle" && props.current.circleRadius && !pts.length) setMeasure(props.current.circleRadius);
    else if (t === "circle" && pts.length === 1 && cursor) setMeasure(distM(pts[0], cursor));
    else setMeasure(null);
  }
  function finish(m: MLMap) {
    const t = props.current.tool;
    const { pts } = draft.current;
    const color = props.current.drawColor;
    if (t === "line" && pts.length >= 2) props.current.onDraw(feat({ type: "LineString", coordinates: pts }, { kind: "line", color }));
    if (t === "free" && pts.length >= 2) props.current.onDraw(feat({ type: "LineString", coordinates: pts.filter((_, i) => i % 2 === 0 || i === pts.length - 1) }, { kind: "free", color }));
    if (t === "area" && pts.length >= 3) props.current.onDraw(feat({ type: "Polygon", coordinates: [[...pts, pts[0]]] }, { kind: "area", color }));
    const end = draft.current.cursor;
    if (t === "box" && pts.length === 1 && end && distM(pts[0], end) > 200) props.current.onDraw(feat(boxPoly(pts[0], end), { kind: "box", color }));
    draft.current = { pts: [] };
    setDraft(m);
  }
  function wireTools(m: MLMap) {
    m.on("click", (e) => {
      const cur = props.current;
      const ll = [e.lngLat.lng, e.lngLat.lat];
      switch (cur.tool) {
        case "station": {
          // a fingertip covers several pixels: take the station nearest the tap within 12 px
          const hits = m.queryRenderedFeatures([[e.point.x - 12, e.point.y - 12], [e.point.x + 12, e.point.y + 12]], { layers: ["stations"] });
          const f = hits.sort((a: any, b: any) => distM(a.geometry.coordinates, ll) - distM(b.geometry.coordinates, ll))[0];
          if (f) cur.onStation(String(f.properties!.id));
          return;
        }
        case "position": case "anchor": cur.onPick(ll); return;
        case "pick-region": {
          const set = cur.regionPick?.set;
          const f = set ? m.queryRenderedFeatures(e.point, { layers: ["districts-fill"] }).find((x: any) => x.properties.key === set) : null;
          if (f && set) cur.onRegionPick?.(set, String(f.properties!.id));
          return;
        }
        case "pin": cur.onDraw(feat({ type: "Point", coordinates: ll }, { kind: "pin", color: cur.drawColor })); return;
        case "erase": {
          const f = m.queryRenderedFeatures([[e.point.x - 6, e.point.y - 6], [e.point.x + 6, e.point.y + 6]], { layers: ["notes-pt", "notes-line", "notes-fill"] })[0];
          if (f) cur.onErase(String(f.properties!.id));
          return;
        }
        case "circle": {
          const fixed = cur.circleRadius;
          if (fixed && fixed > 0) {
            cur.onDraw(feat(circlePoly(ll, fixed), { kind: "circle", color: cur.drawColor, radius: Math.round(fixed) }));
            draft.current = { pts: [] }; setDraft(m);
            return;
          }
          if (!draft.current.pts.length) { draft.current = { pts: [ll] }; setDraft(m); }
          else {
            const c = draft.current.pts[0], r = distM(c, ll);
            cur.onDraw(feat(circlePoly(c, r), { kind: "circle", color: cur.drawColor, radius: Math.round(r) }));
            draft.current = { pts: [] }; setDraft(m);
          }
          return;
        }
        case "line": case "area": case "measure":
          draft.current.pts.push(ll); setDraft(m); return;
        case "preview-point": cur.onPreviewPoints?.([ll]); return;
        case "preview-thermo": {
          draft.current.pts.push(ll);
          if (draft.current.pts.length === 2) { cur.onPreviewPoints?.(draft.current.pts); draft.current = { pts: [] }; }
          setDraft(m); return;
        }
        case "thermo-aim": {
          const aim = cur.aim;
          if (!aim) return;
          // a scored end (a station past the distance, say) is taken as is; elsewhere aim at the card's distance
          const spot = m.queryRenderedFeatures([[e.point.x - 8, e.point.y - 8], [e.point.x + 8, e.point.y + 8]], { layers: ["aim-spots"] })[0];
          const end = spot ? (spot.geometry as any).coordinates : destination(aim.start, bearingDeg(aim.start, ll), aim.radius);
          cur.onAim?.(end);
          return;
        }
        default: {
          // touch has no hover: a tap shows the district names (and elevation) under the finger
          const under = m.getLayer("districts-fill") ? m.queryRenderedFeatures(e.point, { layers: ["districts-fill"] }) : [];
          const names = [...new Set(under.map((f: any) => `${f.properties.label}: ${f.properties.name}`))].join(" · ");
          setHoverTip(names || null);
          outlineDistricts(m, under);
          if (cur.layers.elevation && cur.mapData.summary?.elevation)
            fetch(`/api/maps/${cur.mapData.id}/elevation?lon=${ll[0]}&lat=${ll[1]}`).then((r) => r.ok ? r.json() : null)
              .then((j) => setElevAt(j ? j.m : null)).catch(() => {});
          cur.onBackground?.();
        }
      }
    });
    m.on("dblclick", (e) => {
      const t = props.current.tool;
      if (t === "line" || t === "area" || t === "measure") { e.preventDefault(); draft.current.pts.pop(); if (t === "measure") { draft.current.cursor = undefined; setDraft(m); } else finish(m); }
    });
    m.on("mousemove", (e) => {
      const t = props.current.tool;
      const ll = [e.lngLat.lng, e.lngLat.lat];
      if (t === "free" && draft.current.down) { draft.current.pts.push(ll); setDraft(m); return; }
      if (t === "box" && draft.current.down) { draft.current.cursor = ll; setDraft(m); return; }
      if (t === "circle" && props.current.circleRadius) { draft.current.cursor = ll; setDraft(m); return; }
      if (["line", "area", "measure", "circle", "preview-thermo"].includes(t || "") && draft.current.pts.length) { draft.current.cursor = ll; setDraft(m); }
    });
    const dragging = () => ["free", "box"].includes(props.current.tool || "");
    const down = (e: any) => { if (dragging()) { draft.current = { pts: [[e.lngLat.lng, e.lngLat.lat]], down: true }; } };
    const move = (e: any) => {
      if (!dragging() || !draft.current.down) return;
      const ll = [e.lngLat.lng, e.lngLat.lat];
      if (props.current.tool === "box") draft.current.cursor = ll; else draft.current.pts.push(ll);
      setDraft(m);
    };
    const up = () => { if (dragging() && draft.current.down) { draft.current.down = false; finish(m); } };
    m.on("mousedown", down); m.on("touchstart", down);
    m.on("touchmove", move);
    m.on("mouseup", up); m.on("touchend", up);
    (m as any)._finishDraft = () => finish(m);
    (m as any)._cancelDraft = () => { draft.current = { pts: [] }; setDraft(m); };
  }

  // tool changes: reset draft, toggle pan/zoom interactions
  useEffect(() => {
    const m = map.current;
    if (!m || !ready) return;
    draft.current = { pts: [] };
    setDraft(m);
    if (p.tool === "free" || p.tool === "box") m.dragPan.disable(); else m.dragPan.enable();
    if (["line", "area", "measure"].includes(p.tool || "")) m.doubleClickZoom.disable(); else m.doubleClickZoom.enable();
    m.getCanvas().style.cursor = p.tool ? (p.tool === "erase" ? "not-allowed" : p.tool === "pick-region" ? "pointer" : "crosshair") : "";
  }, [p.tool, ready]);

  // ---------- dynamic data
  // Split so a new drawing does not re-upload districts, stations and the hatch.
  const boundaryKey = JSON.stringify(p.boundaries);
  const adminCache = useRef<Record<string, any[]>>({});
  const [adminRev, setAdminRev] = useState(0);
  useEffect(() => {
    const id = p.mapData?.id;
    const hash = p.mapData?.hash || "";
    if (!id) return;
    const keys = (p.boundaries || []).map((b) => b.key).filter(Boolean);
    const missing = keys.filter((k) => adminCache.current[`${hash}:${k}`] === undefined);
    if (!missing.length) return;
    let cancel = false;
    Promise.all(missing.map((k) => api(`/api/maps/${id}/admin/${encodeURIComponent(k)}`).then((r) => [k, r.regions]).catch(() => [k, []])))
      .then((rows) => {
        if (cancel) return;
        for (const [k, regions] of rows) adminCache.current[`${hash}:${k}`] = regions as any[];
        setAdminRev((n) => n + 1);
      });
    return () => { cancel = true; };
  }, [boundaryKey, p.mapData?.id, p.mapData?.hash]);

  useEffect(() => {
    const m = map.current;
    if (!m || !ready) return;
    const d = props.current.mapData;
    const hash = d?.hash || "";
    const sets = props.current.boundaries ?? (props.current.layers.districts ? Object.keys(d.admin_meta || {}).slice(0, 1).map((k) => ({ key: k, color: "#5f6e7f", label: k })) : []);
    const pick = props.current.regionPick;
    const picked = new Set(pick?.picked || []);
    (m.getSource("districts") as GeoJSONSource).setData(fc(sets.flatMap((b) => (adminCache.current[`${hash}:${b.key}`] || []).map((a: any) =>
      feat(a.polygon, { name: a.name, color: b.color, label: b.label, id: a.id, key: b.key, picked: pick?.set === b.key && picked.has(a.id) })))));
    const on = props.current.layers.districts || (props.current.guides?.keys || []).length ? "visible" : "none";
    for (const id of ["districts", "districts-casing", "districts-fill", "districts-hover", "districts-hover-fill"]) m.setLayoutProperty(id, "visibility", on);
  }, [ready, boundaryKey, p.layers.districts, p.guides, p.mapData?.hash, adminRev, JSON.stringify(p.regionPick)]);

  // The weather gradient sits under the district lines, so borders stay readable over it.
  useEffect(() => {
    const m = map.current;
    if (!m || !ready) return;
    const wx = p.weather;
    if (!wx) { if (m.getLayer("weather")) m.setLayoutProperty("weather", "visibility", "none"); return; }
    const [w, s0, e, n] = wx.bounds;
    const coordinates: any = [[w, n], [e, n], [e, s0], [w, s0]];
    const src = m.getSource("weather") as any;
    if (src) src.updateImage({ url: wx.url, coordinates });
    else {
      m.addSource("weather", { type: "image", url: wx.url, coordinates });
      m.addLayer(weatherLayer(props.current.overlayOpacity ?? OVERLAY_OPACITY), "districts-fill");
    }
    m.setLayoutProperty("weather", "visibility", "visible");
  }, [ready, p.weather?.url]);

  // Population density choropleth over Census tracts, also under district borders.
  useEffect(() => {
    const m = map.current;
    if (!m || !ready) return;
    const dens = p.density;
    if (!dens) {
      for (const id of DENSITY_LAYERS) if (m.getLayer(id)) m.setLayoutProperty(id, "visibility", "none");
      return;
    }
    const key = `${p.mapData?.hash || ""}:tract`;
    const draw = (tracts: any[]) => {
      const vals = Object.values(dens);
      const maxVal = vals.length ? Math.max(...vals) : 1;
      const data = fc(tracts.filter((t) => dens[t.id] !== undefined)
        .map((t) => feat(t.polygon, { id: t.id, name: t.name, dens: dens[t.id], color: densityColor(dens[t.id], maxVal) })));
      const src = m.getSource("density") as GeoJSONSource | undefined;
      if (src) src.setData(data);
      else {
        m.addSource("density", { type: "geojson", data });
        for (const layer of densityLayers(props.current.overlayOpacity ?? OVERLAY_OPACITY)) m.addLayer(layer, "districts-fill");
        let hovered = "";
        const pointTract = (e: any) => {
          const f = e.features?.[0];
          if (!f || f.properties.id === hovered) return;
          hovered = f.properties.id;
          m.setFilter("density-hover", ["==", ["get", "id"], hovered]);
          props.current.onDensityHover?.({ name: f.properties.name, value: Number(f.properties.dens) });
        };
        m.on("mousemove", "density-fill", pointTract);
        m.on("click", "density-fill", pointTract);   // touch screens have no hover
        m.on("mouseleave", "density-fill", () => {
          hovered = "";
          m.setFilter("density-hover", ["==", ["get", "id"], ""]);
          props.current.onDensityHover?.(null);
        });
      }
      for (const id of DENSITY_LAYERS) m.setLayoutProperty(id, "visibility", "visible");
    };
    if (adminCache.current[key]) { draw(adminCache.current[key]); return; }
    api(`/api/maps/${p.mapData.id}/admin/tract`)
      .then((d) => { adminCache.current[key] = d.regions || []; if (props.current.density) draw(adminCache.current[key]); }).catch(() => {});
  }, [ready, p.density, p.mapData?.hash]);

  useEffect(() => {
    const m = map.current;
    if (!m || !ready) return;
    const o = p.overlayOpacity ?? OVERLAY_OPACITY;
    if (m.getLayer("weather")) m.setPaintProperty("weather", "raster-opacity", o);
    if (m.getLayer("density-fill")) m.setPaintProperty("density-fill", "fill-opacity", o);
  }, [ready, p.overlayOpacity]);

  const aliveKey = p.alive ? [...p.alive].join(",") : "";
  useEffect(() => {
    const m = map.current;
    if (!m || !ready) return;
    const d = props.current.mapData;
    const alive = props.current.alive;
    (m.getSource("stations") as GeoJSONSource).setData(fc(d.stations.map((s: any) => feat({ type: "Point", coordinates: [s.lon, s.lat] },
      { id: s.id, name: s.name, alive: alive ? alive.has(s.id) : true, commit: s.id === props.current.commitStation,
        bus: (s.modes || []).length === 1 && s.modes[0] === "bus" }))));
  }, [ready, aliveKey, p.commitStation, p.mapData?.hash, p.mapData?.stations?.length]);

  useEffect(() => {
    const m = map.current;
    if (!m || !ready) return;
    const cur = props.current;
    const shape = cur.region && cur.region.type !== "GeometryCollection" ? cur.region : null;
    (m.getSource("mask") as GeoJSONSource).setData(cur.layers.hatch ? maskFromRegion(cur.region) || EMPTY : EMPTY);
    (m.getSource("possible") as GeoJSONSource).setData(shape || EMPTY);
    const whole = cur.mapData?.boundary ? geomAreaDeg(cur.mapData.boundary) : 0;
    const small = !!shape && whole > 0 && geomAreaDeg(shape) / whole < SMALL_POSSIBLE_SHARE;
    m.setLayoutProperty("possible-casing", "visibility", small ? "visible" : "none");
  }, [ready, p.regionRev, p.layers.hatch]);

  useEffect(() => {
    const m = map.current;
    if (!m || !ready) return;
    (m.getSource("trails") as GeoJSONSource).setData(p.trails?.length ? {
      type: "FeatureCollection",
      features: p.trails.filter((t) => t.path.length > 1).map((t) => ({
        type: "Feature", properties: { team: t.team, color: t.color }, geometry: { type: "LineString", coordinates: t.path } })),
    } as any : EMPTY);
  }, [ready, p.trails]);

  useEffect(() => {
    const m = map.current;
    if (!m || !ready) return;
    const cur = props.current;
    (m.getSource("zone") as GeoJSONSource).setData(cur.zone ? feat(circlePoly(cur.zone.center, cur.zone.radius)) as any : EMPTY);
    const thermo: any[] = [];
    if (cur.thermoStart) thermo.push(feat({ type: "Point", coordinates: cur.thermoStart }));
    const head = cur.heading;
    if (head?.start && head?.end && distM(head.start, head.end) > 15) {
      thermo.push(feat({ type: "LineString", coordinates: [head.start, head.end] }, { kind: "travel" }));
      thermo.push(feat({ type: "LineString", coordinates: cutLine(head.start, head.end) }, { kind: "cut" }));
      if (head.radius) thermo.push(feat(circlePoly(head.start, head.radius), { kind: "ring" }));
    }
    (m.getSource("thermo") as GeoJSONSource).setData(fc(thermo));
  }, [ready, p.zone?.radius, p.zone?.center?.[0], p.zone?.center?.[1], p.thermoStart?.[0], p.thermoStart?.[1], p.heading]);

  useEffect(() => {
    const m = map.current;
    if (!m || !ready) return;
    const showPlaces = p.layers.places || !!p.placeFocus;
    if (m.getLayer("coast")) m.setLayoutProperty("coast", "visibility", p.layers.coast || p.guides?.coast ? "visible" : "none");
    if (m.getLayer("rivers")) m.setLayoutProperty("rivers", "visibility", p.layers.rivers || p.guides?.rivers ? "visible" : "none");
    if (m.getLayer("water-x") && !p.mapData?.land) m.setLayoutProperty("water-x", "visibility", p.guides?.water ? "visible" : "none");
    // the menu shows every infrastructure line; an open question shows only its own kind
    for (const { kind } of INFRA_LINE_KINDS)
      m.setLayoutProperty(`infra-${kind}`, "visibility", p.layers.infra || p.guides?.line === kind ? "visible" : "none");
    // An open question's place type always shows, even if the legend has it switched off.
    const filter = p.placeFocus ? ["==", ["get", "layer"], p.placeFocus]
      : hiddenPlaces.length ? ["!", ["in", ["get", "layer"], ["literal", hiddenPlaces]]] : null;
    for (const id of ["pois", "poi-areas"]) {
      m.setLayoutProperty(id, "visibility", showPlaces ? "visible" : "none");
      m.setFilter(id, filter as any);
    }
    for (const id of ["elevation", "hillshade"]) if (m.getLayer(id)) m.setLayoutProperty(id, "visibility", p.layers.elevation ? "visible" : "none");
    (m as any)._syncLabels?.();
    scale.current?.setUnit(p.units === "us" ? "imperial" : "metric");
  }, [ready, p.layers, p.guides, p.placeFocus, p.units, p.mapData?.land, hiddenPlaces]);

  // place layers can change while the map is open (card maker)
  useEffect(() => {
    const m = map.current;
    if (!ready || !m || !p.mapData) return;
    (m.getSource("pois") as GeoJSONSource)?.setData(poiPoints(p.mapData));
    (m.getSource("poi-areas") as GeoJSONSource)?.setData(poiAreas(p.mapData));
  }, [ready, p.mapData]);

  useEffect(() => {
    const m = map.current;
    if (!m || !ready) return;
    (m.getSource("notes") as GeoJSONSource).setData(fc(p.notes));
    noteMarkers.current.forEach((mk) => mk.remove());
    noteMarkers.current = p.notes.filter((n: any) => n.properties.label && n.geometry.type === "Point").map((n: any) => {
      const div = document.createElement("div");
      div.className = "note-label";
      div.textContent = n.properties.label;
      return new maplibregl.Marker({ element: div, anchor: "left", offset: [10, 0] }).setLngLat(n.geometry.coordinates).addTo(m);
    });
  }, [ready, p.notes.map((n: any) => n.properties?.id).join("|")]);

  useEffect(() => {
    const m = map.current;
    if (!m || !ready) return;
    const pv = p.preview;
    const live = pv?.live || pv?.outcome;
    (m.getSource("preview") as GeoJSONSource).setData(live ? feat(live) as any : EMPTY);
    (m.getSource("preview-miss") as GeoJSONSource).setData(pv?.miss ? feat(pv.miss) as any : EMPTY);
    (m.getSource("preview-shape") as GeoJSONSource).setData(pv?.shape ? feat(pv.shape) as any : EMPTY);
    // dots flag the pieces of your live map; struck-out ground past it needs no markers
    (m.getSource("preview-dots") as GeoJSONSource).setData(fc([...pieceDots(pv?.missLive ?? pv?.miss, "miss"), ...pieceDots(live, "live")]));
    const pts = [pv?.point, pv?.start].filter(Boolean).map((c) => feat({ type: "Point", coordinates: c }));
    (m.getSource("preview-pts") as GeoJSONSource).setData(fc(pts));
  }, [ready, p.preview]);

  useEffect(() => {
    const m = map.current;
    const f = p.focus;
    if (!m || !ready || !f) return;
    const pad = typeof f.pad === "number"
      ? { top: f.pad, bottom: f.pad, left: f.pad, right: f.pad }
      : (f.pad || { top: 36, bottom: 64, left: 24, right: 64 });
    const box = f.geom ? bboxOf(f.geom) : null;
    const wide = box && (box[1][0] - box[0][0] > 0.8 || box[1][1] - box[0][1] > 0.8);
    // flyTo's `padding` sticks to the camera and is added to every later fit, so a move made with the
    // drawer open would squeeze all later fits into the strip beside it; an offset does the same
    // centring for this one move only.
    const p0 = m.getPadding();
    if (p0.top || p0.bottom || p0.left || p0.right) m.setPadding({ top: 0, bottom: 0, left: 0, right: 0 });
    try {
      if (box && !wide) m.fitBounds(box, { padding: pad, maxZoom: f.maxZoom || 14, duration: 450 });
      else if (f.center) m.flyTo({ center: f.center as [number, number], zoom: Math.min(f.maxZoom || 15, zoomFor(f.radius || 700)),
        offset: [(pad.left - pad.right) / 2, (pad.top - pad.bottom) / 2], duration: 450 });
    } catch { /* padding larger than the canvas */ }
  }, [ready, p.focus?.rev]);

  const aimKey = p.aim ? `${p.aim.rev}:${p.aim.radius}:${p.aim.start[0]}:${p.aim.start[1]}` : "";
  useEffect(() => {
    const m = map.current;
    aimMarker.current?.remove();
    aimMarker.current = null;
    if (!m || !ready || !p.aim) return;
    const el = document.createElement("div");
    el.className = "aim-handle";
    el.title = "Drag to aim the thermometer";
    const mk = new maplibregl.Marker({ element: el, draggable: true, anchor: "center" }).setLngLat(p.aim.end as [number, number]).addTo(m);
    const snap = () => {
      const aim = props.current.aim;
      if (!aim) return;
      const ll = mk.getLngLat();
      const end = destination(aim.start, bearingDeg(aim.start, [ll.lng, ll.lat]), aim.radius);
      mk.setLngLat(end as [number, number]);
      props.current.onAim?.(end);
    };
    mk.on("dragstart", () => { aiming.current = true; });
    mk.on("drag", snap);
    mk.on("dragend", () => { snap(); aiming.current = false; });
    aimMarker.current = mk;
    return () => { mk.remove(); if (aimMarker.current === mk) aimMarker.current = null; };
  }, [ready, aimKey]);
  useEffect(() => {
    if (!aimMarker.current || aiming.current || !p.aim) return;
    aimMarker.current.setLngLat(p.aim.end as [number, number]);
  }, [p.aim?.end?.[0], p.aim?.end?.[1], aimKey]);

  useEffect(() => {
    const m = map.current;
    if (!m || !ready) return;
    (m.getSource("aim-spots") as GeoJSONSource).setData(fc((p.aimSpots || []).map((s) =>
      feat({ type: "Point", coordinates: s.end }, { bits: s.bits, label: s.label, ride: !!s.ride }))));
  }, [ready, p.aimSpots]);

  const ringKey = JSON.stringify(p.rings || []);
  useEffect(() => {
    const m = map.current;
    if (!m || !ready) return;
    const rings = props.current.rings || [];
    (m.getSource("rings") as GeoJSONSource).setData(fc(rings.filter((r) => r.radius > 0).map((r) => feat(circlePoly(r.center, r.radius)))));
  }, [ready, ringKey]);

  useEffect(() => {
    const m = map.current;
    if (!m || !ready) return;
    const seen = new Set<string>();
    // Spread pins that share a spot in screen pixels so teams at the same station never hide each other.
    const groups = new Map<string, any[]>();
    for (const mk of p.markers) {
      const k = `${Math.round(mk.pos[0] * 2000)},${Math.round(mk.pos[1] * 2000)}`;
      const g = groups.get(k);
      if (g) g.push(mk); else groups.set(k, [mk]);
    }
    const offsets = new Map<string, [number, number]>();
    for (const g of groups.values()) {
      const n = g.length;
      if (n === 1) { offsets.set(g[0].id, [0, 0]); continue; }
      const r = n === 2 ? 26 : 34;
      g.forEach((mk, i) => {
        const a = n === 2 ? (i === 0 ? Math.PI : 0) : (-Math.PI / 2 + (2 * Math.PI * i) / n);
        offsets.set(mk.id, [Math.round(Math.cos(a) * r), Math.round(Math.sin(a) * r * (n === 2 ? 0 : 0.7))]);
      });
    }
    for (const mk of p.markers) {
      seen.add(mk.id);
      let marker = teamMarkers.current[mk.id];
      const fresh = !marker;
      if (!marker) {
        marker = new maplibregl.Marker({ element: document.createElement("div"), anchor: "bottom" }).setLngLat(mk.pos as any).addTo(m);
        teamMarkers.current[mk.id] = marker;
      }
      const t = mk.team;
      const div = marker.getElement();
      // Rebuilding the pin on every move would restart its offset transition, so only when it changes.
      const html = `<div class="pin ${mk.me ? "me" : ""}" style="--c:${t.color}"><div class="pin-head">${t.letter}</div><div class="pin-tag">${mk.label || t.name.replace(" Line", "")}</div><div class="pin-tail"></div></div>`;
      if (div.dataset.html !== html) { div.innerHTML = html; div.dataset.html = html; }
      div.title = mk.label || t.name;
      const [ox, oy] = offsets.get(mk.id) || [0, 0];
      (div.firstElementChild as HTMLElement).style.translate = `${ox}px ${oy}px`;
      if (fresh) marker.setLngLat(mk.pos as any);
      else glidePin(mk.id, marker, mk.pos as [number, number]);
    }
    for (const id of Object.keys(teamMarkers.current)) if (!seen.has(id)) {
      cancelAnimationFrame(pinGlides.current[id]);
      teamMarkers.current[id].remove();
      delete teamMarkers.current[id];
    }
  }, [ready, JSON.stringify(p.markers)]);

  const fmt = (m: number) => p.units === "us" ? (m < 320 ? `${Math.round(m / 0.3048)} ft` : `${(m / 1609.344).toFixed(2)} mi`) : (m < 1000 ? `${Math.round(m)} m` : `${(m / 1000).toFixed(2)} km`);
  const drawing = ["line", "area", "measure"].includes(p.tool || "");
  const drawTool = drawing || p.tool === "circle" || p.tool === "free";
  const touch = typeof window !== "undefined" && matchMedia("(pointer: coarse)").matches;
  const drawText = p.tool === "circle" ? (p.circleRadius ? "Tap the centre. The circle uses the range you typed." : "Tap the centre, then tap the edge")
    : p.tool === "free" ? "Drag to sketch"
    : p.tool === "measure" ? (touch ? "Tap points to measure" : "Click points to measure")
    : touch ? "Tap to add points, then Finish" : "Click to add points · double-click to finish";
  // Done keeps a line or area in progress (finish() drops it if it has too few points)
  const exitDraw = () => {
    const m = map.current as any;
    if (p.tool === "line" || p.tool === "area") m?._finishDraft?.(); else m?._cancelDraft?.();
    p.onExitTool?.();
  };
  const showPlaces = p.layers.places || !!p.placeFocus;
  const legends = p.mapData && (p.layers.elevation || showPlaces) ? (
    <>
      {p.layers.elevation && <ElevLegend ev={p.mapData.summary?.elevation} at={elevAt} units={p.units} live={!p.mapData.land} />}
      {showPlaces && <PoiLegend mapData={p.mapData} focus={p.placeFocus} hidden={hiddenPlaces} onToggle={togglePlaces} />}
    </>
  ) : null;

  return (
    <div className="mapwrap">
      <div ref={el} className="mapcanvas" />
      {hoverTip && <div className="map-hover">{hoverTip}</div>}
      {basemap === "paper" && p.mapData && !p.mapData.land && (p.basemap || "atlas") !== "paper" && <div className="map-note">Street tiles unavailable offline; showing the frozen map only.</div>}
      {legends && (p.legendSlot ? createPortal(legends, p.legendSlot) : <div className="map-legends">{legends}</div>)}
      {(measure !== null || drawTool) && (
        <div className="draw-hint">
          {measure !== null && <b>{fmt(measure)}</b>}
          {drawTool && <span>{drawText}</span>}
          {(p.tool === "line" || p.tool === "area") && <button className="chip" onClick={() => (map.current as any)?._finishDraft?.()}>Finish</button>}
          {drawTool && <button className="chip ghost" onClick={exitDraw}>Done</button>}
        </div>
      )}
    </div>
  );
}

// The game clock re-renders every second. Skip that unless a map prop actually changed.
export default memo(MapView, (a, b) => a.mapData === b.mapData && a.region === b.region && a.regionRev === b.regionRev
  && a.alive === b.alive && a.zone === b.zone && a.commitStation === b.commitStation && a.markers === b.markers
  && a.thermoStart === b.thermoStart && a.tool === b.tool && a.drawColor === b.drawColor && a.notes === b.notes
  && a.preview === b.preview && a.layers === b.layers && a.units === b.units && a.basemap === b.basemap
  && a.placeFocus === b.placeFocus && a.circleRadius === b.circleRadius && a.rings === b.rings
  && a.boundaries === b.boundaries && a.heading === b.heading && a.guides === b.guides && a.focus === b.focus
  && a.aim === b.aim && a.aimSpots === b.aimSpots && a.weather === b.weather && a.density === b.density
  && a.overlayOpacity === b.overlayOpacity && a.regionPick === b.regionPick && a.trails === b.trails
  && a.legendSlot === b.legendSlot);

// ---------------------------------------------------------------- elevation legend
const BANDS: [number, string][] = [[0, "#c6e0be"], [20, "#d6e7ba"], [60, "#ece6b2"], [150, "#e8cc96"], [300, "#93a9c3"], [600, "#7f92a7"], [1000, "#dadee2"]];

function ElevLegend({ ev, at, units, live }: { ev: any; at: number | null; units: string; live: boolean }) {
  const f = (m: number) => units === "us" ? `${Math.round(m * 3.28084).toLocaleString()} ft` : `${Math.round(m).toLocaleString()} m`;
  if (!ev) return (
    <div className="elev-legend"><span className="eyebrow">Elevation</span>
      <span className="small">{live ? "Shaded relief from live terrain tiles. Rebuild this map online to bake heights for the sea-level question." : "This map has no elevation data."}</span></div>
  );
  const top = Math.max(ev.max_m, 1);
  const shown = BANDS.filter(([z]) => z <= top);
  return (
    <div className="elev-legend">
      <span className="eyebrow">Elevation</span>
      <div className="elev-ramp">{shown.map(([z, c]) => <i key={z} style={{ background: c }} />)}</div>
      <div className="elev-ticks"><span>{f(Math.max(ev.min_m, 0))}</span><span>{f(ev.max_m)}</span></div>
      <b className="elev-at">{at === null ? "Hover the map" : f(at)}</b>
    </div>
  );
}

// ---------------------------------------------------------------- POI legend
const HIDDEN_PLACES_KEY = "hs-hidden-places";

function PoiLegend({ mapData, focus, hidden, onToggle }: {
  mapData: any; focus?: string | null; hidden: string[]; onToggle: (keys: string[], hide: boolean) => void;
}) {
  const [open, setOpen] = useState(true);
  const meta = mapData.poi_meta || {};
  const layers = Object.entries(mapData.pois || {})
    .filter(([k, items]: any) => Array.isArray(items) && items.length > 0 && (!focus || k === focus))
    .map(([k, items]: any) => ({
      key: k,
      icon: poiIconKey(k, !!meta[k]?.custom),
      // a card-maker layer can share a built-in's name ("Library"), so say which one it is
      label: poiLabel(k, meta[k]?.label) + (meta[k]?.custom ? " (custom)" : ""),
      count: items.length,
    }))
    .sort((a, b) => a.label.localeCompare(b.label));
  if (!layers.length) return null;
  const keys = layers.map((x) => x.key);
  const shown = keys.filter((k) => !hidden.includes(k)).length;
  return (
    <div className={`poi-legend ${open ? "open" : ""}`}>
      <div className="poi-legend-head">
        <button type="button" className="poi-legend-title" onClick={() => setOpen((v) => !v)} aria-expanded={open}>
          <span className="eyebrow">Places</span>
          <span className="small muted">{focus ? "This question" : open ? `${shown} of ${keys.length}` : `${shown}/${keys.length}`} {open ? "▲" : "▼"}</span>
        </button>
        {open && !focus && (
          <button type="button" className="poi-legend-all" onClick={() => onToggle(keys, shown > 0)}>
            {shown > 0 ? "None" : "All"}
          </button>
        )}
      </div>
      {open && (
        <div className="poi-legend-list">
          {layers.map((x) => {
            const off = !focus && hidden.includes(x.key);
            return (
              <button key={x.key} type="button" className={`poi-legend-row ${off ? "off" : ""}`} disabled={!!focus}
                      aria-pressed={!off} title={`${off ? "Show" : "Hide"} ${x.label.toLowerCase()} (${x.count})`}
                      onClick={() => onToggle([x.key], !off)}>
                <img className="poi-legend-ico" src={`data:image/svg+xml;charset=utf-8,${encodeURIComponent(poiBadgeSvg(x.icon))}`} alt="" />
                <span>{x.label}</span>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}
