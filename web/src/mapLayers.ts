/**
 * Every layer the game map adds, as plain style specs. Kept apart from MapView so they can be
 * checked against the MapLibre style spec in a unit test: MapLibre only rejects an invalid
 * expression at runtime, and one bad layer once left the map blank on every load.
 */
import type { LayerSpecification } from "maplibre-gl";

export const INK = "#1e2a3a";
export const PAPER = "#e9eff5";
export const SEA = "#a9c6dc";
export const POSSIBLE = "#1f6f8f";
export const RULED_OUT_WASH = "#e6e9ee";
export const OVERLAY_OPACITY = 0.7;
export const DENSITY_LAYERS = ["density-fill", "density-line", "density-hover"];
/** Matches no feature: the resting filter for hover-outline layers. */
export const NO_HOVER: any = ["==", ["to-string", ["get", "id"]], "\u0000"];

/** Infrastructure lines (the map's `infra_lines`): freeways solid amber, power lines dashed violet,
 *  so neither reads as a transit line. */
export const INFRA_LINE_KINDS: { kind: string; paint: any }[] = [
  { kind: "freeway", paint: { "line-color": "#b8742a", "line-width": 3, "line-opacity": 0.85 } },
  { kind: "power_line", paint: { "line-color": "#6a4f86", "line-width": 2, "line-dasharray": [2, 1.5] } },
];

export interface BaseLayerOpts {
  land: boolean;        // synthetic map with its own land polygon (no basemap)
  hillshade: boolean;   // a terrain source was added
  elevation: boolean;   // the baked elevation image source was added
}

