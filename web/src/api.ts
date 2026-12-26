import { useCallback, useEffect, useRef, useState } from "react";
import { store, stored } from "./util";

export type Session = { lobby: string; code: string; token: string; player: string; name?: string };
const KEY = "hs-sessions";
const SEAT_REFUSED = 4403;       // the server no longer knows this lobby or seat

export const loadSessions = () => stored<Record<string, Session>>(KEY, {});
export const saveSession = (s: Session) => store(KEY, { ...loadSessions(), [s.lobby]: s });

export function forgetSession(lobby: string) {
  const { [lobby]: _gone, ...rest } = loadSessions();
  store(KEY, rest);
}

export async function api(path: string, body?: unknown, method?: string) {
  const verb = method || (body === undefined ? "GET" : "POST");
  const res = await fetch(path, verb === "GET" ? undefined : {
    method: verb, headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
  return data;
}

export function apiReq(method: "PATCH" | "DELETE", path: string, body?: unknown) {
  return api(path, body, method);
}

/** Lobby REST calls carry the seat token, and the sandbox seat the host is looking through. */
export function apiLobby(session: Session, view: { id: string; me?: { id?: string } }, path: string, extra: Record<string, unknown> = {}) {
  return api(`/api/lobbies/${view.id}/${path}`, { token: session.token, view_as: view.me?.id, ...extra });
}

/** Poll a background job until it leaves `running`. The returned function stops the poll. */
export function pollJob(path: string, onTick: (status: any) => void, ms: number) {
  let stop = false;
  let timer = 0;
  const tick = async () => {
    if (stop) return;
    try {
      const status = await api(path);
      if (stop) return;
      onTick(status);
      if (status.state === "running") timer = window.setTimeout(tick, ms);
    } catch (e) {
      if (!stop) onTick({ state: "error", error: e instanceof Error ? e.message : String(e) });
    }
  };
  void tick();
  return () => { stop = true; window.clearTimeout(timer); };
}

type Pending = { resolve: (v: unknown) => void; reject: (e: Error) => void };
const STALE_SOCKET_MS = 15_000;   // three missed 5-second server refreshes
const RESUME_STALE_MS = 6_000;    // on resume, iOS hands back sockets that look open but are dead

export function useGame(session: Session | null) {
  const [view, setView] = useState<any>(null);
  const [recvAt, setRecvAt] = useState(Date.now());
  const [connected, setConnected] = useState(false);
  const ws = useRef<WebSocket | null>(null);
  const pending = useRef(new Map<number, Pending>());
  const seq = useRef(0);
  const [refused, setRefused] = useState(false);
  const seat = useRef<{ pid?: string; god?: boolean }>({});

  useEffect(() => {
    setRefused(false);
    if (!session) return;
    let stop = false;
    let retry = 0;
    let timer: number | undefined;
    let lastMsg = Date.now();
    const failPending = () => {
      for (const p of pending.current.values()) p.reject(new Error("Connection lost; try again"));
      pending.current.clear();
    };
    const connect = () => {
      const proto = location.protocol === "https:" ? "wss" : "ws";
      const sock = new WebSocket(`${proto}://${location.host}/ws/${session.lobby}`);
      ws.current = sock;
      sock.onopen = () => {
        retry = 0; lastMsg = Date.now();
        sock.send(JSON.stringify({
          type: "auth", token: session.token, view_as: seat.current.pid, god: !!seat.current.god,
          visible: !document.hidden,
        }));
      };
      sock.onmessage = (ev) => {
        lastMsg = Date.now();
        const msg = JSON.parse(ev.data);
        if (msg.type === "state") { setConnected(true); setView(msg.view); setRecvAt(Date.now()); }
        else if (msg.type === "ok" || msg.type === "error") {
          const p = pending.current.get(msg.id);
          if (p) { pending.current.delete(msg.id); msg.type === "ok" ? p.resolve(true) : p.reject(new Error(msg.message)); }
        }
      };
      sock.onclose = (ev) => {
        setConnected(false);
        failPending();
        if (ev.code === SEAT_REFUSED) { stop = true; setRefused(true); }
        if (!stop) timer = window.setTimeout(connect, Math.min(8000, 500 * 2 ** retry++));
      };
    };
    // A phone back from the lock screen or a tunnel shouldn't sit out the rest of the backoff.
    const reconnectNow = () => {
      const open = ws.current?.readyState === WebSocket.OPEN;
      if (open) ws.current!.send(JSON.stringify({ type: "visibility", visible: !document.hidden }));
      if (stop || document.hidden) return;
      const s = ws.current;
      if (s?.readyState === WebSocket.CONNECTING) return;
      if (s?.readyState === WebSocket.OPEN) {
        if (Date.now() - lastMsg < RESUME_STALE_MS) return;
        s.onclose = null;           // replaced right below; its close must not schedule a retry
        s.close();
        setConnected(false);
        failPending();
      }
      window.clearTimeout(timer);
      retry = 0;
      connect();
    };
    // The server refreshes every few seconds; total silence means a dead socket the OS never closed.
    const watchdog = window.setInterval(() => {
      const s = ws.current;
      if (s?.readyState === WebSocket.OPEN && Date.now() - lastMsg > STALE_SOCKET_MS) s.close();
    }, STALE_SOCKET_MS / 3);
    document.addEventListener("visibilitychange", reconnectNow);
    window.addEventListener("online", reconnectNow);
    connect();
    return () => {
      stop = true;
      window.clearTimeout(timer);
      window.clearInterval(watchdog);
      document.removeEventListener("visibilitychange", reconnectNow);
      window.removeEventListener("online", reconnectNow);
      ws.current?.close();
    };
  }, [session?.lobby, session?.token]);

  const send = useCallback((cmd: Record<string, unknown>) => new Promise((resolve, reject) => {
    const sock = ws.current;
    if (!sock || sock.readyState !== WebSocket.OPEN) return reject(new Error("Not connected"));
    const id = ++seq.current;
    pending.current.set(id, { resolve, reject });
    sock.send(JSON.stringify({ type: "cmd", id, cmd }));
  }), []);

  const viewAs = useCallback((pid: string, god: boolean) => {
    seat.current = { pid, god };
    ws.current?.send(JSON.stringify({ type: "view_as", pid, god }));
  }, []);

  return { view, recvAt, connected, refused, send, viewAs };
}

/** Game clock estimate between server pushes. */
export function useGameNow(view: any, recvAt: number) {
  const [, force] = useState(0);
  useEffect(() => { const t = window.setInterval(() => force((x) => x + 1), 1000); return () => window.clearInterval(t); }, []);
  if (!view) return 0;
  return view.now + ((Date.now() - recvAt) / 1000) * (view.speed || 1);
}
