import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { LineBadge } from "../common";
import { Icon, qGlyph } from "../icons";
import { CATEGORY_LABEL, CAT_COLOR, bearingDeg, destination, dur, fmtDist, haversine, teamOf } from "../util";
import { CATS, HEADS, ADVISOR_ROWS, NARROW_PX, RERANK_MOVE_M, RANK_DELAY_MS, HOVER_DELAY_MS, compassName, pct, splitClass, rulesOut, capitalize, boxAround, guideOf, rangeMetres, PastList } from "./shared";

export function AskPanel({ view, now, run, myPos, preview, setPreview, runPreview, setTool, tool, previewPoints, advise, onRing, heading, onHeading, onGuide, onFocus, onPast,
                    region, thermoAims, onAimSpots, peekEl, onSheetLow }: any) {
  const r = view.round;
  const me = view.me;
  const [cat, setCat] = useState<string>("radar");
  const [qid, setQid] = useState<string | null>(null);
  const [custom, setCustom] = useState(view.settings.units === "us" ? "2mi" : "3km");
  const cats = CATS.filter((c) => view.catalog.some((q: any) => q.category === c));
  const qs = view.catalog.filter((q: any) => q.category === cat);
  const q = view.catalog.find((x: any) => x.id === qid);
  const open = r.asks.filter((a: any) => a.status === "open");
  const done = r.asks.filter((a: any) => a.status !== "open").slice().reverse();
  const blockedWhy = r.state !== "seeking" ? "Seeking hasn't started" : r.clock[me.team]?.ended ? "Your hunt is over"
    : r.paused ? `Paused (${r.paused})` : r.blocked ? `Blocked by ${r.blocked}` : r.lock_open ? "Waiting for an answer" : !myPos ? "Drop your position first" : null;
  const times = q ? r.asked?.[q.id] || 0 : 0;
  // one answer keeps the whole map, so that answer is certain and asking rules nothing out
  const noSplit = !!q && preview?.qid === q.id && !preview.askId && preview.outcomes?.length > 0
    && preview.outcomes.some((o: any) => o.area_km2 >= preview.base.area_km2 * 0.999);
  const thermoMoved = r.thermo_start && myPos ? haversine(r.thermo_start, myPos) : null;
  const extra = q?.id === "radar.custom" ? { distance: custom } : {};
  const extraFor = (x: any) => x?.id === "radar.custom" ? { distance: custom } : {};
  const qRef = useRef<string | null>(null);
  const suggest = !!view.settings.advisor;
  qRef.current = qid;

  // Every question scored from where you stand, refreshed as you move or the map shrinks: the tiles
  // show it, so finding a good question takes no taps.
  const [rank, setRank] = useState<any>(null);
  const ranked = useRef<{ pos: number[]; rev: string } | null>(null);
  useEffect(() => {
    if (!suggest || !myPos || r.state !== "seeking") { setRank(null); ranked.current = null; return; }
    const last = ranked.current;
    if (last && last.rev === region?.rev && haversine(last.pos, myPos) < RERANK_MOVE_M) return;
    let live = true;
    const t = window.setTimeout(() => advise(myPos, 300).then((res: any) => {
      if (!live) return;
      ranked.current = { pos: myPos, rev: region?.rev };
      setRank(res);
    }).catch(() => {}), RANK_DELAY_MS);
    return () => { live = false; clearTimeout(t); };
  }, [myPos?.[0], myPos?.[1], region?.rev, r.state, suggest]);
  const scoreOf = useMemo(() => Object.fromEntries((rank?.best || []).map((row: any) => [row.qid, row])), [rank]);

  // Thermometer: where each heading or ride would end, and how evenly it would split the map.
  const [aims, setAims] = useState<any>(null);
  const showAims = (x: any, start: number[]) => {
    if (!suggest) return;
    thermoAims(x.id, start).then((res: any) => {
      if (qRef.current !== x.id) return;
      setAims(res);
      onAimSpots([...res.headings.map((h: any) => ({ ...h, label: `${compassName(h.bearing)} · ${pct(h.hotter)} hotter` })),
                  ...res.rides.map((h: any) => ({ ...h, ride: true, label: `${h.name} (${h.line}) · ${pct(h.hotter)} hotter` }))]);
      if (res.best) {
        onHeading({ start, end: res.best.end, radius: x.distance, rev: Date.now() });
        onFocus({ geom: boxAround(region?.geojson, [start, res.best.end]) });
      }
    }).catch(() => {});
  };
  useEffect(() => () => onAimSpots(null), []);

  // Hovering a tile (mouse only) previews it without picking it; leaving puts the picked one back.
  const hoverable = typeof window !== "undefined" && window.matchMedia?.("(hover: hover)").matches;
  const hover = useRef<{ timer?: number; shown?: boolean }>({});
  function hoverIn(x: any) {
    if (!hoverable || !myPos || x.id === qid || ["thermometer", "photo"].includes(x.category)) return;
    clearTimeout(hover.current.timer);
    hover.current.timer = window.setTimeout(() => { hover.current.shown = true; runPreview(x.id, myPos, extraFor(x), { focus: false }); }, HOVER_DELAY_MS);
  }
  function hoverOut() {
    clearTimeout(hover.current.timer);
    if (!hover.current.shown) return;
    hover.current.shown = false;
    if (!q) setPreview(null);
    else if (q.category === "thermometer" && heading?.end) runPreview(q.id, heading.end, { start: heading.start }, { focus: false });
    else if (myPos && q.category !== "photo") runPreview(q.id, myPos, extra, { focus: false });
    else setPreview(null);
  }

  previewPoints.current = (pts: number[][]) => {
    if (!q) return;
    if (q.category === "thermometer") runPreview(q.id, pts[1], { start: pts[0] });
    else runPreview(q.id, pts[0], extra);
    setTool(null);
  };
  function place(x: any) {
    const extra = x?.id === "radar.custom" ? { distance: custom } : {};
    onGuide(x ? guideOf(x) : null);
    hover.current.shown = false;
    setAims(null);
    onAimSpots(null);
    if (!x) { if (tool === "thermo-aim") setTool(null); onHeading(null); return; }
    if (x.category === "thermometer") {
      const start = r.thermo_start || myPos;
      if (!start || !x.distance) { setTool("preview-point"); return; }
      const bearing = heading?.end ? bearingDeg(start, heading.end) : 0;
      const end = destination(start, bearing, x.distance);
      onHeading({ start, end, radius: x.distance, rev: Date.now() });
      setTool("thermo-aim");
      onFocus({ geom: boxAround(region?.geojson, [start, end]) });
      showAims(x, start);
      return;
    }
    if (tool === "thermo-aim") setTool(null);
    onHeading(null);
    if (x.category === "photo") return;
    if (!myPos) { setTool("preview-point"); return; }
    runPreview(x.id, myPos, extra);
  }
  function aim(bearing: number) {
    const start = r.thermo_start || myPos;
    if (!q?.distance || !start) return;
    aimAt(destination(start, bearing, q.distance));
  }
  function aimAt(end: number[]) {
    const start = r.thermo_start || myPos;
    if (!q?.distance || !start) return;
    onHeading({ start, end, radius: q.distance, rev: Date.now() });
    onGuide(guideOf(q));
    setTool("thermo-aim");
  }
  function previewHere() {
    if (!q) return;
    if (q.category === "thermometer") { place(q); return; }
    if (!myPos) { setTool("preview-point"); return; }
    runPreview(q.id, myPos, extra);
  }
  async function sendAsk() {
    if (q.category === "thermometer" && heading?.start && heading?.end) {
      const stand = destination(heading.start, bearingDeg(heading.start, heading.end), haversine(heading.start, heading.end) + 15);
      if (!r.thermo_start) await run({ type: "thermo_start", pos: heading.start });
      await run({ type: "set_position", lon: stand[0], lat: stand[1] });
      await run({ type: "ask", qid: q.id, pos: stand }, "Question sent. Your position is now the end of the arrow.");
    } else {
      await run({ type: "ask", qid: q.id, ...(myPos ? { pos: myPos } : {}), ...(q.id === "radar.custom" ? { distance: custom } : {}) }, "Question sent");
    }
    setPreview(null);
    onHeading(null);
    if (tool === "thermo-aim") setTool(null);
  }
  const short = (x: any) => x.tile
    ? x.tile
    : capitalize(x.label.replace(/s within .*/, "s").replace(/\s*\(.*\)/, "").replace("Commercial ", "").replace("Foreign ", "").replace("Station name length", "Name length").replace(/^Same /, "").split(" ").slice(0, 3).join(" "));

  useEffect(() => {
    if (!q || q.category !== "radar" || !myPos) { onRing?.(null); return; }
    const meters = q.id === "radar.custom" ? rangeMetres(custom, view.settings.units) : q.distance;
    if (!meters) { onRing?.(null); return; }
    onRing?.({ center: myPos, radius: meters });
    const t = setTimeout(() => runPreview(q.id, myPos, q.id === "radar.custom" ? { distance: custom } : {}), 400);
    return () => clearTimeout(t);
  }, [q?.id, custom, myPos?.[0], myPos?.[1]]);
  useEffect(() => () => onRing?.(null), []);
  useEffect(() => {
    if (!q || q.category !== "thermometer" || !heading?.start || !heading?.end) return;
    const t = window.setTimeout(() => runPreview(q.id, heading.end, { start: heading.start }, { focus: false }), 280);
    return () => clearTimeout(t);
  }, [q?.id, heading?.start?.[0], heading?.start?.[1], heading?.end?.[0], heading?.end?.[1]]);
  useEffect(() => {
    if (q?.category === "thermometer" && r.thermo_start) showAims(q, r.thermo_start);
  }, [r.thermo_start?.[0], r.thermo_start?.[1], region?.rev]);
  const aimOn = (end: number[]) => !!heading?.end && haversine(heading.end, end) < 5;

  return (
    <>
      {open.map((a: any) => (
        <div key={a.id} className={`qcard ${now > a.deadline ? "overdue" : ""}`}>
          <div className="row"><LineBadge team={teamOf(view, a.team)} size={16} /><span className="formno">{CATEGORY_LABEL[a.category]}</span><span className="grow" />
            <span className={`clock small-clock ${now > a.deadline ? "over" : ""}`}><span className="lbl">{now > a.deadline ? "Overdue" : "Due"}</span>{dur(Math.abs(a.deadline - now))}</span></div>
          <div className="prompt">{a.prompt}</div>
        </div>
      ))}

      {suggest && <Advisor myPos={myPos} res={rank} units={view.settings.units}
               onPick={(row: any) => { const x = view.catalog.find((q: any) => q.id === row.qid); setCat(row.category); setQid(row.qid); setPreview(null); if (x) place(x);
                 if (x && x.category !== "photo" && matchMedia(`(max-width: ${NARROW_PX}px)`).matches) onSheetLow(true); }} />}

      <div className="qmenu">
        <div className="qjump">{cats.map((c) => (
          <button key={c} type="button" className={cat === c ? "on" : ""} style={{ ["--cc" as any]: CAT_COLOR[c] }}
                  onClick={() => document.getElementById(`qcat-${c}`)?.scrollIntoView({ block: "nearest" })}><span>{Icon[c]}</span>{CATEGORY_LABEL[c]}</button>
        ))}</div>
        {view.settings.repeat_limit && <p className="small muted" style={{ margin: 0 }}>House rule: each question at most {view.settings.repeat_limit}× a round. Vetoed asks count.</p>}
        {!cats.includes("tentacles") && view.settings.size === "small" &&
          <p className="small muted" style={{ margin: "0 0 10px" }}>Tentacles are a medium and large game category; pick a bigger game size in the lobby to deal them.</p>}
        {cats.map((c) => {
          const any = view.catalog.find((x: any) => x.category === c);
          // grouped questions (weather, census) sit after the plain ones, under their own heading
          const list = view.catalog.filter((x: any) => x.category === c).sort((a: any, b: any) => (a.group ? 1 : 0) - (b.group ? 1 : 0));
          const cap = view.settings.repeat_limit;
          return (
            <section key={c} id={`qcat-${c}`} className={`qcat ${c}`} style={{ ["--cc" as any]: CAT_COLOR[c] }}>
              <div className="qcat-head">
                <span className="qcat-icon">{Icon[c]}</span>
                <div className="qcat-title grow">{CATEGORY_LABEL[c]}</div>
                <span className="qcat-reward">Draw {any.reward[0]} · keep {any.reward[1]}</span>
              </div>
              {c === "thermometer" && (
                <div className="suggest" style={{ marginTop: 8 }}>
                  {r.thermo_start ? <>Running from your start · moved {fmtDist(thermoMoved ?? 0, view.settings.units)}. Asking anything else cancels it.</> : <>Pick a distance, then aim on the map. The dashed line is where the map will be cut.</>}
                  <div className="row" style={{ marginTop: 6 }}><button className="chip" disabled={!myPos} onClick={() => run({ type: "thermo_start" }, "Thermometer started").catch(() => {})}>{r.thermo_start ? "Restart here" : "Start thermometer"}</button></div>
                </div>
              )}
              <div className="qtiles">
                {list.map((x: any, i: number) => {
                  const n = r.asked?.[x.id] || 0;
                  const banned = r.banned?.includes(x.id);
                  const capped = !!cap && n >= cap;
                  const head = x.group && x.group !== list[i - 1]?.group
                    ? <div key={`g-${x.group}`} className="qgroup">{x.group}</div> : null;
                  const glyph = qGlyph(x);
                  const isDist = c === "radar";
                  const sc = scoreOf[x.id];
                  const split = sc ? sc.outcomes.map((o: any) => `${o.label} ${pct(o.share)}`).join(" · ") : "";
                  return [head,
                    <button key={x.id} className={`qtile ${qid === x.id ? "on" : ""} ${n ? "asked" : ""} ${banned ? "banned" : ""} ${capped ? "capped" : ""}`}
                            disabled={capped} aria-label={capped ? `${x.prompt} (asked ${n}×, the limit)` : undefined}
                            title={split ? `${x.prompt}\n${split}` : x.prompt}
                            onMouseEnter={() => hoverIn(x)} onMouseLeave={hoverOut}
                            onClick={() => {
                              const next = qid === x.id ? null : x; setCat(c); setQid(next ? x.id : null); setPreview(null); place(next);
                              // on a phone the sheet hides the map: drop it so the split shows; the peek keeps Ask in reach
                              if (next && next.category !== "photo" && matchMedia(`(max-width: ${NARROW_PX}px)`).matches) onSheetLow(true);
                            }}>
                      {isDist ? <span className="dist">{x.distance ? x.label.replace(" mi", "").replace(" km", "") : "?"}</span> : glyph}
                      <span>{isDist ? (x.distance ? x.label.replace(/^[^ ]+ /, "") : "Custom") : c === "thermometer" ? x.label : short(x)}</span>
                      {x.reach && <small className="qmeasure">{x.label.split(" within ")[1] ?? fmtDist(x.reach, view.settings.units)}</small>}
                      {capped ? <sup>max</sup> : n ? <sup>×{n + 1}</sup> : null}
                      {sc && <i className={`qscore ${splitClass(sc.bits)}`} style={{ ["--w" as any]: pct(Math.min(1, sc.bits)) }} aria-label={`Splits ${split}`} />}
                    </button>];
                })}
              </div>
              {q && q.category === c && (
        <div className="qdetail">
          <div className="prompt">{q.prompt}</div>
          {q.id === "radar.custom" && <label className="field">Distance<input value={custom} onChange={(e) => setCustom(e.target.value)} /></label>}
          {q.category === "thermometer" && (
            <div className="suggest">
              <div className="small">{aims?.best ? <>Aimed at the most even split ({compassName(aims.best.bearing)}{aims.best.name ? `, ${aims.best.name}` : ""}). </> : null}
                Clear is hotter, red is colder, the dashed line is the cut. Drag the handle, tap a dot on the map, or pick below.</div>
              <div className="headings" style={{ marginTop: 6 }}>{HEADS.map(([name, deg]) => {
                const on = heading?.start && heading?.end && Math.abs(((bearingDeg(heading.start, heading.end) - deg + 540) % 360) - 180) < 23;
                const h = aims?.headings?.[Math.round(deg / 22.5)];
                return <button key={name} className={`chip heading-chip ${on ? "on" : ""} ${h ? splitClass(h.bits) : ""}`} disabled={!myPos && !r.thermo_start}
                               title={h ? `${pct(h.hotter)} of the map would be hotter${h.in_play ? "" : " · ends outside the play area"}` : undefined}
                               onClick={() => aim(deg)}>{name}{h && <small>{pct(h.hotter)}</small>}</button>;
              })}</div>
              {aims?.rides?.length > 0 && (
                <div className="rides">
                  <span className="eyebrow">Ride to</span>
                  {aims.rides.map((ride: any) => (
                    <button key={ride.station} className={`chip ride-chip ${aimOn(ride.end) ? "on" : ""} ${splitClass(ride.bits)}`} onClick={() => aimAt(ride.end)}
                            title={`${ride.line} · ${pct(ride.hotter)} of the map would be hotter`}>
                      {ride.name} <small>{fmtDist(ride.km * 1000, view.settings.units)} · {pct(ride.hotter)}</small>
                    </button>
                  ))}
                </div>
              )}
              {heading?.end && <button className="chip" onClick={() => run({ type: "set_position", lon: heading.end[0], lat: heading.end[1] }, "Standing at the arrow").catch(() => {})}>Stand at the end of the arrow</button>}
            </div>
          )}
          {(q.help || q.source === "weather") && <div className="small">{q.source === "weather" ? WEATHER_NOTE : q.help}</div>}
          {(times > 0 || q.warn) && <div className="small muted">{[times ? `Asked ${times}× already, costs ×${times + 1}` : "", q.warn].filter(Boolean).join(" · ")}</div>}
          {preview?.qid === q.id && preview.seeker_side && <div className="small">{preview.seeker_side}</div>}
          {q.category !== "photo" && (
            <div className="row">
              {preview?.qid !== q.id && <button onClick={previewHere}>{Icon.eye} Preview from {myPos ? "my spot" : "a point"}</button>}
              <button className="ghost" onClick={() => setTool(q.category === "thermometer" ? "preview-thermo" : "preview-point")}>
                {preview?.qid === q.id ? "Preview from another spot" : "…or tap the map"}</button>
            </div>
          )}
          {preview?.qid === q.id && !preview.askId && (
            <div className="outcomes">
              <div className="small muted">Both sides are on the map. <i className="swatch-dot live" /> {preview.liveLabel || "still possible"} · <i className="swatch-dot miss" /> {preview.missLabel || "ruled out"}. Now {preview.base.stations} zones · {preview.base.area_km2} km².</div>
              {preview.outcomes.map((o: any) => (
                <div key={o.value} className={`outcome ${o.label === preview.liveLabel ? "live" : ""} ${o.label === preview.missLabel ? "miss" : ""}`}>
                  <span className="grow">{o.label}</span><b>{o.stations}</b> zones · {o.area_km2} km²
                </div>
              ))}
            </div>
          )}
          <button className="primary" disabled={!!blockedWhy || r.banned?.includes(q.id)}
                  onClick={() => sendAsk().catch(() => {})}>
            Ask this question</button>
          {blockedWhy && <div className="small audit">{blockedWhy}</div>}
          {!blockedWhy && noSplit && <div className="small audit">From here the answer is already certain, so it rules nothing out. Move first, or pick another question.</div>}
        </div>
      )}
            </section>
          );
        })}
      </div>

      <PastList view={view} asks={done} onPast={onPast} pastId={preview?.askId} label="Answers so far" />
      {peekEl && q && createPortal(
        <div className="peek-row">
          <div className="grow">
            <b>{q.label}</b>
            <span className={`small ${blockedWhy || noSplit ? "warn-text" : ""}`}>{blockedWhy
              || (r.banned?.includes(q.id) ? "Banned by a curse"
              : noSplit ? "Rules nothing out from here"
              : preview?.qid === q.id && !preview.askId
              ? preview.outcomes.map((o: any) => `${o.label} ${o.stations}`).join(" · ") + " zones"
              : q.category === "photo" ? "Photo question" : "Previewing…")}</span>
          </div>
          <button className="ghost" onClick={() => onSheetLow(false)}>Details</button>
          <button className="primary" disabled={!!blockedWhy || r.banned?.includes(q.id)} title={blockedWhy || undefined}
                  onClick={() => sendAsk().catch(() => {})}>Ask</button>
        </div>, peekEl)}
    </>
  );
}

