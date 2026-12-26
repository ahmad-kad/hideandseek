"""Live weather for the weather questions.

One Open-Meteo request (free, no key) samples current conditions on a small grid over the map.
The grid is frozen into the ask command when a question is asked, so the answer, the carve and
every replay read the same numbers even though the weather keeps changing.

Grid shape: {"t": ISO time of the reading, "bounds": [west, south, east, north], "nx", "ny",
"values": {metric: [ny * nx floats, row 0 = north]}}; metric units: degC, km/h, %, UV index,
hPa and US AQI. Grids frozen before a metric existed simply lack it.
"""
from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

import numpy as np

from .elevation import ElevationGrid

log = logging.getLogger("hideseek.weather")

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
AIR_QUALITY_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
GRID_N = 7                    # 49 points: finer than the forecast models resolve, one request
CACHE_TTL_S = 600.0           # Open-Meteo refreshes current conditions about every 15 minutes
FETCH_TIMEOUT_S = 8.0
UPSAMPLE = 72                 # contour on a bilinear resample so the carve matches `field.at`

# metric -> Open-Meteo variable and the two answers ("more" side first). A tie answers "less",
# so the less labels read as "not more" when a reading is flat (UV at night, no rain anywhere).
# "slack" is the band in the metric's own units that counts for both answers (default
# geo.WEATHER_SLACK): pressure spans well under 1 hPa over a metro, AQI and rain odds are whole numbers.
METRICS: dict[str, dict] = {
    "temperature": {"api": "temperature_2m", "more": ("warmer", "Warmer"), "less": ("colder", "Colder"),
                    "label": "Warmer", "prompt": "Is it warmer where you are than where I am?"},
    "wind": {"api": "wind_speed_10m", "more": ("windier", "Windier"), "less": ("calmer", "Calmer"),
             "label": "Windier", "prompt": "Is it windier where you are than where I am?"},
    "humidity": {"api": "relative_humidity_2m", "more": ("more_humid", "More humid"), "less": ("drier", "Drier"),
                 "label": "More humid", "prompt": "Is it more humid where you are than where I am?"},
    "cloud": {"api": "cloud_cover", "more": ("cloudier", "Cloudier"), "less": ("clearer", "Clearer"),
              "label": "Cloudier", "prompt": "Is it cloudier where you are than where I am?"},
    "uv": {"api": "uv_index", "more": ("higher_uv", "Higher UV"), "less": ("lower_uv", "Same or lower UV"),
           "label": "Higher UV", "prompt": "Is the UV index higher where you are than where I am?", "v": 4,
           "slack": 0.02},
    "rain": {"api": "precipitation_probability", "more": ("rainier", "Rain more likely"),
             "less": ("drier_odds", "Same or less likely"), "label": "Rain odds",
             "prompt": "Is rain more likely where you are than where I am?", "v": 4, "slack": 0.5},
    "pressure": {"api": "pressure_msl", "more": ("higher_pressure", "Higher pressure"),
                 "less": ("lower_pressure", "Lower pressure"), "label": "Pressure",
                 "prompt": "Is the air pressure higher where you are than where I am?", "v": 4,
                 "slack": 0.01},
    "aqi": {"api": "us_aqi", "source": "air", "more": ("worse_air", "Worse air"), "less": ("cleaner_air", "Same or cleaner"),
            "label": "Air quality", "prompt": "Is the air quality worse where you are than where I am?", "v": 4,
            "slack": 0.5},
}


def metrics_for(rules: int) -> dict[str, dict]:
    """Metrics a game under this rules version may ask; later ones were added in `v`."""
    return {k: m for k, m in METRICS.items() if m.get("v", 3) <= rules}


class WeatherError(Exception):
    """Raised when live weather can't be fetched or a frozen grid is malformed."""


