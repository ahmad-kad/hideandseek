import { LineBadge } from "../common";
import { CATEGORY_LABEL, bboxOf, dur, teamOf } from "../util";

export const CATS = ["matching", "measuring", "thermometer", "radar", "tentacles", "weather", "photo"];
export const DRAW_COLORS = ["#b02e4a", "#1f6f8f", "#2f6448", "#c48a1e", "#1e2a3a", "#6a4f86"];
export const KIND_LABEL: Record<string, string> = {
  question: "Question", answer: "Answer", phase: "Phase", overdue: "Due", curse: "Curse",
  round_end: "Round", game_end: "Game", info: "Note",
};

export const HEADS: [string, number][] = [["N", 0], ["NE", 45], ["E", 90], ["SE", 135], ["S", 180], ["SW", 225], ["W", 270], ["NW", 315]];
export const COMPASS16 = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"];
export const ADVISOR_ROWS = 5;
export const NARROW_PX = 760;         // the phone layout's breakpoint (see styles.css)
export const RERANK_MOVE_M = 75;      // GPS jitter and short walks barely change which questions are good
export const RANK_DELAY_MS = 600;     // wait for the position to settle before scoring every question
export const HOVER_DELAY_MS = 220;    // a pointer passing over tiles shouldn't fire a preview per tile
export const compassName = (deg: number) => COMPASS16[Math.round(deg / 22.5) % 16];
export const pct = (x: number) => `${Math.round(x * 100)}%`;
/** 1 bit is an even split; under 0.5 one answer is nearly certain and teaches little. */
export const splitClass = (bits: number) => bits >= 0.9 ? "even" : bits >= 0.5 ? "lean" : "lopsided";
/** Share of the map an answer rules out, on average: 1 - sum of squared answer shares (an even yes/no is 50%). */
export const rulesOut = (outcomes: { share: number }[]) => 1 - outcomes.reduce((s, o) => s + o.share * o.share, 0);
export const capitalize = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

/** Corners of the box holding `geom` and `pts`: a focus target that shows a whole preview split. */
export function boxAround(geom: any, pts: (number[] | null | undefined)[]) {
  const box = bboxOf({ coordinates: [geom?.coordinates, ...pts] });
  return box && { type: "MultiPoint", coordinates: box };
}

export function guideOf(q: any) {
  const g = { keys: [] as string[], coast: false, rivers: false, water: false, poi: null as string | null, line: null as string | null };
  if (!q) return g;
  if ((q.kind === "admin" || q.kind === "admin_border") && q.layer) g.keys = [q.layer];
  else if (q.kind === "infra_line" && q.layer) g.line = q.layer;
  else if (q.kind === "coastline") g.coast = true;
  else if (q.kind === "river") g.rivers = true;
  else if (q.kind === "water") g.water = true;
  else if (q.kind === "poi" && q.layer) g.poi = q.layer;
  return g;
}

const LIVE_VALUES = new Set(["hit", "hotter", "closer", "yes", "same"]);
const MISS_VALUES = new Set(["miss", "colder", "further", "no"]);

export function splitSides(outcomes: any[], answer?: string) {
  if (!outcomes?.length) return { live: null, miss: null, missLive: null, liveLabel: "", missLabel: "" };
  const live = (answer && outcomes.find((o) => o.value === answer))
    || outcomes.find((o) => LIVE_VALUES.has(o.value)) || outcomes[0];
  const miss = outcomes.find((o) => o !== live && (answer ? true : MISS_VALUES.has(o.value)))
    || outcomes.find((o) => o !== live) || null;
  // The struck-out side spans every zone in play, not just what is still live.
  return { live: live?.geojson || null, miss: miss?.cut || miss?.geojson || null, missLive: miss?.geojson || null,
           liveLabel: live?.label || "", missLabel: miss?.label || "" };
}

export function geomSpan(geom: any) {
  const box = bboxOf(geom);
  return box ? Math.max(box[1][0] - box[0][0], box[1][1] - box[0][1]) : Infinity;
}

export function rangeMetres(text: string, units: string): number | null {
  const n = parseFloat(text);
  if (!isFinite(n) || n <= 0) return null;
  if (/km/i.test(text)) return n * 1000;
  if (/mi/i.test(text)) return n * 1609.344;
  if (/\bm\b/i.test(text)) return n;
  return units === "us" ? n * 1609.344 : n * 1000;
}

/** A question with its countdown; children are what this seat can do about it. */
export function OpenAsk({ view, ask: a, now, children }: any) {
  const late = now > a.deadline;
  return (
    <div className={`qcard ${late ? "overdue" : ""}`}>
      <div className="row"><LineBadge team={teamOf(view, a.team)} size={16} /><span className="formno">{CATEGORY_LABEL[a.category]}</span><span className="grow" />
        <span className={`clock small-clock ${late ? "over" : ""}`}><span className="lbl">{late ? "Overdue" : "Due"}</span>{dur(Math.abs(a.deadline - now))}</span></div>
      <div className="prompt">{a.prompt}</div>
      {children}
    </div>
  );
}

export function PastList({ view, asks, onPast, pastId, label }: any) {
  return (
    <details className="history" open={asks.length < 6}>
      <summary className="eyebrow">{label} ({asks.length})</summary>
      <div className="small muted">Tap a question to show both sides at once. Clear stayed possible. Red was ruled out.</div>
      {asks.map((a: any) => (
        <button key={a.id} type="button" className={`hist-row ${pastId === a.id ? "on" : ""}`} onClick={() => onPast(a)}>
          <LineBadge team={teamOf(view, a.team)} size={14} /><span className="grow">{a.prompt}{a.audit && <div className="audit">Differs from the frozen map; logged.</div>}</span>
          <b>{a.status === "vetoed" ? "VETO" : a.status === "randomized" ? "Rand." : a.answer?.label}</b>
        </button>
      ))}
    </details>
  );
}
