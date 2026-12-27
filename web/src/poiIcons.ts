import type { Map as MLMap } from "maplibre-gl";

export interface PoiStyle {
  label: string;
  color: string;
  /** SVG elements in a 24×24 viewBox, drawn in white on the badge colour. */
  svg: string;
}

const p = (d: string) => `<path d="${d}" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>`;

export const POI_STYLES: Record<string, PoiStyle> = {
  park: { label: "Park", color: "#2f7d4a", svg: p("M12 3l5 7h-3l4 6H6l4-6H7zM12 16v5") },
  mountain: { label: "Mountain", color: "#5e6d50", svg: p("M2 19l7-12 4 6 2.5-3L22 19z") },
  golf_course: { label: "Golf course", color: "#498a4a", svg: p("M8 21V3l9 4-9 4M4 21h12") },
  zoo: { label: "Zoo", color: "#5b7a3a", svg: `<ellipse cx="12" cy="16" rx="4.5" ry="3.8" fill="#fff"/><circle cx="6" cy="10.5" r="2" fill="#fff"/><circle cx="18" cy="10.5" r="2" fill="#fff"/><circle cx="9.5" cy="6.5" r="2" fill="#fff"/><circle cx="14.5" cy="6.5" r="2" fill="#fff"/>` },
  aquarium: { label: "Aquarium", color: "#1f6f8b", svg: p("M3 12c3-4 8-5 12-2l4-3v10l-4-3c-4 3-9 2-12-2z") + `<circle cx="8" cy="11.3" r="1.2" fill="#fff"/>` },
  amusement_park: { label: "Amusement park", color: "#b5527a", svg: `<circle cx="12" cy="10" r="6.5" fill="none" stroke="#fff" stroke-width="2"/>` + p("M12 3.5v13M5.5 10h13M9 21l3-4.5 3 4.5") },
  airport: { label: "Airport", color: "#2d5f9a", svg: p("M12 3v7l8 4v2l-8-2v4l3 2v1.5l-3-1-3 1V20l3-2v-4l-8 2v-2l8-4V3a1 1 0 0 1 2 0z") },
  bridge: { label: "Bridge", color: "#5e6b7a", svg: p("M2 15h20M4 15v4M20 15v4M4 15c2.5-6 13.5-6 16 0M9 11v4M15 11v4") },
  hospital: { label: "Hospital", color: "#b33a3a", svg: p("M4 4h16v16H4z") + `<path d="M10 7h4v3h3v4h-3v3h-4v-3H7v-4h3z" fill="#fff"/>` },
  fire_station: { label: "Fire station", color: "#c2442c", svg: p("M12 21a6 6 0 0 1-6-6c0-4 3-5.5 3.5-9.5C12 7 13 9.5 13 11c1-.5 1.8-1.8 2-3 2 1.8 3 4.3 3 7a6 6 0 0 1-6 6z") },
  police: { label: "Police station", color: "#294f82", svg: p("M12 3l7.5 3v5.5c0 4.6-3.2 8.2-7.5 9.5-4.3-1.3-7.5-4.9-7.5-9.5V6z") },
  post_office: { label: "Post office", color: "#346598", svg: p("M3.5 6.5h17v11h-17zM3.5 7l8.5 6 8.5-6") },
  power_plant: { label: "Power plant", color: "#c47a1c", svg: p("M13.5 2.5L5 13.5h6l-1.5 8 8.5-11h-6z") },
  substation: { label: "Electrical substation", color: "#b8861e", svg: p("M13.5 2.5L5 13.5h6l-1.5 8 8.5-11h-6z") },
  water_treatment: { label: "Water treatment plant", color: "#1d7a94", svg: p("M12 3s4.5 5 4.5 8.5a4.5 4.5 0 0 1-9 0C7.5 8 12 3 12 3zM3 19c2 0 2-1.5 4.5-1.5S9.5 19 12 19s2.5-1.5 4.5-1.5S19 19 21 19") },
  dam: { label: "Dam", color: "#2a6f8f", svg: p("M9 4h4l3 16H6zM3 10c1.3 0 1.3-1 2.6-1M17.5 16c1.2 0 1.2 1 2.5 1s1.2-1 2-1") },
  landfill: { label: "Landfill", color: "#7a5c3a", svg: p("M2 20c3-7 6-10 10-10s7 3 10 10zM9 6h6M10 6l.5-2h3l.5 2") },
  museum: { label: "Museum", color: "#7d5438", svg: p("M3 9l9-5 9 5zM5 9v9M9.5 9v9M14.5 9v9M19 9v9M3 20h18") },
  library: { label: "Library", color: "#6d4c7d", svg: p("M4 5c3-1 6-1 8 1 2-2 5-2 8-1v13c-3-1-6-1-8 1-2-2-5-2-8-1zM12 6v13") },
  movie_theater: { label: "Movie theater", color: "#8c4a6b", svg: `<circle cx="12" cy="12" r="8.5" fill="none" stroke="#fff" stroke-width="2"/><circle cx="12" cy="7.5" r="1.8" fill="#fff"/><circle cx="12" cy="16.5" r="1.8" fill="#fff"/><circle cx="7.5" cy="12" r="1.8" fill="#fff"/><circle cx="16.5" cy="12" r="1.8" fill="#fff"/>` },
  consulate: { label: "Consulate", color: "#4b5f82", svg: p("M6 21V3M6 4h11l-2 3.5L17 11H6") },
  landmark: { label: "Landmark", color: "#9e6b24", svg: p("M12 3l2.2 4.8 5.3.5-4 3.6 1.2 5.2L12 14.5 7.3 17.1l1.2-5.2-4-3.6 5.3-.5z") },
  stadium: { label: "Stadium", color: "#3d735c", svg: `<ellipse cx="12" cy="12" rx="9" ry="6" fill="none" stroke="#fff" stroke-width="2"/><ellipse cx="12" cy="12" rx="4.5" ry="2.5" fill="none" stroke="#fff" stroke-width="2"/>` },
  university: { label: "University", color: "#4a5d8a", svg: p("M2 9l10-5 10 5-10 5zM6 11v5c3 2.5 9 2.5 12 0v-5") },
  place_of_worship: { label: "Place of worship", color: "#735a82", svg: p("M12 3v3M10.5 4.5h3M6 21v-9a6 6 0 0 1 12 0v9zM4 21h16") },
  restaurant: { label: "Restaurant", color: "#b5632a", svg: p("M7 3v7a2.5 2.5 0 0 0 5 0V3M9.5 3v18M16 3v8h3V3M17.5 11v10") },
  custom: { label: "Custom place", color: "#6a4f86", svg: p("M12 21s6.5-6 6.5-11a6.5 6.5 0 1 0-13 0c0 5 6.5 11 6.5 11z") + `<circle cx="12" cy="10" r="2.2" fill="#fff"/>` },
  default: { label: "Place", color: "#b0822a", svg: `<circle cx="12" cy="12" r="5" fill="#fff"/>` },
};

