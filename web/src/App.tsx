import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import { Session, loadSessions, useGame } from "./api";
import Home from "./Home";

// Lobby and Game carry the map engine (most of the bundle); the home page loads without it
// and fetches both while the browser is idle, so opening a lobby is still instant.
const loadLobby = () => import("./Lobby");
const loadGame = () => import("./Game");
const Lobby = lazy(loadLobby);
const Game = lazy(loadGame);

function routeLobby(): string | null {
  const m = location.hash.match(/^#\/l\/([\w-]+)/);
  return m ? m[1] : null;
}

function Waiting({ text }: { text: string }) {
  return <div className="home"><p className="eyebrow">{text}</p></div>;
}

export default function App() {
  const [lobbyId, setLobbyId] = useState<string | null>(routeLobby());
  useEffect(() => { const f = () => setLobbyId(routeLobby()); window.addEventListener("hashchange", f); return () => window.removeEventListener("hashchange", f); }, []);
  useEffect(() => {
    const idle = window.requestIdleCallback || ((cb: () => void) => window.setTimeout(cb, 1500));
    idle(() => { loadLobby(); loadGame(); });
  }, []);
  const session: Session | null = useMemo(() => (lobbyId ? loadSessions()[lobbyId] || null : null), [lobbyId]);
  const game = useGame(session);

  if (!lobbyId || !session) return <Home missing={!!lobbyId && !session} />;
  if (!game.view) return <Waiting text={game.connected ? "Loading timetable…" : "Connecting to the station…"} />;
  return (
    <Suspense fallback={<Waiting text="Unfolding the map…" />}>
      {game.view.phase === "lobby" ? <Lobby game={game} session={session} /> : <Game game={game} session={session} />}
    </Suspense>
  );
}
