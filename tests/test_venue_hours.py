"""The open_past heuristic for OSM opening_hours strings (PRD §5.3).

The critical property: absence of information must never count as "open late"
(that direction is safe) — and, symmetrically, the parser must catch late and
past-midnight ranges, which carry the whole eyes-on-the-street signal.
"""

from __future__ import annotations

import pytest

from ingest.venues import open_past


@pytest.mark.parametrize(
    "hours",
    [
        "24/7",
        "Mo-Su 18:00-02:00",       # wraps past midnight
        "Mo-Fr 10:00-23:00",       # closes after the 22:00 cutoff
        "Mo-Th 11:00-22:30; Fr-Sa 11:00-01:00",
        "open 24 hours",
    ],
)
def test_open_late(hours):
    assert open_past(hours)


@pytest.mark.parametrize(
    "hours",
    [
        "Mo-Su 09:00-17:00",
        "Mo-Fr 08:30-16:00; Sa 10:00-14:00",
        "sunrise-sunset",           # no parseable times -> not counted
        "",
        None,                       # missing tag: unknown, never "open late"
        123,                        # junk type
    ],
)
def test_not_open_late(hours):
    assert not open_past(hours)