/** The game layers in draw order (bottom first), above whatever basemap the style brings. */
export function baseLayers(o: BaseLayerOpts): LayerSpecification[] {
  const L: LayerSpecification[] = [];
  if (o.land) L.push({ id: "land", type: "fill", source: "land", paint: { "fill-color": PAPER } });
  L.push(
    { id: "water-x", type: "fill", source: "water", layout: { visibility: o.land ? "visible" : "none" },
      paint: { "fill-color": SEA, "fill-opacity": 0.45, "fill-outline-color": "#7fa3a5" } },
    { id: "rivers", type: "line", source: "rivers", layout: { visibility: "none" }, paint: { "line-color": "#2f6f9f", "line-width": 2.4 } },
    { id: "coast", type: "line", source: "coast", layout: { visibility: "none" }, paint: { "line-color": "#1f6f8b", "line-width": 3 } },
    // One layer per kind, because a dash pattern can't vary per feature.
    ...INFRA_LINE_KINDS.map(({ kind, paint }): LayerSpecification => ({
      id: `infra-${kind}`, type: "line", source: "infra", filter: ["==", ["get", "kind"], kind],
      layout: { visibility: "none", "line-join": "round", "line-cap": "round" }, paint })),
  );
  if (o.hillshade) L.push({ id: "hillshade", type: "hillshade", source: "dem", layout: { visibility: "none" },
    paint: { "hillshade-shadow-color": "#414953", "hillshade-highlight-color": "#fbfdff", "hillshade-exaggeration": 0.45 } });
  if (o.elevation) L.push({ id: "elevation", type: "raster", source: "elevation", layout: { visibility: "none" },
    paint: { "raster-opacity": 0.8, "raster-resampling": "linear", "raster-fade-duration": 0 } });
  L.push(
    { id: "districts-fill", type: "fill", source: "districts", paint: { "fill-color": ["get", "color"],
      "fill-opacity": ["case", ["boolean", ["get", "picked"], false], 0.4, 0.07] } },
    // Faint red hatch over a light wash so ruled-out ground reads clearly without hiding streets,
    // while leaving the stronger red hatch for the active question preview.
    { id: "mask", type: "fill", source: "mask", paint: { "fill-pattern": "hatch-ruled", "fill-opacity": 0.9 } },
    // Borders sit above the wash so a whole set stays legible; solid, because neighbours share
    // each edge and two offset dash patterns on one edge read as a broken line.
    { id: "districts-casing", type: "line", source: "districts",
      paint: { "line-color": "#ffffff", "line-width": ["interpolate", ["linear"], ["zoom"], 9, 2.5, 14, 4.5], "line-opacity": 0.7 } },
    { id: "districts", type: "line", source: "districts",
      paint: { "line-color": ["get", "color"], "line-width": ["interpolate", ["linear"], ["zoom"], 9, 1, 14, 2.2], "line-opacity": 0.85 } },
    // Shade as well as outline so non-contiguous parts of a zone (islands, exclaves) light up together.
    { id: "districts-hover-fill", type: "fill", source: "districts", filter: NO_HOVER,
      paint: { "fill-color": INK, "fill-opacity": 0.14 } },
    // One ink colour, not the set's: with several sets on, overlapping regions in their own
    // colours read as more borders rather than as the one shape the hover name refers to.
    { id: "districts-hover", type: "line", source: "districts", filter: NO_HOVER,
      layout: { "line-join": "round" },
      paint: { "line-color": INK, "line-width": ["interpolate", ["linear"], ["zoom"], 9, 2.5, 14, 4], "line-opacity": 0.9 } },
    { id: "preview-miss", type: "fill", source: "preview-miss", paint: { "fill-pattern": "hatch-red", "fill-opacity": 0.9 } },
    { id: "preview-miss-line", type: "line", source: "preview-miss", paint: { "line-color": "#b02e4a", "line-width": 1.5, "line-opacity": 0.7 } },
    // The side that stays possible is left clear; only its edge is drawn.
    { id: "preview-line", type: "line", source: "preview", paint: { "line-color": INK, "line-width": 2 } },
    { id: "preview-shape-fill", type: "fill", source: "preview-shape", paint: { "fill-color": "#c9652a", "fill-opacity": 0.2 } },
    { id: "preview-shape", type: "line", source: "preview-shape", paint: { "line-color": "#c9652a", "line-width": 2.5, "line-dasharray": [2, 1.5] } },
    { id: "rings-fill", type: "fill", source: "rings", paint: { "fill-color": "#c9652a", "fill-opacity": 0.16 } },
    { id: "rings-line", type: "line", source: "rings", paint: { "line-color": "#c9652a", "line-width": 2.5 } },
    { id: "boundary-line", type: "line", source: "boundary", paint: { "line-color": INK, "line-width": 2.4 } },
    { id: "lines-casing", type: "line", source: "lines", filter: ["!", ["get", "bus"]], layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": "#ffffff", "line-width": 9 } },
    { id: "lines", type: "line", source: "lines", filter: ["!", ["get", "bus"]], layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": ["get", "color"], "line-width": 5.5 } },
    { id: "bus-lines", type: "line", source: "lines", filter: ["get", "bus"], layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": ["get", "color"], "line-width": 2.2, "line-dasharray": [2, 1.4], "line-opacity": 0.8 } },
    // Dotted, because teams share colours with the transit lines they are named after.
    { id: "trails-casing", type: "line", source: "trails", layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": "#ffffff", "line-width": 7, "line-opacity": 0.75 } },
    { id: "trails", type: "line", source: "trails", layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": ["get", "color"], "line-width": 4, "line-dasharray": [0.1, 1.8] } },
    // The outline stays when the fade is off, so the map always shows where the hider can still be;
    // it sits above the transit lines because small station zones are narrower than the line casing.
    // Late in a round the possible area is a few km² of a metro: keep the open ground unfilled,
    // and add a thick white casing at low zoom so small slivers stay easy to spot.
    { id: "possible-casing", type: "line", source: "possible", layout: { visibility: "none", "line-join": "round" },
      paint: { "line-color": "#ffffff", "line-width": ["interpolate", ["linear"], ["zoom"], 9, 8, 12, 6, 14, 4.5], "line-opacity": 0.8 } },
    { id: "possible-line", type: "line", source: "possible", layout: { "line-join": "round" },
      paint: { "line-color": POSSIBLE, "line-width": ["interpolate", ["linear"], ["zoom"], 9, 4.5, 12, 3.5, 14, 2.5], "line-opacity": 0.9 } },
    { id: "zone", type: "fill", source: "zone", paint: { "fill-color": "#b23a48", "fill-opacity": 0.1 } },
    { id: "zone-line", type: "line", source: "zone", paint: { "line-color": "#b23a48", "line-width": 3, "line-dasharray": [2, 1.2] } },
    { id: "notes-fill", type: "fill", source: "notes", filter: ["==", ["geometry-type"], "Polygon"], paint: { "fill-color": ["get", "color"], "fill-opacity": 0.16 } },
    { id: "notes-line", type: "line", source: "notes", filter: ["!=", ["geometry-type"], "Point"], layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": ["get", "color"], "line-width": 3 } },
    { id: "notes-pt", type: "circle", source: "notes", filter: ["==", ["geometry-type"], "Point"], paint: { "circle-radius": 7, "circle-color": ["get", "color"], "circle-stroke-color": "#fff", "circle-stroke-width": 2 } },
    { id: "draft-fill", type: "fill", source: "draft", filter: ["==", ["geometry-type"], "Polygon"], paint: { "fill-color": "#e2a645", "fill-opacity": 0.18 } },
    { id: "draft-line", type: "line", source: "draft", filter: ["!=", ["geometry-type"], "Point"], paint: { "line-color": "#b0822a", "line-width": 2.5, "line-dasharray": [1.5, 1] } },
    { id: "draft-pt", type: "circle", source: "draft", filter: ["==", ["geometry-type"], "Point"], paint: { "circle-radius": 4, "circle-color": "#b0822a" } },
    { id: "poi-areas", type: "fill", source: "poi-areas", layout: { visibility: "none" }, paint: { "fill-color": "#6a4f86", "fill-opacity": 0.22, "fill-outline-color": "#5a3550" } },
    { id: "pois", type: "symbol", source: "pois", layout: {
      visibility: "none",
      "icon-image": ["concat", "poi-", ["get", "icon"]],
      "icon-size": ["interpolate", ["linear"], ["zoom"], 9, 0.55, 13, 0.9, 16, 1.1],
      "icon-allow-overlap": false,
      "icon-padding": 1 } },
    { id: "stations", type: "circle", source: "stations", paint: {
      "circle-radius": ["interpolate", ["linear"], ["zoom"], 9, ["case", ["get", "commit"], 7, ["get", "bus"], 1.5, 3.5], 13, ["case", ["get", "commit"], 10, ["get", "bus"], 3.5, 6.5]],
      "circle-color": ["case", ["get", "commit"], "#b23a48", ["get", "alive"], "#ffffff", "#dfe6ee"],
      "circle-stroke-color": ["case", ["get", "alive"], INK, "#a9b6c4"],
      "circle-stroke-width": ["case", ["get", "alive"], 2.2, 1.2] } },
    // fade out by street zoom, where the zone shapes themselves carry the colours
    { id: "preview-dots", type: "circle", source: "preview-dots", paint: {
      "circle-radius": ["interpolate", ["linear"], ["zoom"], 9, 4.5, 13, 7],
      "circle-color": ["match", ["get", "side"], "live", "#fff", "#b02e4a"],
      "circle-stroke-color": ["match", ["get", "side"], "live", INK, "#fff"], "circle-stroke-width": 1.5,
      "circle-opacity": ["interpolate", ["linear"], ["zoom"], 12.5, 0.95, 14, 0],
      "circle-stroke-opacity": ["interpolate", ["linear"], ["zoom"], 12.5, 1, 14, 0] } },
    { id: "preview-pts", type: "circle", source: "preview-pts", paint: { "circle-radius": 7, "circle-color": "#e2a645", "circle-stroke-color": INK, "circle-stroke-width": 2 } },
    { id: "thermo-ring", type: "line", source: "thermo", filter: ["==", ["geometry-type"], "Polygon"], paint: { "line-color": "#b02e4a", "line-width": 2, "line-dasharray": [1.2, 1] } },
    { id: "thermo-line", type: "line", source: "thermo", filter: ["all", ["==", ["geometry-type"], "LineString"], ["!=", ["get", "kind"], "cut"]], paint: { "line-color": "#b02e4a", "line-width": 3 } },
    { id: "thermo-cut", type: "line", source: "thermo", filter: ["==", ["get", "kind"], "cut"], paint: { "line-color": "#1f6f8f", "line-width": 3, "line-dasharray": [2, 1.2] } },
    { id: "thermo", type: "circle", source: "thermo", filter: ["==", ["geometry-type"], "Point"], paint: { "circle-radius": 7, "circle-color": "#e2a645", "circle-stroke-color": INK, "circle-stroke-width": 2 } },
    // teal = the answer splits the map evenly (1 bit), sand = one answer is nearly certain
    { id: "aim-spots", type: "circle", source: "aim-spots", paint: {
      // short thermometers put 16 ends within a few pixels at city zoom; keep those dots small until zoomed in
      // (zoom must be the top-level input, so the per-feature case goes inside each stop)
      "circle-radius": ["interpolate", ["linear"], ["zoom"], 10, ["case", ["get", "ride"], 8, 2.5], 14, ["case", ["get", "ride"], 8, 7]],
      "circle-color": ["interpolate", ["linear"], ["get", "bits"], 0, "#dfe6ee", 0.5, "#e2a645", 1, "#1f6f8f"],
      "circle-stroke-color": INK, "circle-stroke-width": ["case", ["get", "ride"], 2.4, 1.4], "circle-opacity": 0.95 } },
  );
  return L;
}

/** Station names drawn by the street style's own glyphs (other basemaps use DOM markers). */
export function stationLabelLayer(font: string[]): LayerSpecification {
  return { id: "station-labels", type: "symbol", source: "stations", minzoom: 12.4, layout: {
    "text-field": ["get", "name"], "text-size": 11, "text-font": font, "text-anchor": "top", "text-offset": [0, 0.45],
    "text-optional": true, visibility: "none",
  }, paint: { "text-color": INK, "text-halo-color": "#ffffff", "text-halo-width": 1.2 } };
}

export function weatherLayer(opacity: number): LayerSpecification {
  return { id: "weather", type: "raster", source: "weather", paint: { "raster-opacity": opacity, "raster-fade-duration": 0 } };
}

export function densityLayers(opacity: number): LayerSpecification[] {
  return [
    { id: "density-fill", type: "fill", source: "density", paint: { "fill-color": ["get", "color"], "fill-opacity": opacity } },
    { id: "density-line", type: "line", source: "density", paint: { "line-color": INK, "line-opacity": 0.18, "line-width": 0.6 } },
    { id: "density-hover", type: "line", source: "density", filter: ["==", ["get", "id"], ""], paint: { "line-color": INK, "line-width": 2.5 } },
  ];
}
