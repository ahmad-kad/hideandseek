import { CSSProperties, lazy, Suspense, useEffect, useMemo, useReducer, useRef, useState } from "react";
import { Session, api, useGameNow } from "./api";
import { LineBadge, ShowBoard, useToast } from "./common";
import MapView, { Basemap, Tool, loadBasemap, saveBasemap } from "./MapView";
import { AppMark, Icon } from "./icons";
import { useAlerts } from "./alerts";
import { Heading, Role, initialScreen, screenReducer } from "./screen";
import { clockTime, dur, fmtDist, haversine, mapQuery, teamOf } from "./util";
import { DENSITY_RAMP_CSS, WeatherGrid, densityShare, fmtWeather, gradientUrl, rampCss, valueAt, valueRange } from "./weatherLayer";
import { setHoverPos, setHoverTract, useHover } from "./game/hoverStore";
import { GameMenu, LocateMenu, DevMenu, LayerMenu } from "./game/menus";
import { AskPanel } from "./game/AskPanel";
import { AnswerPanel } from "./game/AnswerPanel";
import { CardsPanel, DrawReveal, HandDock, KeepDialog, PlayDialog } from "./game/cards";
import { useLogStamps } from "./game/moments";
import { StampLayer, useStamps } from "./fx";
import { TeamPanel, DrawPanel, CursesPanel, Journal } from "./game/panels";
import { Leaderboard, RoundIntro } from "./game/boards";
import { NARROW_PX, boxAround, guideOf, rangeMetres } from "./game/shared";

const Corkboard = lazy(() => import("./Corkboard"));
const Timetables = lazy(() => import("./Timetables"));

const NO_NOTES: any[] = [];
const LOW_SHEET_PX = 130;      // a lowered phone sheet (head + peek row); its measured height lags a frame
const OPEN_SHEET_SHARE = 0.6;  // an open phone sheet is 60dvh (styles.css), before it has been measured
const LIVE_VALUES = new Set(["hit", "hotter", "closer", "yes", "same"]);
const MISS_VALUES = new Set(["miss", "colder", "further", "no"]);

function splitSides(outcomes: any[], answer?: string) {
  if (!outcomes?.length) return { live: null, miss: null, missLive: null, liveLabel: "", missLabel: "" };
  const live = (answer && outcomes.find((o) => o.value === answer))
    || outcomes.find((o) => LIVE_VALUES.has(o.value)) || outcomes[0];
  const miss = outcomes.find((o) => o !== live && (answer ? true : MISS_VALUES.has(o.value)))
    || outcomes.find((o) => o !== live) || null;
  // The struck-out side spans every zone in play, not just what is still live.
  return { live: live?.geojson || null, miss: miss?.cut || miss?.geojson || null, missLive: miss?.geojson || null,
           liveLabel: live?.label || "", missLabel: miss?.label || "" };
}

function geomSpan(geom: any) {
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  const walk = (c: any) => {
    if (!c) return;
    if (typeof c[0] === "number") { minX = Math.min(minX, c[0]); maxX = Math.max(maxX, c[0]); minY = Math.min(minY, c[1]); maxY = Math.max(maxY, c[1]); }
    else if (Array.isArray(c)) c.forEach(walk);
  };
  walk(geom?.coordinates);
  return isFinite(minX) ? Math.max(maxX - minX, maxY - minY) : Infinity;
}