def fetch_grid(bounds: tuple[float, float, float, float], get: Callable | None = None) -> dict:
    """Sample current conditions on a GRID_N x GRID_N grid covering `bounds` (west, south, east, north)."""
    import httpx

    w, s, e, n = bounds
    lons = np.linspace(w, e, GRID_N)
    lats = np.linspace(n, s, GRID_N)
    pts = [(float(la), float(lo)) for la in lats for lo in lons]

    def fetch(url: str, metrics: dict) -> list[dict]:
        params = {"latitude": ",".join(f"{la:.4f}" for la, _ in pts),
                  "longitude": ",".join(f"{lo:.4f}" for _, lo in pts),
                  "current": ",".join(m["api"] for m in metrics.values()),
                  "timezone": "GMT"}
        try:
            if get is None:
                resp = httpx.get(url, params=params, timeout=FETCH_TIMEOUT_S)
                resp.raise_for_status()
                data = resp.json()
            else:
                data = get(url, params)
        except Exception as ex:  # noqa: BLE001 - any transport or HTTP failure means "no weather right now"
            raise WeatherError(f"Weather service unavailable ({ex.__class__.__name__})") from ex
        rows = data if isinstance(data, list) else [data]
        if len(rows) != len(pts):
            raise WeatherError("Weather service returned the wrong number of points")
        return rows

    def read(rows: list[dict], metrics: dict, values: dict) -> None:
        for key, m in metrics.items():
            vals = [row.get("current", {}).get(m["api"]) for row in rows]
            if any(v is None for v in vals):
                raise WeatherError(f"Weather service has no {m['api']} reading here")
            values[key] = [round(float(v), 2) for v in vals]

    weather = {k: m for k, m in METRICS.items() if m.get("source") != "air"}
    air = {k: m for k, m in METRICS.items() if m.get("source") == "air"}
    # Two independent services: overlapping them keeps a cold-cache ask at one round trip.
    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="weather") as pool:
        air_job = pool.submit(fetch, AIR_QUALITY_URL, air)
        rows = fetch(OPEN_METEO_URL, weather)
    values: dict[str, list] = {}
    read(rows, weather, values)
    try:
        read(air_job.result(), air, values)
    except WeatherError as ex:
        # air quality is a separate service; without it only the air-quality question is unavailable
        log.warning("air quality unavailable: %s", ex)
    return {"t": rows[0]["current"].get("time"), "bounds": [w, s, e, n], "nx": GRID_N, "ny": GRID_N, "values": values}


def validate(grid, metric: str | None = None) -> dict:
    """A grid that came out of the command log or a test, checked before it can drive a carve.
    `metric`, when given, must be in it."""
    try:
        nx, ny = int(grid["nx"]), int(grid["ny"])
        w, s, e, n = (float(x) for x in grid["bounds"])
        if not (2 <= nx <= 32 and 2 <= ny <= 32 and w < e and s < n):
            raise ValueError("shape")
        values = grid["values"]
        if metric is not None and metric not in values:
            raise KeyError(metric)
        for key, vals in values.items():
            if key not in METRICS or len(vals) != nx * ny:
                raise ValueError(key)
    except (KeyError, TypeError, ValueError, AttributeError) as ex:
        raise WeatherError(f"Malformed weather grid ({ex})") from ex
    return grid


def field(grid: dict, metric: str) -> ElevationGrid:
    """The metric as a bilinear grid (the elevation grid's lookups and contours fit any scalar field)."""
    z = np.asarray(grid["values"][metric], dtype=np.float32).reshape(grid["ny"], grid["nx"])
    return ElevationGrid(z, tuple(grid["bounds"]))


def upsampled(grid: dict, metric: str) -> ElevationGrid:
    """`field` resampled finely, so contour polygons follow the same bilinear surface answers use."""
    f = field(grid, metric)
    lons = np.linspace(f.w, f.e, UPSAMPLE)
    lats = np.linspace(f.n, f.s, UPSAMPLE)
    lo, la = np.meshgrid(lons, lats)
    z = f.at_many(lo.ravel(), la.ravel()).reshape(UPSAMPLE, UPSAMPLE)
    return ElevationGrid(z, (f.w, f.s, f.e, f.n))


def fmt_value(metric: str, v: float, units: str) -> str:
    if metric == "temperature":
        return f"{v * 9 / 5 + 32:.0f}°F" if units == "us" else f"{v:.1f}°C"
    if metric == "wind":
        return f"{v / 1.609344:.0f} mph" if units == "us" else f"{v:.0f} km/h"
    if metric == "uv":
        return f"UV {v:.1f}"
    if metric == "pressure":
        return f"{v * 0.02953:.2f} inHg" if units == "us" else f"{v:.0f} hPa"
    if metric == "aqi":
        return f"AQI {v:.0f}"
    return f"{v:.0f}%"


class WeatherCache:
    """One live grid per map, shared by every lobby on it and refreshed after CACHE_TTL_S."""

    def __init__(self, fetch: Callable[[tuple], dict] = fetch_grid, ttl_s: float = CACHE_TTL_S):
        self.fetch = fetch
        self.ttl_s = ttl_s
        self._lock = threading.Lock()
        self._grids: dict[str, tuple[float, dict]] = {}

    def grid(self, map_id: str, bounds: tuple[float, float, float, float]) -> dict:
        key = f"{map_id}:{','.join(f'{b:.4f}' for b in bounds)}"
        with self._lock:
            hit = self._grids.get(key)
            if hit and time.monotonic() - hit[0] < self.ttl_s:
                return hit[1]
        g = validate(self.fetch(bounds))
        log.info("weather grid for %s at %s", map_id, g.get("t"))
        with self._lock:
            self._grids[key] = (time.monotonic(), g)
        return g


CACHE = WeatherCache()
