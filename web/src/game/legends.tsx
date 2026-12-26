import { useEffect, useMemo, useRef } from "react";
import { Icon } from "../icons";
import { DENSITY_RAMP_CSS, WeatherGrid, densityShare, fmtWeather, rampCss, valueAt, valueRange } from "../weatherLayer";
import { useHover } from "./hoverStore";

/** Ramp ticks drop the AQI category words; the readout below still carries them. */
const tickLabel = (metric: string, v: number, units: string) => fmtWeather(metric, v, units).replace(/ \(.*\)$/, "");
const POINT_VERB = typeof matchMedia !== "undefined" && matchMedia("(hover: none)").matches ? "Tap" : "Hover";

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

export function WeatherLegend({ grid, metric, setMetric, units, onClose }: { grid: WeatherGrid; metric: string; setMetric: (m: string) => void; units: string; onClose: () => void }) {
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

export function DensityLegend({ data, onClose }: { data: Record<string, number>; onClose: () => void }) {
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