export default function Game({ game, session }: { game: any; session: Session }) {
  const { view, recvAt, send, viewAs } = game;
  const now = useGameNow(view, recvAt);
  const toast = useToast();
  const [mapData, setMapData] = useState<any>(null);
  const [screen, dispatch] = useReducer(screenReducer, initialScreen);
  const { panel, sheetLow, tool, heading, overlay, menuEpoch: dismiss } = screen;
  const setTool = (t: Tool) => dispatch({ type: "setTool", tool: t });
  const pickTool = (t: Tool) => dispatch({ type: "pickTool", tool: t });
  const exitTool = () => dispatch({ type: "exitTool" });
  const openPanel = (p: string | null) => dispatch({ type: "openPanel", panel: p });
  const setHeading = (h: Heading) => dispatch({ type: "heading", heading: h });
  const setSheetLow = (low: boolean) => dispatch({ type: "sheet", low });
  // On phones the sheet covers the bottom of the map; map chips and fit padding sit above it.
  const [drawerEl, setDrawerEl] = useState<HTMLElement | null>(null);
  const [sheetH, setSheetH] = useState(0);
  useEffect(() => {
    if (!drawerEl) { setSheetH(0); return; }
    const ro = new ResizeObserver(() => setSheetH(drawerEl.offsetHeight));
    ro.observe(drawerEl);
    return () => ro.disconnect();
  }, [drawerEl]);
  const [drawColor, setDrawColor] = useState<string>("");
  const [layers, setLayers] = useState({ places: false, districts: true, labels: true, hatch: true, elevation: false, coast: false, rivers: false, infra: false, weather: false, density: false, trails: true });
  const [wxGrid, setWxGrid] = useState<WeatherGrid | null>(null);
  const [wxMetric, setWxMetric] = useState("temperature");
  const [densityLoaded, setDensityLoaded] = useState<{ map: string; data: Record<string, number> } | null>(null);
  const densityData = densityLoaded && densityLoaded.map === view.settings.map_id ? densityLoaded.data : null;
  const [overlayOpacity, setOverlayOpacity] = useState(0.7);
  const [legendSlot, setLegendSlot] = useState<HTMLDivElement | null>(null);
  const [pickedGuide, setPickedGuide] = useState<any>(null);
  const [focus, setFocus] = useState<{ rev: number; geom?: any; center?: number[]; radius?: number; maxZoom?: number; pad?: any } | null>(null);
  const [carveView, setCarveView] = useState<string | null>(null);
  const [playing, setPlaying] = useState<any>(null);
  const [preview, setPreview] = useState<any>(null);       // server result + ui state
  const [pendingNoteLabel, setPendingNoteLabel] = useState("");
  const [basemap, setBasemap] = useState<Basemap>(loadBasemap());
  const [bsets, setBsets] = useState<string[] | null>(null);
  const [circleRange, setCircleRange] = useState("");
  const [liveRing, setLiveRing] = useState<{ center: number[]; radius: number } | null>(null);
  const [aimSpots, setAimSpots] = useState<any[] | null>(null);
  const [peekEl, setPeekEl] = useState<HTMLDivElement | null>(null);

  useEffect(() => {
    api(`/api/maps/${view.settings.map_id}${mapQuery(view.settings.travel_mode)}`).then((d) => {
      if (view.settings.travel_mode !== "transit_bus") {
        // bus routes and bus-only stops are only part of the game in rail + bus mode
        d = { ...d, lines: d.lines.filter((l: any) => l.mode !== "bus"),
              stations: d.stations.filter((s: any) => !(s.modes || []).every((m: string) => m === "bus")) };
      }
      setMapData(d);
    }).catch(toast.error);
  }, [view.settings.map_id]);
  useEffect(() => {
    if (!layers.weather) return;
    const load = () => api(`/api/maps/${view.settings.map_id}/weather`).then(setWxGrid).catch((e) => { toast.error(e); setLayers((l) => ({ ...l, weather: false })); });
    load();
    const t = window.setInterval(load, WEATHER_REFRESH_MS);
    return () => clearInterval(t);
  }, [layers.weather, view.settings.map_id]);
  useEffect(() => {
    if (!layers.density || densityData) return;
    const map = view.settings.map_id;
    api(`/api/maps/${map}/density`).then((data) => setDensityLoaded({ map, data })).catch((e) => { toast.error(e); setLayers((l) => ({ ...l, density: false })); });
  }, [layers.density, view.settings.map_id]);
  const wxUrl = useMemo(() => (layers.weather && wxGrid ? gradientUrl(wxGrid, wxMetric, mapData?.boundary) : null), [layers.weather, wxGrid, wxMetric, mapData?.boundary]);
  const wxLayer = useMemo(() => (wxUrl && wxGrid ? { url: wxUrl, bounds: wxGrid.bounds } : null), [wxUrl, wxGrid]);
  const inPlaySets: string[] = view.settings.admin_layers ?? Object.keys(mapData?.admin_meta || {});
  const shownSets = bsets ?? inPlaySets.slice(0, 1);
  const shownKey = shownSets.join("|");
  const openAskId = (view.round?.asks || []).find((a: any) => a.status === "open")?.qid || "";
  const guide = useMemo(() => {
    if (pickedGuide) return pickedGuide;
    if (!openAskId) return null;
    const mine = view.god || view.me?.team === view.round?.hider;
    if (!mine) return null;
    const q = (view.catalog || []).find((x: any) => x.id === openAskId);
    return q ? guideOf(q) : null;
  }, [pickedGuide, openAskId, view.catalog, view.god, view.me?.team, view.round?.hider]);
  const guideKey = guide?.keys?.join("|") || "";
  const boundaries = useMemo(() => {
    const keys = [...new Set([...(shownKey ? shownKey.split("|") : []), ...(guideKey ? guideKey.split("|") : [])])];
    return keys.filter(Boolean).map((k) => ({
      key: k, color: mapData?.admin_meta?.[k]?.color || "#5f6e7f", label: mapData?.admin_meta?.[k]?.label || k,
    }));
  }, [shownKey, guideKey, mapData?.admin_meta]);
  const mapGuides = useMemo(() => (
    guide && (guide.keys.length || guide.coast || guide.rivers || guide.water || guide.line)
      ? { keys: guide.keys, coast: guide.coast, rivers: guide.rivers, water: guide.water, line: guide.line } : null
  ), [guideKey, guide?.coast, guide?.rivers, guide?.water, guide?.line, guide?.keys.length]);

  const r = view.round;
  const me = view.me;
  const role: Role = !r ? "spectator" : view.god || me?.team === r.hider ? "hider" : r.seekers.includes(me?.team) ? "seeker" : "spectator";
  useAlerts(view, role, toast.ok);
  const { stamps, push: stamp } = useStamps();
  useLogStamps(view, stamp);
  const myTeam = teamOf(view, me?.team);
  useEffect(() => { if (!drawColor && myTeam) setDrawColor(myTeam.color); }, [myTeam?.color]);
  const run = (cmd: any, okText?: string) => send(cmd).then(() => okText && toast.ok(okText)).catch((e: unknown) => { toast.error(e); throw e; });

  // Draw powerups put cards straight into the hand, so the reveal diffs the hand on the next update.
  const allCards = (hands: any): any[] => Object.values(hands || {}).flatMap((h: any) => h.cards || []);
  const drawWatch = useRef<{ before: Set<string>; title: string; at: number } | null>(null);
  const [reveal, setReveal] = useState<{ title: string; cards: any[] } | null>(null);
  const runCards = (cmd: any, okText?: string) => {
    const card = cmd.type === "play" ? allCards(r?.hands).find((c) => c.uid === cmd.uid) : null;
    if (card?.type === "powerup" && card.draw) drawWatch.current = { before: new Set(allCards(r?.hands).map((c) => c.uid)), title: `${card.name} played`, at: Date.now() };
    return run(cmd, okText).catch((e: unknown) => { drawWatch.current = null; throw e; });
  };
  useEffect(() => {
    const w = drawWatch.current;
    if (!w) return;
    // an empty deck draws nothing; don't let a later, unrelated hand change trigger the reveal
    if (Date.now() - w.at > DRAW_WATCH_MS) { drawWatch.current = null; return; }
    const fresh = allCards(r?.hands).filter((c) => !w.before.has(c.uid));
    if (!fresh.length) return;
    drawWatch.current = null;
    setReveal({ title: w.title, cards: fresh });
  }, [r?.hands]);
  const units = view.settings.units;
  const circleRadius = tool === "circle" ? rangeMetres(circleRange, units) : null;
  const myPos: number[] | null = role === "hider" ? r?.hider_pos : role === "seeker" ? r?.positions?.[me.team] : null;
  const mapPreview = useMemo(() => {
    if (!preview) return null;
    const shape = preview.live && preview.miss ? null : (geomSpan(preview.shape) > 0.6 ? null : preview.shape);
    return { live: preview.live, miss: preview.miss, missLive: preview.missLive, shape, point: preview.point, start: preview.start };
  }, [preview]);
  const rings = useMemo(() => {
    const out: { center: number[]; radius: number }[] = [];
    for (const a of r?.asks || []) {
      if (a.status === "open" && a.category === "radar" && a.distance_m) out.push({ center: a.pos, radius: a.distance_m });
    }
    if (liveRing) out.push(liveRing);
    return out;
  }, [r?.asks, liveRing]);

  // live GPS
  const [sharing, setSharing] = useState(false);
  const lastSent = useRef(0);
  useEffect(() => {
    if (!sharing || !("geolocation" in navigator)) return;
    let lock: any = null;
    (navigator as any).wakeLock?.request?.("screen").then((l: any) => (lock = l)).catch(() => {});
    const id = navigator.geolocation.watchPosition((p) => {
      if (Date.now() - lastSent.current < 10000) return;
      lastSent.current = Date.now();
      send({ type: "set_position", lon: p.coords.longitude, lat: p.coords.latitude }).catch(() => {});
    }, (e) => toast.error(`GPS: ${e.message}`), { enableHighAccuracy: true, maximumAge: 5000 });
    return () => { navigator.geolocation.clearWatch(id); lock?.release?.(); };
  }, [sharing]);

  const regionKeys = Object.keys(r?.regions || {});
  const carveKey = role === "seeker" ? r?.my_carve_key : carveView && regionKeys.includes(carveView) ? carveView : regionKeys[0];
  const region = carveKey ? r?.regions?.[carveKey] : null;
  // A shrinking map gets a moment: the chip pulses and shows how much the last answer cut.
  const lastArea = useRef<{ key: string; area: number } | null>(null);
  const [shrink, setShrink] = useState<{ pct: number; at: number } | null>(null);
  useEffect(() => {
    const area = region?.area_km2;
    if (area == null || !carveKey) return;
    const prev = lastArea.current;
    lastArea.current = { key: carveKey, area };
    if (!prev || prev.key !== carveKey || area >= prev.area * (1 - SHRINK_MIN)) return;
    setShrink({ pct: Math.round((1 - area / prev.area) * 100), at: Date.now() });
    const t = window.setTimeout(() => setShrink(null), SHRINK_SHOW_MS);
    return () => clearTimeout(t);
  }, [region?.area_km2, carveKey]);
  const alive = useMemo(() => (region && !view.free_anchor ? new Set<string>(region.stations) : null), [region?.stations?.join(","), view.free_anchor]);
  const markers = useMemo(() => {
    if (!r) return [];
    const out: any[] = [];
    for (const [t, pos] of Object.entries(r.positions || {})) out.push({ id: `t-${t}`, pos, team: teamOf(view, t), me: me?.team === t });
    if (role === "hider" && r.hider_pos) out.push({ id: "hider", pos: r.hider_spot || r.hider_pos, team: teamOf(view, r.hider), me: me?.team === r.hider, label: "Hider" });
    else if (r.state === "over" && r.hider_spot) out.push({ id: "hider", pos: r.hider_spot, team: teamOf(view, r.hider), label: "Hider here" });
    return out;
  }, [JSON.stringify(r?.positions), r?.hider_pos?.[0], r?.hider_pos?.[1], r?.hider_spot?.[0], role]);
  const commitStation = role === "hider" || r?.state === "over" ? r?.commit?.station ?? null : null;
  const commitPoint = role === "hider" || r?.state === "over" ? r?.commit?.point ?? null : null;
  const zone = useMemo(() => {
    if (commitPoint) return { center: commitPoint, radius: view.zone_radius };
    if (!commitStation || !mapData) return null;
    const s = mapData.stations.find((x: any) => x.id === commitStation);
    return s ? { center: [s.lon, s.lat], radius: view.zone_radius } : null;
  }, [commitPoint, commitStation, mapData, view.zone_radius]);

  const openAsks = (r?.asks || []).filter((a: any) => a.status === "open");
  const narrow = typeof window !== "undefined" && matchMedia(`(max-width: ${NARROW_PX}px)`).matches;
  const mapPad = narrow
    ? { top: 16, left: 12, right: 12,
        bottom: !panel ? 72 : sheetLow ? Math.min(sheetH || LOW_SHEET_PX, LOW_SHEET_PX) + 16 : (sheetH || Math.round(window.innerHeight * OPEN_SHEET_SHARE)) + 16 }
    : panel
      ? { top: 20, bottom: 56, left: 448, right: 68 }
      : { top: 20, bottom: 56, left: 16, right: 68 };
  const padRef = useRef(mapPad);
  padRef.current = mapPad;
  const focusOn = (f: any) => setFocus({ maxZoom: 15, ...f, pad: f.pad || padRef.current, rev: Date.now() });
  useEffect(() => {
    setPreview(null); setPickedGuide(null);
    dispatch({ type: "seatChanged", role, seeking: r?.state === "seeking" });
  }, [me?.id, role, r?.state]);
  useEffect(() => {
    if (role === "hider" && r?.move_until) dispatch({ type: "moveStarted", freeAnchor: !!view.free_anchor, narrow });
  }, [role, r?.move_until]);
  useEffect(() => {
    const a = role === "hider" ? openAsks[0] : null;
    if (!a) return;
    setFocus({ rev: Date.now(), center: a.pos, radius: a.distance_m || 2500, maxZoom: 14, pad: padRef.current });
  }, [role, openAsks[0]?.id]);
  const pendingDraws = role === "hider" ? Object.entries(r?.hands || {}).flatMap(([k, h]: any) => h.pending.map((p: any) => ({ ...p, hand: k }))) : [];
  const activeCurses = (r?.curses || []).filter((c: any) => ["active", "proof"].includes(c.status));

  // ---------- previews
  const previewSeq = useRef(0);
  async function runPreview(qid: string, pos: number[], extra: any = {}, opts: { focus?: boolean; radius?: number } = {}) {
    const seq = ++previewSeq.current;
    try {
      const { answer, ...rest } = extra || {};
      const res = await api(`/api/lobbies/${view.id}/preview`, { token: session.token, view_as: view.me?.id, qid, pos, extra: rest });
      if (seq !== previewSeq.current) return;     // a later preview (another tile, a hover) won
      const sides = splitSides(res.outcomes, answer);
      setPreview({ ...res, ...sides, sel: 0, point: pos, start: rest.start || null, askId: rest.before_ask || null, answered: !!answer });
      if (opts.focus === false) return;
      // Frame what is still in play plus where you'd ask from, so both sides of the split are on screen.
      const whole = boxAround(region?.geojson, [pos, rest.start]);
      if (whole && geomSpan(whole) < 0.8) setFocus({ rev: Date.now(), geom: whole, maxZoom: 14, pad: padRef.current });
      else if (res.shape && geomSpan(res.shape) < 0.6) setFocus({ rev: Date.now(), geom: res.shape, center: pos, maxZoom: 14, pad: padRef.current });
      else setFocus({ rev: Date.now(), center: pos, radius: opts.radius || 4000, maxZoom: 13, pad: padRef.current });
    } catch (e) { if (seq === previewSeq.current) toast.error(e); }
  }
  function showPast(a: any) {
    if (!a?.pos || a.category === "photo") return;
    if (preview?.askId === a.id) { setPreview(null); return; }
    runPreview(a.qid, a.pos, { ...(a.extra || {}), before_ask: a.id, answer: a.answer?.value }, { radius: a.distance_m ? a.distance_m * 2.4 : 6000 });
  }
  const replayAsks = useMemo(() => (r?.asks || []).filter((a: any) =>
    a.status === "answered" && a.pos && a.category !== "photo" &&
    (!carveKey || carveKey === "shared" || a.team === carveKey)
  ), [r?.asks, carveKey]);
  const replayIdx = preview?.answered ? replayAsks.findIndex((a: any) => a.id === preview.askId) : -1;
  const replayAsk = replayIdx >= 0 ? replayAsks[replayIdx] : null;
  function stepReplay(idx: number) {
    const a = replayAsks[idx];
    if (!a) return;
    runPreview(a.qid, a.pos, { ...(a.extra || {}), before_ask: a.id, answer: a.answer?.value }, { radius: a.distance_m ? a.distance_m * 2.4 : 6000 });
  }
  useEffect(() => {
    if (replayIdx < 0) return;
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement)?.closest("input,textarea,select")) return;
      if (e.key === "ArrowLeft" && replayIdx > 0) { e.preventDefault(); stepReplay(replayIdx - 1); }
      if (e.key === "ArrowRight" && replayIdx < replayAsks.length - 1) { e.preventDefault(); stepReplay(replayIdx + 1); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [replayIdx, replayAsks]);
  const previewPoints = useRef<(pts: number[][]) => void>(() => {});
  // Routes are polled rather than pushed with state: a whole route is too big to resend every second.
  const [trailData, setTrailData] = useState<{ round: number | null; teams: Record<string, { path: number[][]; m: number; s: number }> } | null>(null);
  useEffect(() => {
    if (!layers.trails || !r) { setTrailData(null); return; }
    let live = true;
    const load = () => { if (!document.hidden) api(`/api/lobbies/${view.id}/trails`, { token: session.token, view_as: view.me?.id })
      .then((d) => { if (live) setTrailData(d); }).catch(() => {}); };
    load();
    const t = window.setInterval(load, TRAIL_REFRESH_MS);
    return () => { live = false; clearInterval(t); };
  }, [layers.trails, view.id, r?.idx, r?.state, view.me?.id]);
  const trails = useMemo(() => trailData && trailData.round === r?.idx
    ? Object.entries(trailData.teams).map(([team, x]) => ({ team, color: teamOf(view, team)?.color || "#1e2a3a", path: x.path }))
    : null, [trailData, r?.idx]);
  const advise = (pos: number[], limit = 5) => api(`/api/lobbies/${view.id}/advise`, { token: session.token, view_as: view.me?.id, pos, limit });
  const thermoAims = (qid: string, start: number[]) => api(`/api/lobbies/${view.id}/thermo_aims`, { token: session.token, view_as: view.me?.id, qid, start });

  // ---------- rail
  // What you act on this turn comes first; reference panels sit below the divider.
  // Draw lives on the map's tool buttons, so it is not repeated here.
  const handCount = Object.values(r?.hands || {}).reduce((n: number, h: any) => n + (h.cards?.length || 0), 0);
  const rail: RailItem[] = [], railRef: RailItem[] = [];
  if (role === "seeker") rail.push(["ask", "Ask", Icon.ask, openAsks.length]);
  if (role === "hider") rail.push(["answer", "Answer", Icon.answer, openAsks.length], ["cards", "Cards", Icon.cards, pendingDraws.length || handCount]);
  rail.push(["team", role === "hider" ? "Hide" : "Team", Icon.team], ["curses", "Curses", Icon.curses, activeCurses.length]);
  if (r) railRef.push(["cork", "Board", Icon.board]);
  railRef.push(["times", "Times", Icon.times], ["log", "Journal", Icon.log]);
  if (view.rounds.length) railRef.push(["results", "Results", Icon.results]);
  const panelTitle = (k: string | null) => [...rail, ...railRef].find((x) => x[0] === k)?.[1] ?? PANEL_TITLES[k ?? ""] ?? "";
  // Switching seats in the sandbox swaps the role-specific drawer for its counterpart.
  useEffect(() => {
    if (role === "seeker" && (panel === "answer" || panel === "cards")) openPanel("ask");
    if (role === "hider" && panel === "ask") openPanel("answer");
  }, [role]);

  useEffect(() => {
    if (view.phase !== "finished") return;
    const k = `hs-final-${view.id}`;
    try { if (sessionStorage.getItem(k)) return; sessionStorage.setItem(k, "1"); } catch { /* private mode */ }
    dispatch({ type: "showOverlay", overlay: "results" });
  }, [view.phase]);

  const hiderTeam = r ? teamOf(view, r.hider) : null;
  // The race is over for everyone once someone finds the hider: the rest regroup at the hider's spot.
  const regroup = r?.state === "over" && r.hider_spot && role === "seeker" ? r.hider_spot : null;
  const regroupM = regroup && myPos ? haversine(myPos, regroup) : null;
  const regrouped = regroupM !== null && regroupM <= REGROUP_ARRIVED_M;
  useEffect(() => {
    if (regroup) setFocus({ rev: Date.now(), center: regroup, radius: 1200, maxZoom: 15, pad: padRef.current });
  }, [regroup?.[0], regroup?.[1]]);
  const banner = !r ? null : view.phase === "finished" ? ["calm", "Journey's end"] : r.state === "hiding" ? ["calm", `Hiding period · ${dur(r.hide_end_t - now)}`]
    : r.paused ? ["", `Paused · ${r.paused}`] : r.endgame && r.state !== "over" ? ["", "End game"]
    : regroup && !regrouped ? ["", `Head to the hider${regroupM !== null ? ` · ${fmtDist(regroupM, units)} away` : ""}`]
    : r.state === "over" ? ["calm", `Next departure in ${dur((view.next_round_t ?? now) - now)}`] : null;
  const myClock = r?.clock?.[me?.team] || (role === "hider" ? Object.values(r?.clock || {})[0] : null);

  const closeOverlay = () => dispatch({ type: "closeOverlay" });
  // Escape closes the topmost layer; an open dialog handles its own.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !document.querySelector(".modal-back")) dispatch({ type: "escape" });
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const overlayLegend = (layers.weather && !!wxGrid) || (layers.density && !!densityData);

  return (
    <div className={`play ${panel ? "drawer-open" : ""} ${panel && sheetLow ? "sheet-low" : ""}`}
         style={{ "--sheet-h": `${sheetH}px` } as CSSProperties}>
      {mapData && (
        <MapView mapData={mapData} region={region?.geojson} alive={alive} zone={zone} commitStation={commitStation}
                 markers={markers} thermoStart={r?.thermo_start || null} tool={tool} drawColor={drawColor || "#b02e4a"}
                 notes={r?.notes || NO_NOTES} layers={layers} units={units} basemap={basemap} boundaries={boundaries}
                 regionRev={region?.rev || ""} circleRadius={circleRadius} rings={rings} trails={trails} heading={heading}
                 guides={mapGuides} focus={focus} fitPad={mapPad} placeFocus={guide?.poi || null}
                 preview={mapPreview} aim={tool === "thermo-aim" ? heading : null} weather={wxLayer}
                 density={layers.density ? densityData : null} onHoverPos={setHoverPos}
                 overlayOpacity={overlayOpacity} onDensityHover={setHoverTract} legendSlot={legendSlot}
                 aimSpots={tool === "thermo-aim" ? aimSpots : null}
                 onAim={(end) => dispatch({ type: "aim", end })}
                 onBackground={() => dispatch({ type: "dismissMenus" })}
                 onPick={(ll) => {
                   if (tool === "anchor") run({ type: "commit_station", point: ll }, "Zone centre committed").catch(() => {});
                   else run({ type: "set_position", lon: ll[0], lat: ll[1] }).catch(() => {});
                   setTool(null);
                 }}
                 onStation={(id) => { run({ type: "commit_station", station: id }, "Station committed").catch(() => {}); setTool(null); }}
                 onDraw={(f) => { if (pendingNoteLabel && f.geometry.type === "Point") f.properties.label = pendingNoteLabel; run({ type: "annotate", op: "add", feature: f }).catch(() => {}); }}
                 onErase={(id) => run({ type: "annotate", op: "remove", id }).catch(() => {})}
                 onPreviewPoints={(pts) => previewPoints.current(pts)} onExitTool={exitTool} />
      )}

      <nav className="rail" aria-label="Categories">
        <div className="rail-brand" title="Hide X Hunt (fan companion)"><AppMark size={44} /></div>
        {[...rail, null, ...railRef].map((item) => item === null ? <span key="sep" className="rail-sep" aria-hidden="true" /> : (([k, label, icon, n]) => (
          <button key={k} className={`rail-btn ${(isOverlay(k) ? overlay === k : panel === k) ? "on" : ""}`}
                  onClick={() => dispatch(isOverlay(k) ? { type: "toggleOverlay", overlay: k } : { type: "togglePanel", panel: k })}
                  aria-pressed={isOverlay(k) ? overlay === k : panel === k}>
            <span className="ri">{icon}</span><span className="rl">{label}</span>{n ? <span className="rail-count">{n}</span> : null}
          </button>))(item))}
      </nav>

      <header className="hud">
        <span className="hud-round" title={r ? `Round ${r.idx + 1} of ${view.order.length} · ${hiderTeam?.name} hiding` : undefined}>
          {r ? <>R{r.idx + 1}/{view.order.length} <LineBadge team={hiderTeam} size={18} /> <b>{hiderTeam?.name}</b></> : view.name}</span>
        <span className={`role-chip ${role}`}>
          {role === "hider" ? "Hiding" : role === "seeker" ? "Seeking" : "Watching"}
          {myClock && r?.state !== "hiding" && <b>{dur(myClock.ended || myClock.paused ? myClock.elapsed_s : myClock.elapsed_s + (now - view.now))}</b>}
        </span>
        <span className="clock small-clock hide-md">{clockTime(now)}</span>
        {banner && <span className={`hud-banner ${banner[0]}`}>{banner[1]}</span>}
        <span className="grow" />
        <GameMenu view={view} role={role} run={run} dismiss={dismiss} session={session} />
        <DevMenu view={view} session={session} viewAs={viewAs} run={run} dismiss={dismiss} />
      </header>

      {panel && (
        <aside ref={setDrawerEl} className={`drawer ${role === "seeker" ? "seek" : ""} ${sheetLow ? "low" : ""}`} aria-label={panel}>
          <div className="drawer-head" onClick={(e) => { if (narrow && !(e.target as HTMLElement).closest("button")) dispatch({ type: "toggleSheet" }); }}>
            <h2>{panelTitle(panel)}</h2>
            <button className="icon-btn sheet-toggle" onClick={() => dispatch({ type: "toggleSheet" })} aria-expanded={!sheetLow}
                    aria-label={sheetLow ? "Expand panel" : "Shrink panel to see the map"}>{sheetLow ? "▲" : "▼"}</button>
            <button className="icon-btn" onClick={() => openPanel(null)} aria-label="Close">{Icon.close}</button>
          </div>
          <div className="sheet-peek" ref={setPeekEl} />
          <div className="drawer-body">
            {panel === "ask" && <AskPanel advise={advise} view={view} now={now} run={run} myPos={myPos} preview={preview} setPreview={setPreview}
                                           heading={heading} onHeading={setHeading} onGuide={setPickedGuide}
                                           onFocus={focusOn} onPast={showPast} region={region}
                                           thermoAims={thermoAims} onAimSpots={setAimSpots} peekEl={peekEl} onSheetLow={setSheetLow}
                                          runPreview={runPreview} setTool={setTool} tool={tool} previewPoints={previewPoints} onRing={setLiveRing} />}
            {panel === "answer" && role === "hider" && <AnswerPanel view={view} now={now} run={run} onPast={showPast} pastId={preview?.askId} />}
            {panel === "cards" && role === "hider" && <CardsPanel view={view} run={runCards} onPlay={setPlaying} />}
            {panel === "team" && <TeamPanel view={view} now={now} role={role} run={run} myPos={myPos} sharing={sharing} setSharing={setSharing}
                                            tool={tool} pickTool={pickTool} mapData={mapData} regionKeys={regionKeys} carveKey={carveKey} setCarveView={setCarveView} region={region} />}
            {panel === "draw" && <DrawPanel view={view} role={role} tool={tool} pickTool={pickTool} color={drawColor} setColor={setDrawColor}
                                            label={pendingNoteLabel} setLabel={setPendingNoteLabel} run={run} layers={layers} setLayers={setLayers}
                                            units={units} circleRange={circleRange} setCircleRange={setCircleRange} />}
            {panel === "curses" && <CursesPanel view={view} now={now} role={role} run={run} />}
            {panel === "log" && <Journal view={view} />}
          </div>
        </aside>
      )}

      <div className="map-tools">
        <LocateMenu myPos={myPos} zone={zone} mapData={mapData} dismiss={dismiss} onFocus={focusOn} />
        <button className={`tool-fab ${panel === "draw" ? "on" : ""}`} aria-label="Drawing tools" onClick={() => dispatch({ type: "togglePanel", panel: "draw" })}>{Icon.draw}<span className="fab-l">Draw</span></button>
        <LayerMenu layers={layers} setLayers={setLayers} basemap={basemap} setBasemap={(b: Basemap) => { setBasemap(b); saveBasemap(b); }}
                   wxMetric={wxMetric} setWxMetric={setWxMetric}
                   sets={Object.keys(mapData?.admin_meta || {})} meta={mapData?.admin_meta || {}} shown={shownSets} setShown={setBsets} real={mapData && !mapData.land} dismiss={dismiss} />
      </div>

      {role === "hider" && panel !== "cards" && r?.state !== "over" && (
        <HandDock cards={allCards(r?.hands)} onOpen={() => openPanel("cards")} />
      )}
      {(overlayLegend || layers.elevation || layers.places || !!guide?.poi) && (
        <div className={`legend-stack ${layers.places || guide?.poi ? "wide" : ""}`}>
          <div ref={setLegendSlot} className="legend-slot" />
          {layers.weather && wxGrid && (
            <WeatherLegend grid={wxGrid} metric={wxMetric} setMetric={setWxMetric} units={units} onClose={() => setLayers({ ...layers, weather: false })} />
          )}
          {layers.density && densityData && (
            <DensityLegend data={densityData} onClose={() => setLayers({ ...layers, density: false })} />
          )}
          {overlayLegend && <label className="legend-opacity small">Overlay
            <input type="range" min={0.2} max={1} step={0.05} value={overlayOpacity} aria-label="Overlay opacity"
                   onChange={(e) => setOverlayOpacity(Number(e.target.value))} />
            <span className="mono">{Math.round(overlayOpacity * 100)}%</span>
          </label>}
        </div>
      )}
      {region && (
        <div className={`zones-chip ${shrink ? "shrunk" : ""}`} key={shrink?.at ?? "chip"}>
          {shrink && <span className="zone-cut" aria-live="polite">-{shrink.pct}%</span>}
          <span>
            {role !== "seeker" && regionKeys.length === 1 && (
              <b>{carveKey === "shared" ? "Seekers' map" : `${teamOf(view, carveKey)?.name || carveKey}'s map`} · </b>
            )}
            {view.free_anchor ? "" : `${region.stations.length} zones left · `}{region.area_km2} km² possible
          </span>
          {region.geojson && <button className="chip ghost" onClick={() => focusOn({ geom: region.geojson, maxZoom: 14 })}>Show</button>}
          {regionKeys.length > 1 && (
            <span className="hud-maps">
              {regionKeys.map((k: string) => (
                <button key={k} className={`chip ${k === carveKey ? "on" : ""}`}
                        onClick={() => { setCarveView(k); setPreview(null); }}>
                  {k === "shared" ? "Shared" : teamOf(view, k)?.name || k}
                </button>
              ))}
            </span>
          )}
          {!layers.hatch && <button className="chip ghost" onClick={() => setLayers({ ...layers, hatch: true })}>Hatching off · show</button>}
          {replayAsks.length > 0 && replayIdx < 0 && (
            <button className="chip ghost" onClick={() => stepReplay(0)}>Replay ({replayAsks.length})</button>
          )}
          {preview?.liveLabel && <> · <i className="swatch-dot live" /> {preview.answered ? "stayed" : preview.liveLabel} <i className="swatch-dot miss" /> {preview.answered ? "ruled out" : preview.missLabel}</>}
          {replayAsk && (
            <div className="replay-bar">
              <button className="chip" disabled={replayIdx <= 0} onClick={() => stepReplay(replayIdx - 1)}>Prev</button>
              <input type="range" min={0} max={Math.max(0, replayAsks.length - 1)} value={replayIdx}
                     aria-label="Replay step" onChange={(e) => stepReplay(Number(e.target.value))} />
              <button className="chip" disabled={replayIdx >= replayAsks.length - 1} onClick={() => stepReplay(replayIdx + 1)}>Next</button>
              <span className="small"><b>{replayIdx + 1}/{replayAsks.length}</b> · {teamOf(view, replayAsk.team)?.name}: {replayAsk.prompt} <b>({replayAsk.answer?.label})</b></span>
            </div>
          )}
          {preview && <button className="chip ghost" onClick={() => { setPreview(null); if (tool === "thermo-aim") exitTool(); }}>{replayAsk ? "Exit replay" : "Clear preview"}</button>}
        </div>
      )}
      {tool && !ONE_SHOT_TOOLS.includes(tool) && !DRAW_HINT_TOOLS.includes(tool) && (
        <div className="tool-chip">{TOOL_HINT[tool]} <button className="chip" onClick={exitTool}>Done</button></div>
      )}
      {tool && ONE_SHOT_TOOLS.includes(tool) && <div className="tool-chip">{TOOL_HINT[tool]} <button className="chip" onClick={exitTool}>Cancel</button></div>}

      <Suspense fallback={null}>
        {overlay === "times" && <div className="fullpage"><Timetables mapId={view.settings.map_id} onClose={closeOverlay} /></div>}
        {overlay === "cork" && <Corkboard view={view} role={role} mapData={mapData} region={region} now={now} onClose={closeOverlay}
                                onShowAsk={(a: any) => { closeOverlay(); if (preview?.askId !== a.id) showPast(a); }}
                                onShowNote={(c: number[]) => { closeOverlay(); focusOn({ center: c, radius: 700, maxZoom: 16 }); }} />}
      </Suspense>
      {overlay === "results" && <ShowBoard sub="leaderboard" onClose={closeOverlay}><Leaderboard view={view} /></ShowBoard>}
      {overlay === "intro" && r && <ShowBoard sub="new round" onClose={closeOverlay}><RoundIntro view={view} role={role} /></ShowBoard>}
      {pendingDraws.length > 0 && <KeepDialog draw={pendingDraws[0]} hand={r.hands[pendingDraws[0].hand]} run={run} />}
      {playing && <PlayDialog view={view} card={playing.card} hand={playing.hand} run={runCards} onClose={() => setPlaying(null)} />}
      {reveal && <DrawReveal title={reveal.title} cards={reveal.cards} onDone={() => setReveal(null)} />}
      <StampLayer stamps={stamps} />
      {toast.node}
    </div>
  );
}

