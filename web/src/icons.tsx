import { useId } from "react";

// Small line icons in the atlas style (24×24, stroke = currentColor).
const P = (d: string) => <path d={d} fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />;

export const Icon: Record<string, JSX.Element> = {
  ask: <svg viewBox="0 0 24 24">{P("M9.2 9a2.9 2.9 0 1 1 4 2.7c-.8.4-1.2 1-1.2 1.8v.5")}<circle cx="12" cy="17.2" r="1" fill="currentColor" />{P("M12 2.8a9.2 9.2 0 1 0 0 18.4 9.2 9.2 0 0 0 0-18.4z")}</svg>,
  answer: <svg viewBox="0 0 24 24">{P("M3.5 6.5h17v11h-17z")}{P("M3.5 7l8.5 6 8.5-6")}</svg>,
  cards: <svg viewBox="0 0 24 24">{P("M4 7.5h16v9H4z")}{P("M8 7.5v9")}<circle cx="4" cy="12" r="1.6" fill="currentColor" /><circle cx="20" cy="12" r="1.6" fill="currentColor" /></svg>,
  curses: <svg viewBox="0 0 24 24">{P("M4 5.5h12l4 4v9H4z")}<circle cx="15" cy="15" r="3.2" fill="currentColor" opacity=".25" />{P("M15 13v4M13 15h4")}</svg>,
  team: <svg viewBox="0 0 24 24">{P("M12 3l2.4 6.6L21 12l-6.6 2.4L12 21l-2.4-6.6L3 12l6.6-2.4z")}<circle cx="12" cy="12" r="1.4" fill="currentColor" /></svg>,
  draw: <svg viewBox="0 0 24 24">{P("M4 20l1-4.2L16.5 4.3a2 2 0 0 1 2.9 0l.3.3a2 2 0 0 1 0 2.9L8.2 19z")}{P("M14.5 6.3l3.2 3.2")}</svg>,
  log: <svg viewBox="0 0 24 24">{P("M5 4.5h11.5a2 2 0 0 1 2 2V20H7a2 2 0 0 1-2-2z")}{P("M5 18a2 2 0 0 1 2-2h11.5M9 8.5h6M9 11.5h5")}</svg>,
  times: <svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8.5" fill="none" stroke="currentColor" strokeWidth="1.8" />{P("M12 7.5V12l3 2")}</svg>,
  results: <svg viewBox="0 0 24 24">{P("M6 3.5h12v17H6z")}<circle cx="12" cy="10" r="3.2" />{P("M9 16h6")}</svg>,
  board: <svg viewBox="0 0 24 24">{P("M3 5h18v14H3z")}{P("M6 8h5v6H6zM14 8h4v3h-4zM14 14h4")}<circle cx="8.5" cy="8" r="1.1" fill="currentColor" /><circle cx="16" cy="8" r="1.1" fill="currentColor" /></svg>,
  layers: <svg viewBox="0 0 24 24">{P("M12 4l8.5 4.5L12 13 3.5 8.5z")}{P("M3.5 12.5L12 17l8.5-4.5M3.5 16.5L12 21l8.5-4.5")}</svg>,
  pin: <svg viewBox="0 0 24 24">{P("M12 21s-6.5-6-6.5-11a6.5 6.5 0 0 1 13 0c0 5-6.5 11-6.5 11z")}<circle cx="12" cy="10" r="2.2" /></svg>,
  line: <svg viewBox="0 0 24 24">{P("M4 18l5-7 5 4 6-9")}<circle cx="4" cy="18" r="1.5" fill="currentColor" /><circle cx="20" cy="6" r="1.5" fill="currentColor" /></svg>,
  area: <svg viewBox="0 0 24 24">{P("M5 7l8-3 6 6-3 9-10-2z")}</svg>,
  circle: <svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8" fill="none" stroke="currentColor" strokeWidth="1.8" />{P("M12 12h8")}<circle cx="12" cy="12" r="1.3" fill="currentColor" /></svg>,
  free: <svg viewBox="0 0 24 24">{P("M3.5 16c3-6 5 3 8-2s3-8 5-6 1 6 4 4")}</svg>,
  measure: <svg viewBox="0 0 24 24">{P("M3 15.5L15.5 3 21 8.5 8.5 21z")}{P("M7 11.5l2 2M10 8.5l2 2M13 5.5l2 2")}</svg>,
  erase: <svg viewBox="0 0 24 24">{P("M8.5 20H20M4.6 14.6l8.8-8.8a2 2 0 0 1 2.8 0l2.9 2.9a2 2 0 0 1 0 2.8L12 18.6a2 2 0 0 1-1.4.6H8.3z")}{P("M9 10.2l5.3 5.3")}</svg>,
  eye: <svg viewBox="0 0 24 24">{P("M2.5 12s3.5-6.5 9.5-6.5S21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z")}<circle cx="12" cy="12" r="2.8" /></svg>,
  locate: <svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="6.5" fill="none" stroke="currentColor" strokeWidth="1.8" /><circle cx="12" cy="12" r="2" fill="currentColor" />{P("M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3")}</svg>,
  gear: <svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="3" fill="none" stroke="currentColor" strokeWidth="1.8" />{P("M12 3v2.5M12 18.5V21M3 12h2.5M18.5 12H21M5.6 5.6l1.8 1.8M16.6 16.6l1.8 1.8M5.6 18.4l1.8-1.8M16.6 7.4l1.8-1.8")}</svg>,
  close: <svg viewBox="0 0 24 24">{P("M6 6l12 12M18 6L6 18")}</svg>,
  matching: <svg viewBox="0 0 24 24"><circle cx="8.5" cy="12" r="5" fill="none" stroke="currentColor" strokeWidth="1.8" /><circle cx="15.5" cy="12" r="5" fill="none" stroke="currentColor" strokeWidth="1.8" /></svg>,
  measuring: <svg viewBox="0 0 24 24">{P("M3 12h18M3 9v6M21 9v6M8 11v2M12 10v4M16 11v2")}</svg>,
  radar: <svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8.5" fill="none" stroke="currentColor" strokeWidth="1.8" /><circle cx="12" cy="12" r="4.5" fill="none" stroke="currentColor" strokeWidth="1.4" />{P("M12 12l6-6")}</svg>,
  thermometer: <svg viewBox="0 0 24 24">{P("M10 13.5V5a2 2 0 0 1 4 0v8.5a4 4 0 1 1-4 0z")}<circle cx="12" cy="17" r="1.8" fill="currentColor" /></svg>,
  tentacles: <svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="2" fill="currentColor" />{P("M12 12c-3-1-5-4-5-7M12 12c3-1 5-4 5-7M12 12c-4 1-6 3-7 6M12 12c4 1 6 3 7 6M12 12v8")}</svg>,
  photo: <svg viewBox="0 0 24 24">{P("M4 7.5h3l1.5-2h7L17 7.5h3v11H4z")}<circle cx="12" cy="13" r="3.4" fill="none" stroke="currentColor" strokeWidth="1.8" /></svg>,
  weather: <svg viewBox="0 0 24 24"><circle cx="9" cy="8" r="3" fill="none" stroke="currentColor" strokeWidth="1.8" />{P("M9 2.5v1.2M3.5 8h1.2M5.1 4.1l.9.9M12.9 4.1l-.9.9M7.5 19h9a3.5 3.5 0 0 0 .4-7 5 5 0 0 0-9.6 1.2A3 3 0 0 0 7.5 19z")}</svg>,
};

