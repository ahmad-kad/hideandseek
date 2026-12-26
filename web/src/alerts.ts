import { useEffect, useRef } from "react";
import { storedText, storeText } from "./util";

export type AlertLevel = "urgent" | "gentle";
type LogEntry = { t: number; text: string; kind: string; vis: string | string[]; data?: any };
type Role = "hider" | "seeker" | "spectator" | string;

const PREF_KEY = "hs-alerts";
const BASE_TITLE = "Hide X Hunt";
const VIBRATE: Record<AlertLevel, number[]> = { urgent: [180, 90, 180], gentle: [120] };
// Two falling notes for "act now", one soft note for "worth knowing".
const TONES: Record<AlertLevel, [number, number][]> = { urgent: [[880, 0], [660, 0.16], [880, 0.4], [660, 0.56]], gentle: [[660, 0]] };
const TONE_S = 0.14;
const TONE_GAIN = 0.12;

/** Which log lines interrupt you, by role. The view already hides lines you may not see. */
export function classify(e: LogEntry, role: Role): AlertLevel | null {
  switch (e.kind) {
    case "question": return role === "hider" ? "urgent" : null;        // seekers asked it themselves
    case "answer": return role === "seeker" ? "urgent" : null;
    case "overdue": return role === "hider" ? "urgent" : "gentle";
    case "curse": return role === "hider" ? null : "urgent";           // the hider cast it
    case "warn": return "urgent";                                      // outside the hiding zone
    case "endgame": case "found": case "round_end": case "game_end": return "urgent";
    case "phase": case "cap": return "gentle";
    default: return null;
  }
}

/** Log lines after `mark` ({t, n}: the last time seen and how many lines at that time were seen).
 *  Counting alone breaks once the view's log window (the last 200 lines) starts to slide. */
export function freshEntries(log: LogEntry[], mark: { t: number; n: number }): LogEntry[] {
  let atMark = 0;
  return log.filter((e) => {
    if (e.t > mark.t) return true;
    if (e.t === mark.t) return ++atMark > mark.n;
    return false;
  });
}

function markOf(log: LogEntry[]) {
  const t = log.length ? log[log.length - 1].t : -Infinity;
  return { t, n: log.filter((e) => e.t === t).length };
}

/** Calls `onFresh` with the log lines that arrived since the last view. Lines already there when the
 *  game opens, or when the sandbox host takes another seat, are not news. */
export function useFreshLines(view: any, onFresh: (lines: LogEntry[]) => void, deps: unknown[]) {
  const mark = useRef<{ seat: string; t: number; n: number } | null>(null);
  useEffect(() => {
    if (!view) return;
    const log: LogEntry[] = view.log || [];
    const seat = `${view.id}:${view.me?.id ?? ""}`;
    const last = mark.current;
    mark.current = { seat, ...markOf(log) };
    const fresh = last?.seat === seat ? freshEntries(log, last) : [];
    if (fresh.length) onFresh(fresh);
  }, deps);
}

export function alertsEnabled(): boolean {
  return storedText(PREF_KEY) !== "off";
}

export function setAlertsEnabled(on: boolean) {
  storeText(PREF_KEY, on ? "on" : "off");
  if (on) {
    unlockAudio();
    if ("Notification" in window && Notification.permission === "default") Notification.requestPermission().catch(() => {});
  }
}

let audio: AudioContext | null = null;
/** Browsers only start audio from a user gesture, so the context is created on the first tap. */
export function unlockAudio() {
  try {
    audio = audio || new (window.AudioContext || (window as any).webkitAudioContext)();
    if (audio.state === "suspended") audio.resume().catch(() => {});
  } catch { audio = null; }
}

function chime(level: AlertLevel) {
  if (!audio || audio.state !== "running") return;
  const t0 = audio.currentTime;
  for (const [freq, at] of TONES[level]) {
    const osc = audio.createOscillator();
    const gain = audio.createGain();
    osc.frequency.value = freq;
    gain.gain.setValueAtTime(0, t0 + at);
    gain.gain.linearRampToValueAtTime(TONE_GAIN, t0 + at + 0.02);
    gain.gain.exponentialRampToValueAtTime(0.001, t0 + at + TONE_S);
    osc.connect(gain).connect(audio.destination);
    osc.start(t0 + at);
    osc.stop(t0 + at + TONE_S + 0.02);
  }
}

function systemNotify(text: string) {
  if (!("Notification" in window) || Notification.permission !== "granted") return;
  try { new Notification(BASE_TITLE, { body: text, tag: "hs-game", icon: "/apple-touch-icon.png" }); } catch { /* iOS without the installed app */ }
}

/**
 * Sound, vibration, a banner and an unread count in the tab title for new log lines that matter to
 * this player. Lines already in the log when the game opens never alert.
 */
export function useAlerts(view: any, role: Role, banner: (text: string) => void) {
  const unread = useRef(0);

  useEffect(() => {
    const first = () => unlockAudio();
    window.addEventListener("pointerdown", first, { once: true });
    const seen = () => {
      if (document.hidden) return;
      unread.current = 0;
      document.title = BASE_TITLE;
    };
    document.addEventListener("visibilitychange", seen);
    window.addEventListener("focus", seen);
    return () => {
      window.removeEventListener("pointerdown", first);
      document.removeEventListener("visibilitychange", seen);
      window.removeEventListener("focus", seen);
      document.title = BASE_TITLE;
    };
  }, []);

  useFreshLines(view, (fresh) => {
    const hits = fresh.map((e) => ({ e, level: classify(e, role) })).filter((x) => x.level);
    if (!hits.length || !alertsEnabled()) return;
    const level: AlertLevel = hits.some((x) => x.level === "urgent") ? "urgent" : "gentle";
    const lead = (hits.find((x) => x.level === "urgent") || hits[0]).e.text;
    chime(level);
    navigator.vibrate?.(VIBRATE[level]);
    if (document.hidden) {
      unread.current += hits.length;
      document.title = `(${unread.current}) ${BASE_TITLE}`;
      if (level === "urgent") systemNotify(lead);
    } else if (level === "urgent") {
      banner(lead);
    }
  }, [view, role]);
}