/** Ramp ticks drop the AQI category words; the readout below still carries them. */
const tickLabel = (metric: string, v: number, units: string) => fmtWeather(metric, v, units).replace(/ \(.*\)$/, "");

function RampBar({ background, share, ticks }: { background: string; share: number | null; ticks: string[] }) {
  return (
    <div className="wx-scale">
      <div className="wx-ramp" style={{ background }} aria-hidden="true">
        {share !== null && <span className="wx-caret" style={{ left: `${Math.min(Math.max(share, 0), 1) * 100}%` }} />}
      </div>
      <div className="wx-ticks small">{ticks.map((t, i) => <span key={i}>{t}</span>)}</div>
    </div>
  );
}

function WeatherLegend({ grid, metric, setMetric, units, onClose }: { grid: WeatherGrid; metric: string; setMetric: (m: string) => void; units: string; onClose: () => void }) {
  const hoverPos = useHover((h) => h.pos);
  const chipRow = useRef<HTMLDivElement>(null);
  useEffect(() => {
    // On phones the chips scroll sideways; keep the picked metric in view.
    // The legend can mount hidden behind a drawer, so re-run once the row has a size.
    const row = chipRow.current;
    if (!row) return;
    const reveal = () => {
      const on = row.querySelector<HTMLElement>(".chip.on");
      if (on && row.scrollWidth > row.clientWidth) row.scrollLeft = on.offsetLeft - row.offsetLeft - 8;
    };
    reveal();
    const watch = new ResizeObserver(reveal);
    watch.observe(row);
    return () => watch.disconnect();
  }, [metric]);
  const vals = grid.values[metric];
  const [lo, hi] = vals ? valueRange(vals) : [0, 0];
  const m = grid.metrics[metric];
  const at = hoverPos ? valueAt(grid, metric, hoverPos[0], hoverPos[1]) : null;
  const flat = lo === hi;
  return (
    <div className="wx-legend" role="group" aria-label="Weather gradient">
      <div className="row"><b className="grow">{metric === "aqi" ? "Air quality (US AQI)" : "Live weather"}</b><button className="icon-btn" onClick={onClose} aria-label="Hide weather">{Icon.close}</button></div>
      <div className="btn-grid wx-metrics" ref={chipRow}>{Object.entries(grid.metrics).map(([k, x]) => (
        <button key={k} className={`chip ${k === metric ? "on" : ""}`} onClick={() => setMetric(k)}>{x.label}</button>))}</div>
      {vals && <>
        <RampBar background={rampCss(metric)} share={at !== null && !flat ? (at - lo) / (hi - lo) : null}
                 ticks={[lo, (lo + hi) / 2, hi].map((v) => tickLabel(metric, v, units))} />
        <div className="row small"><span className="grow muted">{m?.less}</span><span className="muted">{m?.more}</span></div>
        <div className="wx-readout small">{at !== null ? <><b>Here:</b> {fmtWeather(metric, at, units)}</> : <span className="muted">{POINT_VERB} the map for a reading</span>}</div>
        <div className="small muted wx-note">{flat ? "Flat right now: every spot reads the same, so this question splits nothing." : "Contour lines mark equal bands. Ask where bands pack closest to cut the most."} Reading {grid.t} UTC.</div>
      </>}
    </div>
  );
}

