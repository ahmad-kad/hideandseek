import { useEffect, useState } from "react";
import { api, forgetSession, loadSessions, saveSession } from "./api";
import { firstTime, stored, storedText, storeText } from "./util";
import { codeFrom } from "./invite";
import { Seg } from "./lobby/ui";
import { useToast } from "./common";
import { AppMark } from "./icons";
import { DeckBack, GameCard } from "./Cards";
import { DropLetters, Rays, Tilt, reducedMotion, sparkAt } from "./fx";

const SPLASH_KEY = "hs-splash-seen";
const SPLASH_MS = 2200;
const FAN_CARDS = [
  { uid: "f-curse", type: "curse", name: "Curse of the Cold Front", text: "Seekers may not ask another question until they are standing in the shade.", cost_label: "Discard a card" },
  { uid: "f-veto", type: "powerup", def: "veto", name: "Veto" },
  { uid: "f-time", type: "time_bonus", tier: 3, minutes: 10 },
  { uid: "f-draw", type: "powerup", def: "discard1draw2", name: "Discard 1, Draw 2", discard: 1, draw: 2 },
  { uid: "f-back", back: true },
];

/** Once per visit: the mark and the title land under the lights, then the page takes over. */
function SplashIntro({ onDone }: { onDone: () => void }) {
  useEffect(() => { const t = window.setTimeout(onDone, SPLASH_MS); return () => clearTimeout(t); }, []);
  return (
    <div className="splash" onClick={onDone} role="presentation">
      <Rays />
      <div className="splash-mark"><AppMark size={120} /></div>
      <div className="splash-title"><DropLetters text="HIDE" /><span className="hxh-x splash-x">×</span><DropLetters text="HUNT" step={0.06} /></div>
      <div className="splash-kicker">fan companion</div>
    </div>
  );
}

/** A fanned hand of sample cards: hover spreads it, tap pulls a card to the front. */
function CardFan() {
  const [order, setOrder] = useState(FAN_CARDS.map((c) => c.uid));
  const n = order.length;
  const pull = (uid: string, el: Element | null) => {
    setOrder((o) => [...o.filter((u) => u !== uid), uid]);
    sparkAt(el);
  };
  return (
    <div className="fan" aria-label="Sample cards">
      {order.map((uid, i) => {
        const c: any = FAN_CARDS.find((x) => x.uid === uid);
        return (
          <div key={uid} className="fan-slot" style={{ ["--i" as any]: i - (n - 1) / 2, zIndex: i }}
               onClick={(e) => pull(uid, e.currentTarget)}>
            <Tilt className="fan-card">{c.back ? <DeckBack /> : <GameCard card={c} />}</Tilt>
          </div>
        );
      })}
    </div>
  );
}

