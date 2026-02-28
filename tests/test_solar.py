"""Sunrise/sunset sanity for Vancouver (PRD §6.4).

Reference times from NRC Canada for Vancouver, 2026 (PDT/PST as appropriate).
Tolerance is ±25 min — the almanac algorithm is approximate, and the model only
needs the day/night boundary, not ephemeris precision.
"""

from __future__ import annotations

from datetime import date

import pytest

from core.solar import _pacific_offset, sun_times

TOL_H = 25 / 60


@pytest.mark.parametrize(
    "d, sunrise, sunset",
    [
        (date(2026, 6, 21), 5.12, 21.37),   # summer solstice ~05:07 / 21:22
        (date(2026, 12, 21), 8.08, 16.27),  # winter solstice ~08:05 / 16:16
        (date(2026, 3, 20), 7.22, 19.42),   # equinox       ~07:13 / 19:25
    ],
)
def test_known_dates(d, sunrise, sunset):
    st = sun_times(d)
    assert st.sunrise == pytest.approx(sunrise, abs=TOL_H)
    assert st.sunset == pytest.approx(sunset, abs=TOL_H)


def test_seasonal_swing_is_large():
    """The PRD's reason for a real calculation: December ≠ June by hours."""
    summer = sun_times(date(2026, 6, 21))
    winter = sun_times(date(2026, 12, 21))
    assert summer.sunset - winter.sunset > 4.5
    assert winter.sunrise - summer.sunrise > 2.5


def test_dst_boundary_2026():
    """2nd Sunday of March 2026 is Mar 8; 1st Sunday of November is Nov 1."""
    assert _pacific_offset(date(2026, 3, 7)) == -8.0
    assert _pacific_offset(date(2026, 3, 8)) == -7.0
    assert _pacific_offset(date(2026, 10, 31)) == -7.0
    assert _pacific_offset(date(2026, 11, 1)) == -8.0


def test_is_night():
    st = sun_times(date(2026, 7, 23))
    assert st.is_night(2) and st.is_night(23)
    assert not st.is_night(12)
