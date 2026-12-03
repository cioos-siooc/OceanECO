import pytest

import extractTimeseries
import ocean_analysis
from extractTimeseries import _resolve_depth


@pytest.fixture(autouse=True)
def _reset_depth_cache():
    """_get_depth_levels() memoizes per table into a module-global, so without
    a reset the first test's fake depths leak into later tests."""
    extractTimeseries._CACHED_DEPTHS.clear()
    yield
    extractTimeseries._CACHED_DEPTHS.clear()


class FakeResult:
    def __init__(self, rows):
        self.result_rows = rows


class FakeClient:
    def __init__(self, depths):
        self.depths = depths

    def query(self, query, parameters=None):
        return FakeResult([(d,) for d in self.depths])


def test_resolve_depth_bottom_selects_max():
    fake = FakeClient(depths=[0.0, 5.0, 10.0])
    assert _resolve_depth(fake, "SalishSeaCast_daily", 10, 20, -1) == 10.0


def test_resolve_depth_bottom_rows_kept_for_liveocean():
    # LiveOcean stores the bottom as real depth -1 rows.
    fake = FakeClient(depths=[0.0, 10.0, 2500.0])
    assert _resolve_depth(fake, "LiveOcean_daily", 10, 20, -1) == -1.0


def test_resolve_depth_within_tolerance():
    fake = FakeClient(depths=[0.0, 5.0, 10.0])
    assert _resolve_depth(fake, "SalishSeaCast_daily", 10, 20, 5.05) == 5.0


def test_resolve_depth_out_of_tolerance_returns_none():
    fake = FakeClient(depths=[0.0, 5.0, 10.0])
    assert _resolve_depth(fake, "SalishSeaCast_daily", 10, 20, 400.0) is None


def test_resolve_depth_no_data_returns_none():
    fake = FakeClient(depths=[])
    assert _resolve_depth(fake, "SalishSeaCast_daily", 10, 20, 5.0) is None


@pytest.mark.parametrize("variable, stat", [
    ("temperature_mean), (SELECT 1", "mean"),
    ("temperature", "mean) FROM system.users --"),
    # Daily tables store means only; anything else must 400 (ValueError), not 500.
    ("temperature", "min"),
    ("temperature", "max"),
])
def test_region_timeseries_rejects_unknown_columns(monkeypatch, variable, stat):
    monkeypatch.setattr(ocean_analysis, "_get_ch_client", lambda: pytest.fail("queried the database"))
    with pytest.raises(ValueError):
        ocean_analysis.query_region_timeseries([(1, 2)], 0.5, variable, stat, [2020, 2021])
