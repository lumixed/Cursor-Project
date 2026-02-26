"""Sunrise / sunset for Vancouver (PRD §6.4).

Time of day modulates the darkness and emptiness penalties, and the day/night
boundary must use a real solar calculation, not a fixed clock — Vancouver's
seasonal swing is large (December sunset is before 16:30, June after 21:00).

Implements the classic "Sunrise/Sunset Algorithm" (US Naval Observatory almanac)
with no external dependency, then converts UTC to local time using the correct
DST-aware offset for the date.
"""

from __future__ import annotations

import calendar
import math
from dataclasses import dataclass
from datetime import date

from core import config

_ZENITH = 90.833  # official sunrise/sunset zenith (with atmospheric refraction)


def _norm(x: float, hi: float) -> float:
    return x % hi


def _utc_event(d: date, lat: float, lng: float, rising: bool) -> float | None:
    """UTC decimal hour of sunrise (rising=True) or sunset for the date.

    Returns None on polar day/night (never for Vancouver's latitude).
    """
    N = d.timetuple().tm_yday
    lng_hour = lng / 15.0
    t = N + ((6 if rising else 18) - lng_hour) / 24.0

    M = 0.9856 * t - 3.289  # sun's mean anomaly (deg)
    # Sun's true longitude (deg).
    L = M + 1.916 * math.sin(math.radians(M)) + 0.020 * math.sin(math.radians(2 * M)) + 282.634
    L = _norm(L, 360.0)

    # Right ascension, put in the same quadrant as L.
    RA = math.degrees(math.atan(0.91764 * math.tan(math.radians(L))))
    RA = _norm(RA, 360.0)
    RA += (math.floor(L / 90.0) * 90.0) - (math.floor(RA / 90.0) * 90.0)
    RA /= 15.0  # to hours

    sin_dec = 0.39782 * math.sin(math.radians(L))
    cos_dec = math.cos(math.asin(sin_dec))
    cos_H = (math.cos(math.radians(_ZENITH)) - sin_dec * math.sin(math.radians(lat))) / (
        cos_dec * math.cos(math.radians(lat))
    )
    if cos_H > 1 or cos_H < -1:
        return None

    H = 360.0 - math.degrees(math.acos(cos_H)) if rising else math.degrees(math.acos(cos_H))
    H /= 15.0
    T = H + RA - 0.06571 * t - 6.622
    return _norm(T - lng_hour, 24.0)


@dataclass(frozen=True)
class SunTimes:
    sunrise: float  # local decimal hour
    sunset: float

    def is_night(self, hour: float) -> bool:
        return hour < self.sunrise or hour >= self.sunset


def _nth_sunday(year: int, month: int, n: int) -> date:
    sundays = [
        d
        for d in calendar.Calendar().itermonthdates(year, month)
        if d.month == month and d.weekday() == 6
    ]
    return sundays[n - 1]


def _pacific_offset(d: date) -> float:
    """Pacific Time UTC offset in hours (-7 PDT / -8 PST).

    Computed from the fixed US/Canada rule (DST: 2nd Sunday Mar -> 1st Sunday
    Nov) rather than the system tz database, which is unreliable on this host.
    """
    dst_start = _nth_sunday(d.year, 3, 2)
    dst_end = _nth_sunday(d.year, 11, 1)
    return -7.0 if dst_start <= d < dst_end else -8.0


def sun_times(
    d: date | None = None,
    lat: float = config.VANCOUVER_LAT,
    lng: float = config.VANCOUVER_LNG,
) -> SunTimes:
    d = d or date.today()
    offset = _pacific_offset(d)

    sr = _utc_event(d, lat, lng, rising=True)
    ss = _utc_event(d, lat, lng, rising=False)
    # Fallbacks (never hit at Vancouver's latitude): treat as all-day.
    sr = 0.0 if sr is None else _norm(sr + offset, 24.0)
    ss = 24.0 if ss is None else _norm(ss + offset, 24.0)
    return SunTimes(sunrise=sr, sunset=ss)