export default function Home({ missing, invite }: { missing?: boolean; invite?: string }) {
  const [name, setName] = useState(() => storedText("hs-name"));
  const [lobbyName, setLobbyName] = useState("Saturday hunt");
  const [sandbox, setSandbox] = useState(false);
  const [code, setCode] = useState("");
  const [configs, setConfigs] = useState<{ id: string; name: string; description: string }[]>([]);
  const [config, setConfig] = useState("");
  const [lobbies, setLobbies] = useState<any[]>([]);
  const toast = useToast();
  const [mine, setMine] = useState(loadSessions);
  const seats = Object.values(mine);
  const [splash, setSplash] = useState(() => !reducedMotion() && !stored(SPLASH_KEY, 0, () => sessionStorage));

  useEffect(() => {
    const load = () => { if (!document.hidden) api("/api/lobbies").then(setLobbies).catch(() => {}); };
    api("/api/configs").then(setConfigs).catch(() => {});
    load(); const t = setInterval(load, 10000); return () => clearInterval(t);
  }, []);

  const go = (r: any) => { saveSession({ lobby: r.lobby, code: r.code, token: r.token, player: r.player, name }); location.hash = `#/l/${r.lobby}`; };

  async function create() {
    if (!name.trim()) return toast.error("Enter your name first");
    storeText("hs-name", name);
    try { go(await api("/api/lobbies", { name: lobbyName, host_name: name, sandbox, config: config || undefined })); } catch (e) { toast.error(e); }
  }
  async function join(c: string) {
    if (!name.trim()) return toast.error("Enter your name first");
    storeText("hs-name", name);
    const existing = Object.values(mine).find((s) => s.code === c.toUpperCase() || s.lobby === c);
    if (existing) { location.hash = `#/l/${existing.lobby}`; return; }
    try { go(await api(`/api/lobbies/${c}/join`, { name })); } catch (e) { toast.error(e); }
  }

  const nameField = (
    <label className="field">Your name<input value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Sam" maxLength={24} autoFocus={!!invite} autoComplete="given-name" /></label>
  );
  const onSubmit = (act: () => void) => (e: React.FormEvent) => { e.preventDefault(); act(); };

  if (invite) return (
    <div className="home invited">
      <form className="cartouche stack" onSubmit={onSubmit(() => join(invite))}>
        <AppMark size={72} />
        <h1>You're invited to a game of Hide X Hunt</h1>
        <span className="codebox small-code">{invite}</span>
        {nameField}
        <button className="primary">Join the game</button>
        <a className="small" href="#">Go to the home page instead</a>
      </form>
      {toast.node}
    </div>
  );

  return (
    <div className="home">
      <div className="hero">
        <div className="stack">
          <div className="row" style={{ gap: 12 }}><AppMark size={52} /><span className="fan-note">Unofficial fan companion · not affiliated with Jet Lag: The Game</span></div>
          <div className="wordmark" aria-label="Hide X Hunt"><DropLetters text="hide" /><span className="hxh-x wordmark-x" aria-hidden="true">×</span><DropLetters text="hunt" /></div>
          <div className="subline"><span>California</span><span>up to 4 teams</span></div>
          <p>One team hides, everyone else closes in question by question. Set the play bounds, the deck, and the cards in the lobby before you leave.</p>
        </div>
        <div className="hero-side">
        <CardFan />
        <div className="cartouche stack">
          {nameField}
          {missing && <p className="small muted">You don't have a seat in that lobby on this device, or it has closed. Ask for its invite link.</p>}
          <div className="stripes" />
        </div>
        </div>
      </div>

      <div className="grid2">
        <form className="panel stack" onSubmit={onSubmit(create)}>
          <span className="eyebrow">Charter a new game</span>
          <Seg value={sandbox ? "practice" : "friends"} options={[["friends", "Play with friends"], ["practice", "Practice with bots"]]} onChange={(v) => setSandbox(v === "practice")} />
          <span className="small muted">{sandbox ? "Try it alone: bots, a fast clock, and a seat on every team." : "You get an invite link for everyone else."}</span>
          <label className="field">Lobby name<input value={lobbyName} onChange={(e) => setLobbyName(e.target.value)} maxLength={40} /></label>
          <label className="field">Start from
            <select value={config} onChange={(e) => setConfig(e.target.value)}>
              <option value="">Standard settings</option>
              {configs.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select></label>
          <span className="small muted">{configs.find((c) => c.id === config)?.description || "You can change every setting in the lobby."}</span>
          <div><button className="primary fx-shimmer" onClick={(e) => sparkAt(e.currentTarget)}>Open a lobby</button></div>
        </form>
        <form className="panel stack" onSubmit={onSubmit(() => join(code))}>
          <span className="eyebrow">Join a game</span>
          <label className="field">Lobby code or invite link<input value={code} onChange={(e) => setCode(codeFrom(e.target.value))} placeholder="ABCD2345" className="mono" autoCapitalize="characters" autoComplete="off" /></label>
          <div><button disabled={!code}>Join</button></div>
        </form>
      </div>

      {seats.length > 0 && (
        <div className="board">
          <div className="board-head"><span>Your seats</span><span>{seats.length}</span></div>
          {seats.map((s) => (
            <div className="board-row" key={s.lobby}>
              <span className="flap">You</span>
              <span>{s.name || "Player"}</span>
              <span className="who">{s.code} · saved on this device</span>
              <span className="row">
                <button className="chip" onClick={() => { location.hash = `#/l/${s.lobby}`; }}>Return</button>
                <button className="chip" title="Remove this seat from this device" onClick={() => {
                  if (confirm("Remove this seat? You can't get back into it from this device.")) { forgetSession(s.lobby); setMine(loadSessions()); }
                }}>Remove</button>
              </span>
            </div>
          ))}
        </div>
      )}

      <div className="board">
        <div className="board-head"><span>Departures</span><span>{lobbies.length} lobbies</span></div>
        {lobbies.length === 0 && <div className="board-row"><span /><span className="muted">No departures scheduled</span><span /><span /></div>}
        {lobbies.map((l, i) => (
          <div className="board-row fx-pop" key={`${l.name}-${l.phase}-${i}`} style={{ animationDelay: `${Math.min(i, 8) * 0.05}s` }}>
            <span className="flap" style={{ minWidth: 0 }}>{l.sandbox ? "Test" : "Live"}</span>
            <span>{l.name}<div className="who">{l.map} · {l.preset.replace("_", " ")}</div></span>
            <span className="who">{l.players} players{l.bots ? ` + ${l.bots} bots` : ""}</span>
            <span className="row">
              <span className={`flap ${l.phase === "lobby" ? "go" : l.phase === "playing" ? "wait" : "off"}`}>
                {l.phase === "lobby" ? "Boarding" : l.phase === "playing" ? "Departed" : "Arrived"}</span>
            </span>
          </div>
        ))}
      </div>
      {toast.node}
      {splash && <SplashIntro onDone={() => { firstTime(SPLASH_KEY); setSplash(false); }} />}
    </div>
  );
}