function DensityLegend({ data, onClose }: { data: Record<string, number>; onClose: () => void }) {
  const at = useHover((h) => h.tract);
  const [hi, mid] = useMemo(() => {
    const vals = Object.values(data).sort((a, b) => a - b);
    return [vals[vals.length - 1] ?? 0, vals[Math.floor(vals.length / 2)] ?? 0];
  }, [data]);
  const fmt = (v: number) => Math.round(v).toLocaleString();
  return (
    <div className="wx-legend" role="group" aria-label="Population density">
      <div className="row"><b className="grow">Population density</b><button className="icon-btn" onClick={onClose} aria-label="Hide density">{Icon.close}</button></div>
      <RampBar background={DENSITY_RAMP_CSS} share={at ? densityShare(at.value, hi) : null}
               ticks={["0", `${fmt(mid)} median`, `${fmt(hi)} /km²`]} />
      <div className="wx-readout small">{at ? <><b>{at.name}:</b> {fmt(at.value)} people/km²</> : <span className="muted">{POINT_VERB} a tract for its density</span>}</div>
      <div className="small muted wx-note">2020 Census tracts, log scale. Same data as Measuring, Crowded.</div>
    </div>
  );
}

const OVERLAY_KEYS = ["times", "results", "cork"] as const;
const WEATHER_REFRESH_MS = 10 * 60_000;
const POINT_VERB = typeof matchMedia !== "undefined" && matchMedia("(hover: none)").matches ? "Tap" : "Hover";
const REGROUP_ARRIVED_M = 150;    // GPS noise; inside this the losers have reached the hider
const DRAW_WATCH_MS = 10_000;
const TRAIL_REFRESH_MS = 15_000;
const PANEL_TITLES: Record<string, string> = { draw: "Draw" };
type RailItem = [string, string, JSX.Element, number?];
const SHRINK_MIN = 0.01;          // under 1% is carve noise, not news
const SHRINK_SHOW_MS = 2400;
const isOverlay = (k: string): k is (typeof OVERLAY_KEYS)[number] => (OVERLAY_KEYS as readonly string[]).includes(k);
const INTRO_MS = 7000;

// One tap does the job and the tool switches itself off; the chip offers Cancel instead of Done.
const ONE_SHOT_TOOLS = ["position", "station", "anchor", "preview-point", "preview-thermo"];
// MapView's draw hint shows the measurement and the Finish/Done buttons for these.
const DRAW_HINT_TOOLS = ["line", "area", "measure", "circle", "free"];

const TOOL_HINT: Record<string, string> = {
  position: "Tap the map where you are", station: "Tap a station to commit it", anchor: "Tap where your zone is centred", pin: "Tap to drop a pin",
  circle: "Tap the centre, then tap the edge", free: "Drag to sketch", erase: "Tap a drawing to remove it",
  "preview-point": "Tap where you'd ask from", "preview-thermo": "Tap the start, then the end of the trip",
  "thermo-aim": "Drag the handle, or tap a dot or anywhere on the map. The dashed line is the cut.",
};
