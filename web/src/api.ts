import { useCallback, useEffect, useRef, useState } from "react";

export type Session = { lobby: string; code: string; token: string; player: string; name?: string };
const KEY = "hs-sessions";

export function loadSessions(): Record<string, Session> {
  try { return JSON.parse(localStorage.getItem(KEY) || "{}"); } catch { return {}; }
}
export function saveSession(s: Session) {
  try { const all = loadSessions(); all[s.lobby] = s; localStorage.setItem(KEY, JSON.stringify(all)); } catch { /* private mode */ }
}
export function forgetSession(lobby: string) {
  try { const all = loadSessions(); delete all[lobby]; localStorage.setItem(KEY, JSON.stringify(all)); } catch { /* ignore */ }
}

export async function api(path: string, body?: unknown) {
  const res = await fetch(path, body === undefined ? undefined : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
  return data;
}

export async function apiReq(method: "PATCH" | "DELETE", path: string, body?: unknown) {
  const res = await fetch(path, { method, headers: { "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
  return data;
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
  const seat = useRef<{ pid?: string; god?: boolean }>({});

  useEffect(() => {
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
      const q = new URLSearchParams({ token: session.token });
      if (seat.current.pid) q.set("view_as", seat.current.pid);
      if (seat.current.god) q.set("god", "1");
      const sock = new WebSocket(`${proto}://${location.host}/ws/${session.lobby}?${q}`);
      ws.current = sock;
      sock.onopen = () => {
        setConnected(true); retry = 0; lastMsg = Date.now();
        sock.send(JSON.stringify({ type: "visibility", visible: !document.hidden }));
      };
      sock.onmessage = (ev) => {
        lastMsg = Date.now();
        const msg = JSON.parse(ev.data);
        if (msg.type === "state") { setView(msg.view); setRecvAt(Date.now()); }
        else if (msg.type === "ok" || msg.type === "error") {
          const p = pending.current.get(msg.id);
          if (p) { pending.current.delete(msg.id); msg.type === "ok" ? p.resolve(true) : p.reject(new Error(msg.message)); }
        }
      };
      sock.onclose = () => {
        setConnected(false);
        failPending();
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

  return { view, recvAt, connected, send, viewAs };
}

/** Game clock estimate between server pushes. */
export function useGameNow(view: any, recvAt: number) {
  const [, force] = useState(0);
  useEffect(() => { const t = window.setInterval(() => force((x) => x + 1), 1000); return () => window.clearInterval(t); }, []);
  if (!view) return 0;
  return view.now + ((Date.now() - recvAt) / 1000) * (view.speed || 1);
}