// Question glyphs (white on the category colour). Original drawings.
const G = (d: string) => <path d={d} fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />;
export const QGlyph: Record<string, JSX.Element> = {
  airport: <svg viewBox="0 0 24 24">{G("M12 3v7l8 4v2l-8-2v4l3 2v1.5l-3-1-3 1V20l3-2v-4l-8 2v-2l8-4V3a1 1 0 0 1 2 0z")}</svg>,
  transit_line: <svg viewBox="0 0 24 24">{G("M7 4h10a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2zM5 11h14M8 17l-2 3M16 17l2 3")}<circle cx="8.5" cy="14" r="1" fill="currentColor" /><circle cx="15.5" cy="14" r="1" fill="currentColor" /></svg>,
  station_name_length: <svg viewBox="0 0 24 24">{G("M3 17l3-10 3 10M4 14h4M11 7h3a2 2 0 0 1 0 4h-3V7zm0 4h3.5a2 2 0 0 1 0 4H11v-4M21 8a3.5 3.5 0 1 0 0 7")}</svg>,
  admin: <svg viewBox="0 0 24 24">{G("M5 6l5-2 4 3 5-1-1 6 2 4-6 3-4-2-5 1 1-5z")}</svg>,
  admin_border: <svg viewBox="0 0 24 24"><path d="M5 6l5-2 4 3 5-1-1 6 2 4-6 3-4-2-5 1 1-5z" fill="none" stroke="currentColor" strokeWidth="2" strokeDasharray="2.5 2.5" /></svg>,
  park: <svg viewBox="0 0 24 24">{G("M12 3l5 7h-3l4 6H6l4-6H7zM12 16v5")}</svg>,
  amusement_park: <svg viewBox="0 0 24 24"><circle cx="12" cy="10" r="6.5" fill="none" stroke="currentColor" strokeWidth="2" />{G("M12 3.5v13M5.5 10h13M7.4 5.4l9.2 9.2M16.6 5.4l-9.2 9.2M9 21l3-4.5 3 4.5")}</svg>,
  zoo: <svg viewBox="0 0 24 24"><ellipse cx="12" cy="16" rx="4.5" ry="3.8" fill="currentColor" /><circle cx="6" cy="10.5" r="2" fill="currentColor" /><circle cx="18" cy="10.5" r="2" fill="currentColor" /><circle cx="9.5" cy="6.5" r="2" fill="currentColor" /><circle cx="14.5" cy="6.5" r="2" fill="currentColor" /></svg>,
  aquarium: <svg viewBox="0 0 24 24">{G("M3 12c3-4 8-5 12-2l4-3v10l-4-3c-4 3-9 2-12-2z")}<circle cx="8" cy="11.3" r="1" fill="currentColor" /></svg>,
  golf_course: <svg viewBox="0 0 24 24">{G("M8 21V3l9 4-9 4M4 21h12")}</svg>,
  museum: <svg viewBox="0 0 24 24">{G("M3 9l9-5 9 5zM5 9v9M9.5 9v9M14.5 9v9M19 9v9M3 20h18")}</svg>,
  movie_theater: <svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8.5" fill="none" stroke="currentColor" strokeWidth="2" /><circle cx="12" cy="7.5" r="1.8" fill="currentColor" /><circle cx="12" cy="16.5" r="1.8" fill="currentColor" /><circle cx="7.5" cy="12" r="1.8" fill="currentColor" /><circle cx="16.5" cy="12" r="1.8" fill="currentColor" /></svg>,
  hospital: <svg viewBox="0 0 24 24">{G("M4 4h16v16H4z")}<path d="M10 7h4v3h3v4h-3v3h-4v-3H7v-4h3z" fill="currentColor" /></svg>,
  library: <svg viewBox="0 0 24 24">{G("M4 5c3-1 6-1 8 1 2-2 5-2 8-1v13c-3-1-6-1-8 1-2-2-5-2-8-1zM12 6v13")}</svg>,
  consulate: <svg viewBox="0 0 24 24">{G("M6 21V3M6 4h11l-2 3.5L17 11H6")}</svg>,
  mountain: <svg viewBox="0 0 24 24">{G("M2 19l7-12 4 6 2.5-3L22 19z")}</svg>,
  landmark: <svg viewBox="0 0 24 24">{G("M12 2l1.8 4.2 4.5.4-3.4 3 1 4.4L12 11.8 8.1 14l1-4.4-3.4-3 4.5-.4zM8 21h8M10 21v-4h4v4")}</svg>,
  stadium: <svg viewBox="0 0 24 24"><ellipse cx="12" cy="12" rx="9" ry="6" fill="none" stroke="currentColor" strokeWidth="2" /><ellipse cx="12" cy="12" rx="4.5" ry="2.5" fill="none" stroke="currentColor" strokeWidth="2" /></svg>,
  university: <svg viewBox="0 0 24 24">{G("M2 9l10-5 10 5-10 5zM6 11v5c3 2.5 9 2.5 12 0v-5M22 9v6")}</svg>,
  place_of_worship: <svg viewBox="0 0 24 24">{G("M12 3v3M10.5 4.5h3M6 21v-9a6 6 0 0 1 12 0v9zM4 21h16M12 21v-4")}</svg>,
  fire_station: <svg viewBox="0 0 24 24">{G("M12 21a6 6 0 0 1-6-6c0-4 3-5.5 3.5-9.5C12 7 13 9.5 13 11c1-.5 1.8-1.8 2-3 2 1.8 3 4.3 3 7a6 6 0 0 1-6 6zM10 18a2 2 0 0 0 4 0c0-1.5-2-3-2-3s-2 1.5-2 3z")}</svg>,
  police: <svg viewBox="0 0 24 24">{G("M12 3l7.5 3v5.5c0 4.6-3.2 8.2-7.5 9.5-4.3-1.3-7.5-4.9-7.5-9.5V6zM12 8.5l1.1 2.3 2.4.3-1.8 1.7.5 2.4-2.2-1.2-2.2 1.2.5-2.4-1.8-1.7 2.4-.3z")}</svg>,
  post_office: <svg viewBox="0 0 24 24">{G("M3.5 6.5h17v11h-17zM3.5 7l8.5 6 8.5-6")}</svg>,
  power_plant: <svg viewBox="0 0 24 24">{G("M3 21V11l5 3v-3l5 3V5h3v16zM2 21h20M13 10l-1.5 3h2.5L12.5 16")}</svg>,
  substation: <svg viewBox="0 0 24 24">{G("M13.5 2.5L5 13.5h6l-1.5 8 8.5-11h-6z")}</svg>,
  water_treatment: <svg viewBox="0 0 24 24">{G("M12 3s4.5 5 4.5 8.5a4.5 4.5 0 0 1-9 0C7.5 8 12 3 12 3zM3 19c2 0 2-1.5 4.5-1.5S9.5 19 12 19s2.5-1.5 4.5-1.5S19 19 21 19")}</svg>,
  dam: <svg viewBox="0 0 24 24">{G("M9 4h4l3 16H6zM3 8c1.3 0 1.3-1 2.6-1M3 12c1.4 0 1.4-1 2.8-1M17.5 15c1.2 0 1.2 1 2.5 1s1.2-1 2-1M17 19c1.3 0 1.3 1 2.6 1s1.3-1 2.4-1")}</svg>,
  landfill: <svg viewBox="0 0 24 24">{G("M2 20c3-7 6-10 10-10s7 3 10 10zM9 6h6M10 6l.5-2h3l.5 2M10.5 6l.5 4M13.5 6l-.5 4")}</svg>,
  freeway: <svg viewBox="0 0 24 24">{G("M8 3L4 21M16 3l4 18M12 4v3M12 10.5v3M12 17v3")}</svg>,
  power_line: <svg viewBox="0 0 24 24">{G("M12 2.5L7 21.5M12 2.5l5 19M5 7h14M6.5 11.5h11M8.6 16l6.8-4.5M15.4 16L8.6 11.5")}</svg>,
  temperature: <svg viewBox="0 0 24 24">{G("M10 13.5V5a2 2 0 0 1 4 0v8.5a4 4 0 1 1-4 0zM12 9v8M16.5 6h2M16.5 9h2")}</svg>,
  wind: <svg viewBox="0 0 24 24">{G("M3 9h11a3 3 0 1 0-3-3M3 13h15a3 3 0 1 1-3 3M3 17h7")}</svg>,
  humidity: <svg viewBox="0 0 24 24">{G("M12 3s6 6.5 6 11a6 6 0 0 1-12 0c0-4.5 6-11 6-11zM9.5 14.5a2.5 2.5 0 0 0 2.5 2.5")}</svg>,
  cloud: <svg viewBox="0 0 24 24">{G("M7 18h10a4 4 0 0 0 .5-8 6 6 0 0 0-11.4 1.5A3.3 3.3 0 0 0 7 18z")}</svg>,
  uv: <svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="4" fill="none" stroke="currentColor" strokeWidth="2" />{G("M12 2.5v2.5M12 19v2.5M2.5 12H5M19 12h2.5M5.3 5.3l1.8 1.8M16.9 16.9l1.8 1.8M5.3 18.7l1.8-1.8M16.9 7.1l1.8-1.8")}</svg>,
  rain: <svg viewBox="0 0 24 24">{G("M7 14h10a3.6 3.6 0 0 0 .4-7.2 5.4 5.4 0 0 0-10.3 1.3A3 3 0 0 0 7 14zM8 17l-1 2.5M12 17l-1 2.5M16 17l-1 2.5")}</svg>,
  pressure: <svg viewBox="0 0 24 24">{G("M4.5 17a8.5 8.5 0 1 1 15 0M12 13.5l4-4.5M7.5 12.5h1M15.5 12.5h1M12 8V7")}<circle cx="12" cy="14" r="1.6" fill="currentColor" /></svg>,
  aqi: <svg viewBox="0 0 24 24">{G("M3 8h10a2.5 2.5 0 1 0-2.5-2.5M3 12h15a2.5 2.5 0 1 1-2.5 2.5M3 16h6")}<circle cx="18" cy="6" r="1.2" fill="currentColor" /><circle cx="13" cy="18.5" r="1.2" fill="currentColor" /></svg>,
  density: <svg viewBox="0 0 24 24"><circle cx="8" cy="8" r="2.4" fill="none" stroke="currentColor" strokeWidth="2" /><circle cx="16" cy="8" r="2.4" fill="none" stroke="currentColor" strokeWidth="2" />{G("M3.5 19v-1.5A4.5 4.5 0 0 1 8 13a4.5 4.5 0 0 1 4 2.4A4.5 4.5 0 0 1 16 13a4.5 4.5 0 0 1 4.5 4.5V19")}</svg>,
  sea_level: <svg viewBox="0 0 24 24">{G("M3 15l5-8 3 4 2-2.5L18 15M2 19c2 0 2-1.6 4-1.6S8 19 10 19s2-1.6 4-1.6 2 1.6 4 1.6 2-1.6 4-1.6")}</svg>,
  coastline: <svg viewBox="0 0 24 24">{G("M3 9c2 0 2-2 4.5-2S9.5 9 12 9s2.5-2 4.5-2S19 9 21 9M3 14c2 0 2-2 4.5-2s2 2 4.5 2 2.5-2 4.5-2 2.5 2 4.5 2M3 19c2 0 2-2 4.5-2s2 2 4.5 2 2.5-2 4.5-2 2.5 2 4.5 2")}</svg>,
  water: <svg viewBox="0 0 24 24">{G("M12 3s6 6.5 6 11a6 6 0 0 1-12 0c0-4.5 6-11 6-11z")}</svg>,
  rail_station: <svg viewBox="0 0 24 24">{G("M8 3h8a3 3 0 0 1 3 3v8a3 3 0 0 1-3 3H8a3 3 0 0 1-3-3V6a3 3 0 0 1 3-3zM5 10h14M9 21l-1.5-3M15 21l1.5-3")}<circle cx="9" cy="13.5" r="1" fill="currentColor" /><circle cx="15" cy="13.5" r="1" fill="currentColor" /></svg>,
  thermometer: <svg viewBox="0 0 24 24">{G("M10 13.5V5a2 2 0 0 1 4 0v8.5a4 4 0 1 1-4 0z")}<circle cx="12" cy="17" r="1.8" fill="currentColor" /></svg>,
  photo: <svg viewBox="0 0 24 24">{G("M4 7.5h3l1.5-2h7L17 7.5h3v11H4z")}<circle cx="12" cy="13" r="3.4" fill="none" stroke="currentColor" strokeWidth="2" /></svg>,
};

