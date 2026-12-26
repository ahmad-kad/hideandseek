import { TeamFace } from "../common";
import { Confetti, CountUp, Countdown, DropLetters, Rays } from "../fx";
import { fmtDist, teamOf, whoOf } from "../util";

const ROW_STAGGER_S = 0.14;
const PACE_MIN_M = 200;            // shorter routes give a meaningless pace
const MILE_M = 1609.344;

/** Strava-style pace: minutes per mile or per km. */
export const fmtPace = (m: number, s: number, units: string) => {
  const per = units === "us" ? MILE_M : 1000;
  const p = Math.round(s / (m / per));
  return `${Math.floor(p / 60)}:${String(p % 60).padStart(2, "0")} /${units === "us" ? "mi" : "km"}`;
};

export const ORDINAL = ["st", "nd", "rd"];
export const hms = (s: number) => {
  s = Math.max(0, Math.floor(s));
  return `${Math.floor(s / 3600)}:${String(Math.floor((s % 3600) / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
};
export function Leaderboard({ view }: any) {
  const teams = [...view.teams].sort((a: any, b: any) => (view.totals[b.id]?.hide_s || 0) - (view.totals[a.id]?.hide_s || 0));
  return (
    <div className="lb">
      {teams.map((t: any, i: number) => {
        const tot = view.totals[t.id] || {};
        const hid = view.rounds.find((x: any) => x.hider === t.id);
        const legs = view.rounds.map((x: any) => x.result.trails?.[t.id] && { ...x.result.trails[t.id], seeking: x.hider !== t.id }).filter(Boolean);
        // Pace only over hunts: a hider mostly stands still, so their round time says nothing about speed.
        const hunts = legs.filter((l: any) => l.seeking);
        const went = { m: legs.reduce((n: number, l: any) => n + l.m, 0), huntM: hunts.reduce((n: number, l: any) => n + l.m, 0),
                       huntS: hunts.reduce((n: number, l: any) => n + l.s, 0) };
        const units = view.settings.units;
        return (
          <div key={t.id} className={`lb-entry fx-pop ${i === 0 && view.phase === "finished" ? "lb-champ" : ""}`} style={{ animationDelay: `${i * ROW_STAGGER_S}s` }}>
            <div className="lb-row" style={{ ["--c" as any]: t.color }}>
              <div className={`lb-medal m${Math.min(i + 1, 4)}`}><b>{i + 1}</b><sup>{ORDINAL[i] || "th"}</sup></div>
              <div className="lb-time"><CountUp to={tot.hide_s || 0} format={hms} delay={i * ROW_STAGGER_S * 1000} /></div>
              <div className="lb-name">{whoOf(t)}</div>
              <div className="lb-face"><TeamFace team={t} size={58} /></div>
            </div>
            <div className="lb-note">
              {hid ? `Hid near ${hid.result.station}` : "Has not hidden yet"} · found the hider {tot.finds || 0} time{tot.finds === 1 ? "" : "s"} · seeking {hms(tot.seek_s || 0)}
              {went.m >= PACE_MIN_M && <> · travelled {fmtDist(went.m, units)}{went.huntM >= PACE_MIN_M ? ` · hunting pace ${fmtPace(went.huntM, went.huntS, units)}` : ""}</>}
              {view.rounds.length > 0 && <span className="lb-stamps">{view.rounds.map((x: any) => {
                const m = x.result.matchups[t.id];
                const tag = x.hider === t.id ? "Hid" : m ? (m.found ? "Found" : m.capped ? "Cap" : "Out") : "";
                const leg = x.result.trails?.[t.id];
                return tag ? <span key={x.idx}>R{x.idx + 1} {tag} {hms(x.hider === t.id ? x.result.hide_s : m.elapsed_s)}{leg?.m >= PACE_MIN_M ? ` · ${fmtDist(leg.m, units)}` : ""}</span> : null;
              })}</span>}
            </div>
          </div>
        );
      })}
      {view.phase === "finished" && teams[0] && (
        <div className="lb-winner fx-pop" style={{ animationDelay: `${teams.length * ROW_STAGGER_S + 0.4}s` }}>
          <Rays /><span>{whoOf(teams[0])} wins with {hms(view.totals[teams[0].id]?.hide_s || 0)} hidden.</span>
        </div>
      )}
      {view.phase === "finished" && <Confetti />}
    </div>
  );
}

export function RoundIntro({ view, role }: any) {
  const r = view.round;
  const hider = teamOf(view, r.hider);
  const seekers = r.seekers.map((s: string) => teamOf(view, s)).filter(Boolean);
  return (
    <div className="nr">
      <div className="nr-row nr-hider" style={{ ["--c" as any]: hider?.color }}>
        <Rays className="nr-rays" />
        <div className="nr-face nr-flip"><TeamFace team={hider} size={92} /></div>
        <div className="nr-text"><div className="nr-who">{hider ? whoOf(hider) : ""}</div><div className="nr-role"><DropLetters text="Hider" step={0.07} /></div></div>
        <i className="nr-bar" />
      </div>
      <div className="nr-row seek nr-slide" style={{ ["--c" as any]: "#485360" }}>
        <div className={`nr-face ${seekers.length > 1 ? "many" : ""}`}>{seekers.map((s: any) => <TeamFace key={s.id} team={s} size={92} />)}</div>
        <div className="nr-text"><div className="nr-who">{seekers.map(whoOf).join(" + ")}</div><div className="nr-role">Seekers</div></div>
        <i className="nr-bar" />
      </div>
      {r.state === "hiding" && <Countdown />}
      <div className="nr-you">Round {r.idx + 1} of {view.order.length} · {role === "hider" ? "You are hiding. Go." : role === "seeker" ? "You are seeking. The hiding period has started." : "You are watching."}</div>
    </div>
  );
}