export function poiIconKey(layer: string, custom?: boolean): string {
  if (POI_STYLES[layer]) return layer;
  const bare = layer.replace(/^cat_/, "");
  if (POI_STYLES[bare]) return bare;
  return custom ? "custom" : "default";
}

export function poiLabel(layer: string, metaLabel?: string): string {
  if (metaLabel) return metaLabel;
  const k = poiIconKey(layer);
  if (k !== "default" && k !== "custom") return POI_STYLES[k].label;
  return layer.replace(/^cat_/, "").replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
}

/** 44×44 circular atlas badge SVG (2× for pixelRatio 2). */
export function poiBadgeSvg(key: string): string {
  const s = POI_STYLES[key] || POI_STYLES.default;
  return `<svg xmlns="http://www.w3.org/2000/svg" width="44" height="44" viewBox="0 0 44 44">`
    + `<circle cx="22" cy="22" r="19" fill="${s.color}" stroke="#ffffff" stroke-width="3"/>`
    + `<g transform="translate(10 10)">${s.svg}</g></svg>`;
}

function fallbackBadge(color: string) {
  const s = 44, c = document.createElement("canvas");
  c.width = c.height = s;
  const g = c.getContext("2d")!;
  g.beginPath(); g.arc(22, 22, 18, 0, Math.PI * 2); g.fillStyle = color; g.fill();
  g.lineWidth = 3; g.strokeStyle = "#ffffff"; g.stroke();
  return g.getImageData(0, 0, s, s);
}

/** Register circular POI badge sprites on a MapLibre instance. */
export function registerPoiIcons(m: MLMap) {
  for (const [key, style] of Object.entries(POI_STYLES)) {
    const id = `poi-${key}`;
    if (!m.hasImage(id)) m.addImage(id, fallbackBadge(style.color), { pixelRatio: 2 });
    const img = new Image(44, 44);
    img.onload = () => {
      try {
        if (m.hasImage(id)) m.updateImage(id, img);
        else m.addImage(id, img, { pixelRatio: 2 });
        m.triggerRepaint();
      } catch { /* map was torn down while loading */ }
    };
    img.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(poiBadgeSvg(key))}`;
  }
}
