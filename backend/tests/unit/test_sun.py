from datetime import UTC, datetime, timedelta, timezone

import pytest

from app.domain.sun import fit, shadow_elevation, sun_elevation


def test_known_sun_elevations():
    # equinox noon at the equator / Greenwich: sun near zenith
    assert sun_elevation(0, 0, datetime(2026, 3, 20, 12, 7, tzinfo=UTC)) > 88
    # June solstice local noon at the Tropic of Cancer: ~90
    assert sun_elevation(23.44, 0, datetime(2026, 6, 21, 12, 2, tzinfo=UTC)) > 89
    # Ankara (39.93N, 32.86E) on 2026-12-21 local noon (~09:50 UTC): ~26.6 deg
    assert sun_elevation(39.93, 32.86, datetime(2026, 12, 21, 9, 50, tzinfo=UTC)) == pytest.approx(26.6, abs=0.6)
    # midnight: below horizon
    assert sun_elevation(39.93, 32.86, datetime(2026, 12, 21, 21, 0, tzinfo=UTC)) < 0


def test_aware_time_required_and_offsets_equal():
    with pytest.raises(ValueError):
        sun_elevation(0, 0, datetime(2026, 1, 1, 12))
    t = datetime(2026, 5, 1, 9, 0, tzinfo=UTC)
    local = t.astimezone(timezone(timedelta(hours=3)))
    assert sun_elevation(41, 29, t) == pytest.approx(sun_elevation(41, 29, local))


def test_shadow_elevation():
    assert shadow_elevation(1, 1) == pytest.approx(45)
    with pytest.raises(ValueError):
        shadow_elevation(0, 2)


def test_fit_verdicts_and_time_window():
    t = datetime(2026, 12, 21, 9, 50, tzinfo=UTC)
    assert fit(39.93, 32.86, t, 26.6).verdict == "consistent"
    assert fit(39.93, 32.86, t, 60).verdict == "inconsistent"
    assert fit(39.93, 32.86, datetime(2026, 12, 21, 21, 0, tzinfo=UTC), 20).verdict == "sun_below_horizon"
    # one hour earlier the sun is lower; a +/-60 min window recovers the match
    early = sun_elevation(39.93, 32.86, t - timedelta(minutes=60))
    assert fit(39.93, 32.86, t, early).verdict == "inconsistent" or abs(early - 26.6) <= 2
    assert fit(39.93, 32.86, t, early, time_uncertainty_min=60).verdict == "consistent"
