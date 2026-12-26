import { LineBadge } from "../common";
import { CATEGORY_LABEL, dur, teamOf } from "../util";
import { PastList } from "./shared";

export function AnswerPanel({ view, now, run, onPast, pastId }: any) {
  const r = view.round;
  const open = r.asks.filter((a: any) => a.status === "open");
  const done = r.asks.filter((a: any) => a.status !== "open").slice().reverse();
  return (
    <>
      {open.length === 0 && <div className="muted small">No open questions. When seekers ask, the frozen map suggests the true answer from your position.</div>}
      {open.map((a: any) => {
        const hand = r.hands?.[a.hand_key];
        const veto = hand?.cards.find((c: any) => c.def === "veto");
        const rnd = hand?.cards.find((c: any) => c.def === "randomize");
        return (
          <div key={a.id} className={`qcard ${now > a.deadline ? "overdue" : ""}`}>
            <div className="row"><LineBadge team={teamOf(view, a.team)} size={16} /><span className="formno">{CATEGORY_LABEL[a.category]}</span><span className="grow" />
              <span className={`clock small-clock ${now > a.deadline ? "over" : ""}`}><span className="lbl">{now > a.deadline ? "Overdue" : "Due"}</span>{dur(Math.abs(a.deadline - now))}</span></div>
            <div className="prompt">{a.prompt}</div>
            <div className="small muted">Reward {a.reward[0]}↓ {a.reward[1]}✓{a.times > 1 ? ` ×${a.times}` : ""}{now > a.deadline ? " · forfeited" : ""}</div>
            {a.suggested && a.category !== "photo" && <div className="suggest">Frozen map says <b>{a.suggested.label}</b></div>}
            <div className="btn-grid">
              {a.options.map((o: any) => (
                <button key={o.value} className={a.suggested?.value === o.value ? "primary" : ""} onClick={() => run({ type: "answer", ask: a.id, value: o.value, label: o.label }, "Answered").catch(() => {})}>{o.label}</button>
              ))}
            </div>
            {(veto || rnd) && <div className="row">
              {veto && <button className="chip danger" onClick={() => run({ type: "play", uid: veto.uid, ask: a.id }, "Vetoed").catch(() => {})}>Veto</button>}
              {rnd && <button className="chip" onClick={() => run({ type: "play", uid: rnd.uid, ask: a.id }, "Randomized").catch(() => {})}>Randomize</button>}
            </div>}
          </div>
        );
      })}
      <PastList view={view} asks={done} onPast={onPast} pastId={pastId} label="Answered" />
    </>
  );
}
