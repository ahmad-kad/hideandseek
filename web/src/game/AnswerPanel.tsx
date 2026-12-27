import { OpenAsk, PastList } from "./shared";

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
          <OpenAsk key={a.id} view={view} ask={a} now={now}>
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
          </OpenAsk>
        );
      })}
      <PastList view={view} asks={done} onPast={onPast} pastId={pastId} label="Answered" />
    </>
  );
}