export function qGlyph(q: any): JSX.Element | null {
  if (q.category === "photo") return QGlyph.photo;
  if (q.category === "thermometer") return QGlyph.thermometer;
  if (q.kind === "admin") return QGlyph.admin;
  if (q.kind === "admin_border") return QGlyph.admin_border;
  if (q.kind === "infra_line") return QGlyph[q.layer] || null;
  if (q.kind === "poi" && QGlyph[q.layer]) return QGlyph[q.layer];
  if (q.kind === "poi" && q.custom) {   // card-maker place: map pin with a shop awning
    const c = String(q.layer).replace(/^cat_/, "");
    return QGlyph[c] || <svg viewBox="0 0 24 24"><path d="M12 22s7-6.6 7-12a7 7 0 1 0-14 0c0 5.4 7 12 7 12z" fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round" /><path d="M8.5 9h7M9 9l.8-3h4.4l.8 3M9.5 9v3h5V9" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" /></svg>;
  }
  if (q.kind === "poi") return null;
  return QGlyph[q.kind] || null;
}

/** App mark: an original map-pin with three route stripes. */
export function AppMark({ size = 40 }: { size?: number }) {
  const clip = useId();
  return (
    <svg width={size} height={size} viewBox="0 0 48 48" aria-hidden="true">
      <defs><clipPath id={clip}><rect x=".5" y=".5" width="47" height="47" rx="10" /></clipPath></defs>
      <rect x=".5" y=".5" width="47" height="47" rx="10" fill="#eef3f8" />
      <g clipPath={`url(#${clip})`} fill="none" strokeWidth="4.6">
        <path d="M-2 29C10 21 17 25 25 21S39 11 50 5" stroke="#9cc7e4" />
        <path d="M-2 34.5C10 26.5 17 30.5 25 26.5S39 16.5 50 10.5" stroke="#4f86b8" />
        <path d="M-2 40C10 32 17 36 25 32S39 22 50 16" stroke="#a8324a" />
      </g>
      <rect x="1.75" y="1.75" width="44.5" height="44.5" rx="8.75" fill="none" stroke="#1e2a3a" strokeWidth="2.5" />
      <path d="M24 40.5s-11-10.6-11-19.5a11 11 0 0 1 22 0c0 8.9-11 19.5-11 19.5z" fill="#1e2a3a" stroke="#eef3f8" strokeWidth="2" strokeLinejoin="round" />
      <circle cx="24" cy="21" r="4.4" fill="#9cc7e4" />
    </svg>
  );
}
