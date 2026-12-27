import { useEffect, useState } from "react";
import { store, stored } from "./util";
import type { Move } from "./coach";

export type Gps = { sentAt: number | null; accuracy: number | null; problem: string | null };

const SEND_EVERY_MS = 10_000;
const STALE_MS = 60_000;
const WORST_ACCURACY_M = 250;      // a mast-only fix would put you in the wrong neighbourhood and spoil answers
const QUIET: Gps = { sentAt: null, accuracy: null, problem: null };

const PROBLEM: Record<number, string> = {
  1: "Location is blocked. Allow it for this site in your phone's settings, then try again.",
  2: "Your phone can't find where it is. Step outside or away from tall buildings.",
  3: "Still looking for GPS…",
};

const ago = (gps: Gps, now: number) => (gps.sentAt === null ? null : Math.round((now - gps.sentAt) / 1000));

export function gpsLine(gps: Gps, now = Date.now()): string {
  const s = ago(gps, now);
  const last = s === null ? "Not on the map yet." : `On the map ${s < 5 ? "just now" : `${s < 120 ? `${s} seconds` : `${Math.round(s / 60)} minutes`} ago`}${gps.accuracy === null ? "" : `, within ${Math.round(gps.accuracy)} m`}.`;
  return gps.problem ? `${gps.problem} ${last}` : last;
}

/** What a player using live GPS must sort out before anything else, if anything. */
export function gpsMove(sharing: boolean, gps: Gps, now = Date.now()): Move | null {
  if (!sharing) return { text: "This game uses live location. Turn it on, and keep this screen open while you play.", go: { label: "Turn on GPS", gps: true } };
  if (gps.sentAt !== null && now - gps.sentAt > STALE_MS) return { text: `Your spot on the map is out of date. ${gpsLine(gps, now)}` };
  return gps.sentAt === null && gps.problem ? { text: gps.problem } : null;
}

/** Shares this phone's position while `live`. The choice survives a reload; coming back to the app sends a fresh fix at once. */
export function useGps(key: string, live: boolean, send: (cmd: Record<string, unknown>) => Promise<unknown>) {
  const [wanted, setWanted] = useState(() => stored(key, false));
  const [gps, setGps] = useState<Gps>(QUIET);
  const setSharing = (on: boolean) => { store(key, on); setWanted(on); };
  const on = wanted && live;

  useEffect(() => {
    if (!on) { setGps(QUIET); return; }
    if (!window.isSecureContext || !("geolocation" in navigator)) {
      setGps({ ...QUIET, problem: "GPS needs the https link. Ask the host to press “Let friends join from anywhere”." });
      return;
    }
    let lock: any = null, watch = 0, gone = false, sending = false;
    let newest: GeolocationPosition | null = null;
    const problem = (text: string) => { if (!gone) setGps((g) => ({ ...g, problem: text })); };
    const failed = (e: GeolocationPositionError) => problem(PROBLEM[e.code] || e.message);
    const options = { enableHighAccuracy: true, maximumAge: 5000, timeout: 30_000 };
    const sendNewest = () => {
      if (!newest || sending || gone) return;
      const { longitude: lon, latitude: lat, accuracy } = newest.coords;
      sending = true;
      send({ type: "set_position", lon, lat })
        .then(() => { newest = null; if (!gone) setGps({ sentAt: Date.now(), accuracy, problem: null }); })
        .catch((e) => problem(e instanceof Error ? `${e.message}.` : "Not sent."))
        .finally(() => { sending = false; });
    };
    let first = true;
    const fix = (p: GeolocationPosition) => {
      if (p.coords.accuracy > WORST_ACCURACY_M) return problem("GPS signal is weak.");
      newest = p;
      if (first) { first = false; sendNewest(); }
    };
    // A phone lying still reports nothing new, so ask it: "hasn't moved" must not look like "lost".
    const beat = window.setInterval(() => {
      if (newest) sendNewest();
      else navigator.geolocation.getCurrentPosition((p) => { fix(p); sendNewest(); }, failed, options);
    }, SEND_EVERY_MS);
    // Phones drop both the screen lock and the GPS watch when another app is opened, so both start again here.
    const wake = () => {
      if (document.hidden) return;
      first = true;
      navigator.geolocation.clearWatch(watch);
      watch = navigator.geolocation.watchPosition(fix, failed, options);
      (navigator as any).wakeLock?.request("screen").then((l: any) => { if (gone) l.release(); else lock = l; }).catch(() => { /* low battery */ });
    };
    wake();
    document.addEventListener("visibilitychange", wake);
    return () => {
      gone = true;
      window.clearInterval(beat);
      document.removeEventListener("visibilitychange", wake);
      navigator.geolocation.clearWatch(watch);
      lock?.release();
    };
  }, [on]);
  return [on, setSharing, gps] as const;
}
