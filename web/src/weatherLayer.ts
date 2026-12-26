// Live weather + AQI grid -> a colour-ramped, contoured gradient image for the map, plus its legend.
// The grid is the one the server freezes into a weather question, so the colours match the carve.

export type WeatherGrid = {
  t: string;
  bounds: number[];                       // [west, south, east, north]
  nx: number;
  ny: number;
  values: Record<string, number[]>;       // row 0 = north
  metrics: Record<string, { label: string; more: string; less: string }>;
};

type RGB = [number, number, number];

const IMAGE_PX = 220;
const OPACITY = 215;                       // of 255; the map layer adds its own opacity on top
const CONTOUR_LEVELS = 6;
const CONTOUR_INK: RGB = [30, 42, 58];
const CONTOUR_MIX = 0.38;
const LUT_SIZE = 256;

const THERMAL: RGB[] = [[47, 111, 176], [246, 241, 228], [194, 64, 42]];
const EPA_AQI: RGB[] = [[46, 158, 91], [232, 197, 71], [230, 126, 34], [201, 59, 43], [125, 60, 152]];
const UV_RAMP: RGB[] = [[46, 158, 91], [232, 197, 71], [230, 126, 34], [201, 59, 43], [142, 68, 173]];
const MOISTURE: RGB[] = [[246, 241, 228], [107, 174, 214], [29, 78, 137]];
const WIND_RAMP: RGB[] = [[246, 241, 228], [59, 154, 178], [43, 58, 103]];
const CLOUD_RAMP: RGB[] = [[168, 208, 230], [207, 216, 220], [69, 90, 100]];

const METRIC_RAMPS: Record<string, RGB[]> = {
  temperature: THERMAL,
  pressure: THERMAL,
  aqi: EPA_AQI,
  uv: UV_RAMP,
  rain: MOISTURE,
  humidity: MOISTURE,
  wind: WIND_RAMP,
  cloud: CLOUD_RAMP,
};

export const DENSITY_STOPS: RGB[] = [[246, 241, 228], [240, 196, 105], [214, 108, 56], [132, 39, 91]];

function rampFor(metric?: string): RGB[] {
  return (metric && METRIC_RAMPS[metric]) || THERMAL;
}

export function rampCss(metric?: string): string {
  const stops = rampFor(metric).map(([r, g, b]) => `rgb(${r},${g},${b})`).join(", ");
  return `linear-gradient(90deg, ${stops})`;
}

export const DENSITY_RAMP_CSS = `linear-gradient(90deg, ${DENSITY_STOPS.map(([r, g, b]) => `rgb(${r},${g},${b})`).join(", ")})`;

/** Bilinear value at fractional column fx, row fy (clamped to the grid), like the server's lookup. */
export function sampleGrid(vals: number[], nx: number, ny: number, fx: number, fy: number): number {
  const x = Math.min(Math.max(fx, 0), nx - 1), y = Math.min(Math.max(fy, 0), ny - 1);
  const x0 = Math.floor(x), y0 = Math.floor(y);
  const x1 = Math.min(x0 + 1, nx - 1), y1 = Math.min(y0 + 1, ny - 1);
  const tx = x - x0, ty = y - y0;
  const top = vals[y0 * nx + x0] * (1 - tx) + vals[y0 * nx + x1] * tx;
  const bot = vals[y1 * nx + x0] * (1 - tx) + vals[y1 * nx + x1] * tx;
  return top * (1 - ty) + bot * ty;
}

/** Interpolated value at (lon, lat), or null if outside the grid bounds. */
export function valueAt(grid: WeatherGrid, metric: string, lon: number, lat: number): number | null {
  const vals = grid.values[metric];
  if (!vals) return null;
  const [w, s, e, n] = grid.bounds;
  if (lon < w || lon > e || lat < s || lat > n) return null;
  const fx = ((lon - w) / (e - w)) * (grid.nx - 1);
  const fy = ((n - lat) / (n - s)) * (grid.ny - 1);
  return sampleGrid(vals, grid.nx, grid.ny, fx, fy);
}

/** Piecewise-linear colour along the metric's ramp (0 -> low end, 1 -> high end). */
export function rampColor(share: number, metric?: string): RGB {
  const stops = rampFor(metric);
  const s = Math.min(Math.max(share, 0), 1);
  const pos = s * (stops.length - 1);
  const idx = Math.min(Math.floor(pos), stops.length - 2);
  const k = pos - idx;
  const a = stops[idx], b = stops[idx + 1];
  return [
    Math.round(a[0] + (b[0] - a[0]) * k),
    Math.round(a[1] + (b[1] - a[1]) * k),
    Math.round(a[2] + (b[2] - a[2]) * k),
  ];
}

export function aqiCategory(v: number): string {
  if (v <= 50) return "Good";
  if (v <= 100) return "Moderate";
  if (v <= 150) return "Sensitive";
  if (v <= 200) return "Unhealthy";
  if (v <= 300) return "Very unhealthy";
  return "Hazardous";
}

export function valueRange(vals: number[]): [number, number] {
  return [Math.min(...vals), Math.max(...vals)];
}

