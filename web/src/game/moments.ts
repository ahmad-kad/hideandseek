import { useEffect, useRef } from "react";
import { freshEntries } from "../alerts";
import type { Stamp } from "../fx";

type LogEntry = { t: number; text: string; kind: string };
const SUB_MAX = 80;

const clip = (s: string) => (s.length > SUB_MAX ? `${s.slice(0, SUB_MAX - 1)}…` : s);
const afterColon = (s: string) => s.slice(s.indexOf(":") + 1).trim();

/** The stamp a new log line earns, if any. Powerup lines are announced by their shouted prefix. */
export function stampFor(e: LogEntry): Omit<Stamp, "id"> | null {
  const text = e.text || "";
  if (text.startsWith("VETO!")) return { text: "Veto!", tone: "red" };
  if (text.startsWith("RANDOMIZED!")) return { text: "Randomized!", tone: "gold", sub: clip(afterColon(text)) };
  if (text.startsWith("MOVE!")) return { text: "Move!", tone: "gold" };
  switch (e.kind) {
    case "question": return text.includes(" asks: ") ? { text: "Question!", tone: "blue", sub: clip(afterColon(text)) } : null;
    case "answer": return { text: "Answered", tone: "ink", sub: clip(text.replace(/^Answer to /, "")) };
    case "curse": return { text: "Cursed!", tone: "red", sub: clip(text) };
    case "found": return { text: "Found!", tone: "gold" };
    case "endgame": return { text: "End game", tone: "red" };
    case "round_end": return { text: "Round over", tone: "ink" };
    case "game_end": return { text: "Journey's end", tone: "gold" };
    default: return null;
  }
}

function markOf(log: LogEntry[]) {
  const t = log.length ? log[log.length - 1].t : -Infinity;
  return { t, n: log.filter((e) => e.t === t).length };
}

/** Stamps the newest stamp-worthy line of each update. Lines already there when the game opens don't. */
export function useLogStamps(view: any, push: (s: Omit<Stamp, "id">) => void) {
  const mark = useRef<{ seat: string; t: number; n: number } | null>(null);
  useEffect(() => {
    if (!view) return;
    const log: LogEntry[] = view.log || [];
    const seat = `${view.id}:${view.me?.id ?? ""}`;
    if (!mark.current || mark.current.seat !== seat) { mark.current = { seat, ...markOf(log) }; return; }
    const fresh = freshEntries(log as any, mark.current);
    mark.current = { seat, ...markOf(log) };
    const s = fresh.map(stampFor).filter(Boolean).pop();
    if (s) push(s);
  }, [view?.log]);
}
