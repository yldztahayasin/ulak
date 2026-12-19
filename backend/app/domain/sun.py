"""Sun position and shadow consistency (pure; ShadowFinder-style analyst aid, Phase 3b).

An object of height h casting a shadow of length s on level ground means the sun stood atan(h / s) above the
horizon. At a known UTC time that elevation is only possible in a band of places on Earth, so a place NAME
suggested for a photo can be checked against it. This module never produces a location: it only compares the
measured elevation with the sun's elevation at places that already came from the gazetteer.

Solar position: NOAA General Solar Position equations (Spencer 1971 Fourier series), error < ~0.5 degrees,
which is far below the error of a shadow measured in a news photo.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta


def sun_elevation(lat: float, lon: float, when: datetime) -> float:
    """Geometric sun elevation in degrees (no refraction) at latitude / longitude for a timezone-aware time."""
    if when.tzinfo is None:
        raise ValueError("time must be timezone-aware (UTC)")
    t = when.astimezone(UTC)
    doy = t.timetuple().tm_yday
    hour = t.hour + t.minute / 60 + t.second / 3600
    leap = (t.year % 4 == 0 and t.year % 100 != 0) or t.year % 400 == 0
    g = 2 * math.pi / (366 if leap else 365) * (doy - 1 + (hour - 12) / 24)
    eqtime = 229.18 * (
        0.000075
        + 0.001868 * math.cos(g)
        - 0.032077 * math.sin(g)
        - 0.014615 * math.cos(2 * g)
        - 0.040849 * math.sin(2 * g)
    )
    decl = (
        0.006918
        - 0.399912 * math.cos(g)
        + 0.070257 * math.sin(g)
        - 0.006758 * math.cos(2 * g)
        + 0.000907 * math.sin(2 * g)
        - 0.002697 * math.cos(3 * g)
        + 0.00148 * math.sin(3 * g)
    )
    true_solar_min = hour * 60 + eqtime + 4 * lon
    ha = math.radians(true_solar_min / 4 - 180)
    phi = math.radians(lat)
    cos_zen = math.sin(phi) * math.sin(decl) + math.cos(phi) * math.cos(decl) * math.cos(ha)
    return 90 - math.degrees(math.acos(max(-1.0, min(1.0, cos_zen))))


def shadow_elevation(object_height: float, shadow_length: float) -> float:
    """Sun elevation implied by a vertical object's shadow on level ground (same unit for both)."""
    if object_height <= 0 or shadow_length <= 0:
        raise ValueError("height and shadow length must be positive")
    return math.degrees(math.atan2(object_height, shadow_length))


@dataclass(frozen=True)
class ShadowFit:
    verdict: str  # consistent | inconsistent | sun_below_horizon
    expected_deg: float  # sun elevation at the place at the closest checked time
    delta_deg: float  # |expected - measured| at the best checked time


def fit(
    lat: float,
    lon: float,
    when: datetime,
    measured_deg: float,
    tolerance_deg: float = 2.0,
    time_uncertainty_min: int = 0,
    step_min: int = 5,
) -> ShadowFit:
    """Best agreement within [when - u, when + u]. 'sun_below_horizon' when the sun was down the whole window
    (a shadow photo cannot be from there at that time)."""
    offsets = range(-time_uncertainty_min, time_uncertainty_min + 1, step_min) if time_uncertainty_min else [0]
    best: tuple[float, float] | None = None
    any_up = False
    for off in offsets:
        e = sun_elevation(lat, lon, when + timedelta(minutes=off))
        if e > 0:
            any_up = True
            d = abs(e - measured_deg)
            if best is None or d < best[1]:
                best = (e, d)
    if not any_up or best is None:
        e = sun_elevation(lat, lon, when)
        return ShadowFit("sun_below_horizon", round(e, 1), round(abs(e - measured_deg), 1))
    e, d = best
    return ShadowFit("consistent" if d <= tolerance_deg else "inconsistent", round(e, 1), round(d, 1))