// Which question narrows your map most from where you stand? Ranked by expected bits; shown as the share ruled out.
export function Advisor({ myPos, res, onPick, units }: any) {
  const area = (km2: number) => units === "us" ? `${(km2 / 2.58999).toFixed(1)} mi²` : `${km2.toFixed(1)} km²`;
  return (
    <div className="advisor">
      <div className="row"><span className="eyebrow grow">Best questions from here</span>{myPos && !res && <span className="small muted">Scoring…</span>}</div>
      {!myPos && <span className="small muted">Drop your position first.</span>}
      {res && <span className="small muted">Ranked by how much of the {area(res.area_km2)} still in play the answer rules out, on average. An even yes or no rules out half. The bar on each tile below shows the same score.</span>}
      {res?.best.slice(0, ADVISOR_ROWS).map((row: any) => (
        <button key={row.qid} className="adv-row" onClick={() => onPick(row)} title={row.outcomes.map((o: any) => `${o.label}: ${area(o.area_km2)}`).join("\n")}>
          <span><b>{row.label}</b> <span className="small muted">{row.category}{row.asked ? " · asked before" : ""}{row.custom ? " · card maker" : ""}</span></span>
          <span className="adv-bits" aria-label={`rules out ${pct(rulesOut(row.outcomes))} on average`}>{pct(rulesOut(row.outcomes))}</span>
          <span className="adv-bar">{row.outcomes.map((o: any, i: number) => <i key={i} style={{ width: `${o.share * 100}%` }} />)}</span>
        </button>
      ))}
    </div>
  );
}

const WEATHER_NOTE = "Live Open-Meteo readings on a grid over the map, frozen the moment you ask. Turn on the live weather layer to see where it changes.";
