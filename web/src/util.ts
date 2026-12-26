export function dur(s: number): string {
  s = Math.max(0, Math.floor(s));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = s % 60;
  return h ? `${h}:${String(m).padStart(2, "0")}:${String(x).padStart(2, "0")}` : `${m}:${String(x).padStart(2, "0")}`;
}
export function clockTime(s: number): string {
  // game time as a station clock HH:MM from a nominal 09:00 start
  const t = 9 * 3600 + Math.floor(s);
  const h = Math.floor(t / 3600) % 24, m = Math.floor((t % 3600) / 60);
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
}
export function teamOf(view: any, id: string) { return view.teams.find((t: any) => t.id === id); }
/** How the show names a team: the lone player's name, or the line name without " Line". */
export const whoOf = (t: any) => (t.players.length === 1 ? t.players[0].name : t.name.replace(/ Line$/, ""));
export const CATEGORY_LABEL: Record<string, string> = {
  matching: "Matching", measuring: "Measuring", radar: "Radar", thermometer: "Thermometer", tentacles: "Tentacles", weather: "Weather", photo: "Photo",
};
export const CAT_COLOR: Record<string, string> = {
  matching: "#9b2f45", measuring: "#3f7a5a", thermometer: "#d89a2b", radar: "#c9652a", tentacles: "#6a4f86", weather: "#2f6fb0", photo: "#4f8fb0",
};
export const CATEGORY_FORM: Record<string, string> = {
  matching: "Form 1", measuring: "Form 2", radar: "Form 3", thermometer: "Form 4", tentacles: "Form 5", photo: "Form 6", weather: "Form 7",
};
export function haversine(a: number[], b: number[]) {
  const R = 6371000, toR = Math.PI / 180;
  const dLat = (b[1] - a[1]) * toR, dLon = (b[0] - a[0]) * toR;
  const s = Math.sin(dLat / 2) ** 2 + Math.cos(a[1] * toR) * Math.cos(b[1] * toR) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(s));
}
export function destination(from: number[], bearingDeg: number, meters: number): number[] {
  const R = 6371000, br = (bearingDeg * Math.PI) / 180, dr = meters / R;
  const lat1 = (from[1] * Math.PI) / 180, lon1 = (from[0] * Math.PI) / 180;
  const lat2 = Math.asin(Math.sin(lat1) * Math.cos(dr) + Math.cos(lat1) * Math.sin(dr) * Math.cos(br));
  const lon2 = lon1 + Math.atan2(Math.sin(br) * Math.sin(dr) * Math.cos(lat1), Math.cos(dr) - Math.sin(lat1) * Math.sin(lat2));
  return [(((lon2 * 180) / Math.PI + 540) % 360) - 180, (lat2 * 180) / Math.PI];
}
export function bearingDeg(a: number[], b: number[]): number {
  const r = Math.PI / 180;
  const y = Math.sin((b[0] - a[0]) * r) * Math.cos(b[1] * r);
  const x = Math.cos(a[1] * r) * Math.sin(b[1] * r) - Math.sin(a[1] * r) * Math.cos(b[1] * r) * Math.cos((b[0] - a[0]) * r);
  return (Math.atan2(y, x) * 180 / Math.PI + 360) % 360;
}
/** Perpendicular through the midpoint. This is the line a thermometer cuts on. */
export function cutLine(start: number[], end: number[], reach = 25000): number[][] {
  const mid = destination(start, bearingDeg(start, end), haversine(start, end) / 2);
  const br = bearingDeg(start, end);
  return [destination(mid, br - 90, reach), destination(mid, br + 90, reach)];
}
export function fmtDist(m: number, units: string) {
  if (units === "us") { const mi = m / 1609.344; return mi < 0.2 ? `${Math.round(m / 0.3048)} ft` : `${mi.toFixed(mi < 10 ? 2 : 1)} mi`; }
  return m < 1000 ? `${Math.round(m)} m` : `${(m / 1000).toFixed(m < 10000 ? 2 : 1)} km`;
}

/** Bus routes and bus-only stops are only part of the game in rail + bus mode. */
export function mapQuery(travelMode: string) {
  return travelMode === "transit_bus" ? "" : "?modes=train,light_rail,subway";
}
export function isHost(view: { host?: string; real_pid?: string; me?: { id?: string } }) {
  return view.real_pid === view.host || view.me?.id === view.host;
}

export function toggleKey(keys: string[], key: string) {
  return keys.includes(key) ? keys.filter((k) => k !== key) : [...keys, key];
}

export function forTravelMode(d: any, travelMode: string) {
  if (!d || travelMode === "transit_bus") return d;
  return { ...d, hash: `${d.hash}:rail`, lines: d.lines.filter((l: any) => l.mode !== "bus"),
           stations: d.stations.filter((s: any) => !(s.modes || []).every((m: string) => m === "bus")) };
}
