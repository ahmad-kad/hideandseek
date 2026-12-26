import { describe, expect, it } from "vitest";
import { aqiCategory, densityColor, densityShare, fmtWeather, rampColor, rampCss, sampleGrid, valueAt, valueRange } from "./weatherLayer";

describe("weather gradient", () => {
  const grid = [0, 10, 20, 30];          // 2 x 2: top row 0, 10; bottom row 20, 30

  it("samples bilinearly and clamps to the edge", () => {
    expect(sampleGrid(grid, 2, 2, 0, 0)).toBe(0);
    expect(sampleGrid(grid, 2, 2, 0.5, 0.5)).toBe(15);
    expect(sampleGrid(grid, 2, 2, 5, 5)).toBe(30);
  });

  it("runs blue through paper to red by default and EPA scale for AQI", () => {
    expect(rampColor(0)).toEqual([47, 111, 176]);
    expect(rampColor(1)).toEqual([194, 64, 42]);
    expect(rampColor(0.5)).toEqual([246, 241, 228]);
    expect(rampColor(2)).toEqual(rampColor(1));
    expect(rampColor(0, "aqi")).toEqual([46, 158, 91]);
    expect(rampColor(1, "aqi")).toEqual([125, 60, 152]);
    expect(rampCss("aqi")).toContain("rgb(46,158,91)");
  });

  it("reports the range, EPA categories, cursor lookup, and density colour", () => {
    expect(valueRange(grid)).toEqual([0, 30]);
    expect(fmtWeather("temperature", 10, "us")).toBe("50°F");
    expect(fmtWeather("pressure", 1013, "metric")).toBe("1013 hPa");
    expect(fmtWeather("aqi", 57.6, "us")).toBe("AQI 58 (Moderate)");
    expect(aqiCategory(25)).toBe("Good");
    expect(aqiCategory(175)).toBe("Unhealthy");
    const wg = { t: "now", bounds: [-122, 37, -121, 38], nx: 2, ny: 2, values: { aqi: grid }, metrics: {} };
    expect(valueAt(wg, "aqi", -121.5, 37.5)).toBe(15);
    expect(valueAt(wg, "aqi", -125, 37.5)).toBeNull();
    expect(densityColor(0, 10000)).toBe("rgb(246,241,228)");
    expect(densityColor(10000, 10000)).toBe("rgb(132,39,91)");
    expect(densityShare(0, 10000)).toBe(0);
    expect(densityShare(10000, 10000)).toBe(1);
    expect(densityShare(99, 9999)).toBeCloseTo(0.5, 5);
    expect(densityShare(50000, 10000)).toBe(1);
  });
});