/** Readable value in the player's units; mirrors hideseek.weather.fmt_value. */
export function fmtWeather(metric: string, v: number, units: string): string {
  if (metric === "temperature") return units === "us" ? `${Math.round(v * 9 / 5 + 32)}°F` : `${v.toFixed(1)}°C`;
  if (metric === "wind") return units === "us" ? `${Math.round(v / 1.609344)} mph` : `${Math.round(v)} km/h`;
  if (metric === "uv") return `UV ${v.toFixed(1)}`;
  if (metric === "pressure") return units === "us" ? `${(v * 0.02953).toFixed(2)} inHg` : `${Math.round(v)} hPa`;
  if (metric === "aqi") return `AQI ${Math.round(v)} (${aqiCategory(v)})`;
  return `${Math.round(v)}%`;
}

/** Position of a density on the log scale, 0..1; the legend caret and the fill share it. */
export function densityShare(val: number, maxVal: number): number {
  const share = maxVal > 0 ? Math.log1p(Math.max(val, 0)) / Math.log1p(maxVal) : 0;
  return Math.min(Math.max(share, 0), 1);
}

/** Log-scaled choropleth colour for population density (people/km²). */
export function densityColor(val: number, maxVal: number): string {
  const pos = densityShare(val, maxVal) * (DENSITY_STOPS.length - 1);
  const idx = Math.min(Math.floor(pos), DENSITY_STOPS.length - 2);
  const k = pos - idx;
  const a = DENSITY_STOPS[idx], b = DENSITY_STOPS[idx + 1];
  return `rgb(${Math.round(a[0] + (b[0] - a[0]) * k)},${Math.round(a[1] + (b[1] - a[1]) * k)},${Math.round(a[2] + (b[2] - a[2]) * k)})`;
}

type Outline = { type: string; coordinates: any } | null | undefined;

/** Keep only the pixels inside the map outline, so the grid's bounding box never paints open sea. */
function clipToOutline(ctx: CanvasRenderingContext2D, bounds: number[], outline: Outline) {
  const polys = outline?.type === "Polygon" ? [outline.coordinates] : outline?.type === "MultiPolygon" ? outline.coordinates : null;
  if (!polys) return;
  const [w, s, e, n] = bounds;
  ctx.globalCompositeOperation = "destination-in";
  ctx.beginPath();
  for (const rings of polys) {
    for (const ring of rings as number[][][]) {
      ring.forEach(([lon, lat], i) => {
        const x = ((lon - w) / (e - w)) * IMAGE_PX, y = ((n - lat) / (n - s)) * IMAGE_PX;
        if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      });
      ctx.closePath();
    }
  }
  ctx.fill("evenodd");
  ctx.globalCompositeOperation = "source-over";
}

/** A PNG data URL of the metric over the grid bounds with isoline contours; a flat field draws as plain paper. */
export function gradientUrl(grid: WeatherGrid, metric: string, outline?: Outline): string | null {
  const vals = grid.values[metric];
  if (!vals || typeof document === "undefined") return null;
  const [lo, hi] = valueRange(vals);
  const span = hi - lo;
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = IMAGE_PX;
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;

  // Contours compare each pixel with its neighbours, so the whole field is sampled first (as 0..1 shares).
  const field = new Float32Array(IMAGE_PX * IMAGE_PX);
  for (let py = 0; py < IMAGE_PX; py++) {
    const fy = (py / (IMAGE_PX - 1)) * (grid.ny - 1);
    for (let px = 0; px < IMAGE_PX; px++) {
      const fx = (px / (IMAGE_PX - 1)) * (grid.nx - 1);
      field[py * IMAGE_PX + px] = span > 0 ? (sampleGrid(vals, grid.nx, grid.ny, fx, fy) - lo) / span : 0.5;
    }
  }

  const lut = new Uint8ClampedArray(LUT_SIZE * 3), inked = new Uint8ClampedArray(LUT_SIZE * 3);
  for (let i = 0; i < LUT_SIZE; i++) {
    const c = rampColor(i / (LUT_SIZE - 1), metric);
    for (let k = 0; k < 3; k++) {
      lut[i * 3 + k] = c[k];
      inked[i * 3 + k] = c[k] * (1 - CONTOUR_MIX) + CONTOUR_INK[k] * CONTOUR_MIX;
    }
  }
  const band = (share: number) => Math.min(Math.floor(share * CONTOUR_LEVELS), CONTOUR_LEVELS - 1);

  const img = ctx.createImageData(IMAGE_PX, IMAGE_PX);
  const data = img.data;
  for (let py = 0; py < IMAGE_PX; py++) {
    for (let px = 0; px < IMAGE_PX; px++) {
      const idx = py * IMAGE_PX + px;
      const share = field[idx];
      const edge = span > 0 && px + 1 < IMAGE_PX && py + 1 < IMAGE_PX
        && (band(share) !== band(field[idx + 1]) || band(share) !== band(field[idx + IMAGE_PX]));
      const src = edge ? inked : lut;
      const c = Math.round(share * (LUT_SIZE - 1)) * 3;
      const i = idx * 4;
      data[i] = src[c]; data[i + 1] = src[c + 1]; data[i + 2] = src[c + 2]; data[i + 3] = OPACITY;
    }
  }
  ctx.putImageData(img, 0, 0);
  clipToOutline(ctx, grid.bounds, outline);
  return canvas.toDataURL("image/png");
}
