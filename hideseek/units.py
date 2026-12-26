"""Unit value sets.

A game picks a *value set* (US or metric), not a conversion: US games use the
US edition's round numbers (1/4 mi) and metric games the metric edition's
(500 m). Everything is stored internally in metres.
"""
from __future__ import annotations

import re

MI = 1609.344
FT = 0.3048

SIZES = ("small", "medium", "large")
UNIT_SYSTEMS = ("us", "metric")

# NOTE: US radar/thermometer values are from memory of the US cards; verify.
VALUE_SETS: dict[str, dict] = {
    "metric": {
        "zone": {"small": 500, "medium": 500, "large": 1000},
        "radar": [500, 1000, 2000, 5000, 10000, 15000, 40000, 80000, 160000],
        "thermometer": {
            "small": [1000, 5000],
            "medium": [1000, 5000, 15000],
            "large": [1000, 5000, 15000, 80000],
        },
        "tentacles": {"medium": 2000, "large": 25000},
        "found_radius": 2,
    },
    "us": {
        "zone": {"small": 0.25 * MI, "medium": 0.25 * MI, "large": 0.5 * MI},
        "radar": [x * MI for x in (0.25, 0.5, 1, 3, 5, 10, 25, 50, 100)],
        "thermometer": {
            "small": [0.5 * MI, 3 * MI],
            "medium": [0.5 * MI, 3 * MI, 10 * MI],
            "large": [0.5 * MI, 3 * MI, 10 * MI, 50 * MI],
        },
        "tentacles": {"medium": 1 * MI, "large": 15 * MI},
        "found_radius": 2,
    },
}


def value_set(units: str) -> dict:
    if units not in VALUE_SETS:
        raise ValueError(f"unknown units {units!r}")
    return VALUE_SETS[units]


def fmt(meters: float, units: str) -> str:
    """Human label in the game's unit system."""
    if units == "us":
        miles = meters / MI
        if miles < 0.2:
            return f"{round(meters / FT):,} ft"
        fracs = {0.25: "¼", 0.5: "½", 0.75: "¾"}
        whole, rem = divmod(round(miles * 4) / 4, 1)
        if abs(miles * 4 - round(miles * 4)) < 1e-6 and rem in fracs:
            return f"{'' if whole == 0 else int(whole)}{fracs[rem]} mi"
        return f"{miles:g} mi" if miles >= 10 else f"{round(miles, 2):g} mi"
    if meters < 1000:
        return f"{round(meters):,} m"
    km = meters / 1000
    return f"{km:g} km" if km >= 10 else f"{round(km, 2):g} km"


_UNIT_RE = re.compile(r"^\s*([0-9]*\.?[0-9]+)\s*(mi|km|m|ft)\s*$", re.I)


def parse(text: str | float | int) -> float:
    """Parse '0.25mi', '750m', '2 km', '300ft' into metres. Bare numbers are rejected."""
    if isinstance(text, (int, float)):
        raise ValueError("distance needs a unit suffix, e.g. '0.25mi' or '500m'")
    m = _UNIT_RE.match(str(text))
    if not m:
        raise ValueError(f"cannot parse distance {text!r}; use e.g. '0.25mi' or '500m'")
    val, unit = float(m.group(1)), m.group(2).lower()
    return val * {"mi": MI, "km": 1000.0, "m": 1.0, "ft": FT}[unit]
