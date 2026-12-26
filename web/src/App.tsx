import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import { Session, forgetSession, loadSessions, useGame } from "./api";
import { codeFrom } from "./invite";
import Home from "./Home";

// Lobby and Game carry the map engine (most of the bundle); the home page loads without it
// and fetches both while the browser is idle, so opening a lobby is still instant.
const loadLobby = () => import("./Lobby");
const loadGame = () => import("./Game");
const Lobby = lazy(loadLobby);
const Game = lazy(loadGame);

const seatWithCode = (code: string) => Object.values(loadSessions()).find((s) => s.code === code);

/** `#/l/<lobby>` is a seat on this device; `#/join/<code>` is an invite, which leads to that seat once taken. */
function route(): { lobby?: string; invite?: string } {
  const [, kind, id] = location.hash.match(/^#\/(l|join)\/([\w-]+)/) || [];
  if (kind === "join") {
    const code = codeFrom(location.hash), mine = seatWithCode(code);
    return mine ? { lobby: mine.lobby } : { invite: code };
  }
  return { lobby: id };
}

function Waiting({ text }: { text: string }) {
  return <div className="home"><p className="eyebrow">{text}</p></div>;
}

export default function App() {
  const [{ lobby: lobbyId, invite }, setRoute] = useState(route);
  useEffect(() => { const f = () => setRoute(route()); window.addEventListener("hashchange", f); return () => window.removeEventListener("hashchange", f); }, []);
  useEffect(() => {
    const idle = window.requestIdleCallback || ((cb: () => void) => window.setTimeout(cb, 1500));
    idle(() => { loadLobby(); loadGame(); });
  }, []);
  const session: Session | null = useMemo(() => (lobbyId ? loadSessions()[lobbyId] || null : null), [lobbyId]);
  const game = useGame(session);

  useEffect(() => { if (game.refused && lobbyId) forgetSession(lobbyId); }, [game.refused]);

  if (!lobbyId || !session || game.refused) return <Home key={invite} missing={!!lobbyId} invite={invite} />;
  if (!game.view) return <Waiting text="Connecting to the game…" />;
  return (
    <Suspense fallback={<Waiting text="Unfolding the map…" />}>
      {!game.connected && <div className="offline" role="status">Connection lost. Reconnecting…</div>}
      {game.view.phase === "lobby" ? <Lobby game={game} /> : <Game game={game} session={session} />}
    </Suspense>
  );
}
