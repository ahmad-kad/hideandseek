import { describe, expect, it } from "vitest";
import { validateStyleMin } from "@maplibre/maplibre-gl-style-spec";
import type { LayerSpecification } from "maplibre-gl";
import { baseLayers, densityLayers, stationLabelLayer, weatherLayer } from "./mapLayers";

const STUB_SOURCES: Record<string, any> = {
  dem: { type: "raster-dem", tiles: ["https://example.test/{z}/{x}/{y}.png"], encoding: "terrarium" },
  elevation: { type: "image", url: "https://example.test/e.png", coordinates: [[0, 1], [1, 1], [1, 0], [0, 0]] },
  weather: { type: "image", url: "https://example.test/w.png", coordinates: [[0, 1], [1, 1], [1, 0], [0, 0]] },
};

/** Validate layers the way MapLibre does when they're added, inside a minimal style. */
function problems(layers: LayerSpecification[]): string[] {
  const sources: Record<string, any> = {};
  for (const l of layers) {
    const src = (l as any).source;
    if (src) sources[src] = STUB_SOURCES[src] ?? { type: "geojson", data: { type: "FeatureCollection", features: [] } };
  }
  const style = { version: 8, glyphs: "https://example.test/{fontstack}/{range}.pbf", sources, layers } as any;
  return validateStyleMin(style).map((e: any) => e.message);
}

const VARIANTS = [
  { land: false, hillshade: true, elevation: true },    // real map with terrain
  { land: true, hillshade: false, elevation: false },   // synthetic test map
];

describe("map layers", () => {
  it.each(VARIANTS)("base layers are valid style specs (%o)", (opts) => {
    expect(problems(baseLayers(opts))).toEqual([]);
  });

  it("overlay and label layers are valid", () => {
    expect(problems([weatherLayer(0.7), ...densityLayers(0.7), stationLabelLayer(["Open Sans Regular"])])).toEqual([]);
  });

  it("layer ids are unique across everything the map can add", () => {
    const ids = [...baseLayers(VARIANTS[0]), weatherLayer(1), ...densityLayers(1), stationLabelLayer(["x"])].map((l) => l.id);
    expect(new Set(ids).size).toBe(ids.length);
  });

  it("catches a zoom expression nested below the top level", () => {
    const bad = { id: "bad", type: "circle", source: "s",
      paint: { "circle-radius": ["case", ["get", "a"], 8, ["interpolate", ["linear"], ["zoom"], 10, 2, 14, 7]] } } as any;
    expect(problems([bad]).join(" ")).toMatch(/zoom/);
  });
});
