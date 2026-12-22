from datetime import date, datetime

import pytest

import point_snapshot
from point_snapshot import SNAPSHOT_VARIABLES, extract_point_snapshot


class FakeResult:
    def __init__(self, rows):
        self.result_rows = rows


class FakeClient:
    """Answers the handful of query shapes point_snapshot issues."""

    def __init__(self, grid_row, model_row=None, sensor_vars_json=None):
        self.grid_row = grid_row
        self.model_row = model_row
        self.sensor_vars_json = sensor_vars_json
        self.queries = []
        self.closed = False

    def query(self, query, parameters=None):
        q = " ".join(query.lower().split())
        self.queries.append((q, parameters))
        if "from grid_ssc" in q:
            return FakeResult([self.grid_row])
        if "select variables from sensors" in q:
            return FakeResult([(self.sensor_vars_json,)] if self.sensor_vars_json else [])
        return FakeResult([self.model_row] if self.model_row else [])

    def close(self):
        self.closed = True


@pytest.fixture
def no_depth_lookup(monkeypatch):
    # Depth levels are cached per table in extractTimeseries; pin the resolver.
    monkeypatch.setattr(point_snapshot, "_resolve_depth", lambda client, table, gx, gy, depth: 0.5)


def test_hourly_reads_the_model_step_at_the_instant(monkeypatch, no_depth_lookup):
    fake = FakeClient(
        grid_row=(10, 20, 49.2, -123.5, 300.0),
        model_row=tuple(1.0 + i for i in range(len(SNAPSHOT_VARIABLES))),
    )
    monkeypatch.setattr(point_snapshot, "get_ch_client", lambda: fake)

    out = extract_point_snapshot(source="SalishSeaCast", lat=49.2, lon=-123.5, depth=0.5,
                                 dt="2026-10-21T163000")

    assert out["binMode"] == "hourly"
    model = out["model"]
    assert model["depth"] == 0.5
    assert model["values"]["temperature"] == 1.0
    assert model["values"]["total_alkalinity"] == 8.0
    q, params = fake.queries[-1]
    assert "from salishseacast_hourly" in q
    assert (params["start"], params["end"]) == (datetime(2026, 10, 21, 16), datetime(2026, 10, 21, 17))
    assert out["sensor"] is None
    assert fake.closed


def test_monthly_averages_the_daily_table(monkeypatch, no_depth_lookup):
    fake = FakeClient(grid_row=(10, 20, 49.2, -123.5, 300.0),
                      model_row=tuple([float("nan")] * len(SNAPSHOT_VARIABLES)))
    monkeypatch.setattr(point_snapshot, "get_ch_client", lambda: fake)

    out = extract_point_snapshot(source="SalishSeaCast", lat=49.2, lon=-123.5, depth=0.5, dt="2021-12")

    q, params = fake.queries[-1]
    assert "avg(temperature_mean)" in q and "from salishseacast_daily" in q
    assert (params["start"], params["end"]) == (date(2021, 12, 1), date(2022, 1, 1))
    # An empty bin is None, not NaN.
    assert out["model"]["values"]["temperature"] is None


def test_outside_domain_keeps_sensor_half(monkeypatch, no_depth_lookup):
    fake = FakeClient(
        grid_row=(10, 20, 60.0, -130.0, 80_000.0),
        sensor_vars_json='{"chlorophyll": {}, "temperature": {}, "co2_partial_pressure": {}, "salinity": {}}',
    )
    monkeypatch.setattr(point_snapshot, "get_ch_client", lambda: fake)
    series = {"temperature": [9.0, None, 10.0], "salinity": [], "chlorophyll": [1.0]}
    monkeypatch.setattr(point_snapshot, "extract_sensor_timeseries",
                        lambda sid, var, *a, **k: {"time": [], "value": series[var], "depth": 0.0})

    out = extract_point_snapshot(source="SalishSeaCast", lat=0.0, lon=0.0, depth=0.5,
                                 dt="2026-10-21", sensor_id="abc", sensor_depth=41.0)

    assert out["model"] is None
    assert out["modelError"]["code"] == "outside_model_domain"
    # Registry variables only (modelled in snapshot order, then observation-only);
    # the bin's mean, None when empty.
    assert list(out["sensor"]["variables"]) == ["temperature", "salinity", "chlorophyll"]
    assert out["sensor"]["variables"] == {"temperature": 9.5, "salinity": None, "chlorophyll": 1.0}
    # The catalog depth, not whatever depth the rows were stored at.
    assert out["sensor"]["depth"] == 41.0


def test_bad_dt_is_rejected():
    with pytest.raises(ValueError):
        extract_point_snapshot(source="SalishSeaCast", lat=49.2, lon=-123.5, depth=0.5, dt="yesterday")


def test_unknown_source_is_rejected():
    with pytest.raises(ValueError):
        extract_point_snapshot(source="NotAModel", lat=49.2, lon=-123.5, depth=0.5, dt="2026-10-21")


class PlatformClient(FakeClient):
    """Adds a glider: its latest profile, and that profile's readings."""

    def query(self, query, parameters=None):
        q = " ".join(query.lower().split())
        if "order by time desc" in q:
            self.queries.append((q, parameters))
            return FakeResult([(7, datetime(2021, 5, 1, 12, 10), 49.2, -123.5)])
        if "from glider_profiles" in q:
            self.queries.append((q, parameters))
            return FakeResult([("salinity", 2.0, 30.0), ("temperature", 2.0, 10.0),
                               ("temperature", 3.0, 9.0), ("temperature", 5.0, 8.0)])
        return super().query(query, parameters)


def test_glider_at_rest_reads_its_latest_profile(monkeypatch):
    monkeypatch.setattr(point_snapshot, "_resolve_depth", lambda c, t, x, y, depth: depth)
    monkeypatch.setattr(point_snapshot, "_seafloor", lambda *a: None)
    monkeypatch.setattr(point_snapshot, "_get_depth_levels", lambda c, t: [0.5, 1.5, 2.5])
    fake = PlatformClient(grid_row=(10, 20, 49.2, -123.5, 300.0))
    monkeypatch.setattr(point_snapshot, "get_ch_client", lambda: fake)

    out = extract_point_snapshot(source="SalishSeaCast", lat=0.0, lon=0.0, depth=0.5,
                                 dt="2021-05-04T000000", glider_id="g1")

    # The profile's own time and shallowest depth, not the ones asked for.
    assert out["dt"] == "2021-05-01T121000"
    assert out["sensor"] == {"id": "g1", "depth": 2.0, "variables": {"salinity": 30.0, "temperature": 10.0}}
    assert out["model"]["depth"] == 2.0
    # Nothing hourly that far back: the day's mean.
    assert out["binMode"] == "daily"
    assert fake.queries[-1][1]["start"] == date(2021, 5, 1)


def test_reading_at_matches_the_section_cell():
    d, v = [2.0, 3.0, 5.0, 40.0], [10.0, 9.0, 8.0, 4.0]
    at = point_snapshot._reading_at
    assert at(d, v, 2.5, 2.0, False) == 9.5        # the row's mean
    assert at(d, v, 20.0, 2.0, False) is None      # a glider's gap stays empty
    assert at(d, v, 22.5, 2.0, True) == 6.0        # Argo's is filled
    assert at(d, v, 60.0, 2.0, True) is None       # below the profile
    assert at(d, v, 0.5, None, True) == 10.0       # at rest, just above it
    assert at(d, v, 60.0, None, True) is None


@pytest.mark.parametrize("depth, floor, expected", [
    (5.0, None, 9.0),     # above the first level: that level
    (15.0, None, 8.0),    # halfway between two levels
    (30.0, None, None),   # the level below is under the seafloor, its depth unknown
    (30.0, 40.0, 5.0),    # halfway from the last level to the seafloor's row
    (45.0, 40.0, None),   # under the seafloor
])
def test_model_between_levels(monkeypatch, depth, floor, expected):
    column = {10.0: 9.0, 20.0: 7.0, 50.0: None, -1.0: 3.0}
    monkeypatch.setattr(point_snapshot, "_get_depth_levels", lambda c, t: [10.0, 20.0, 50.0])
    monkeypatch.setattr(point_snapshot, "_seafloor", lambda *a: floor)
    monkeypatch.setattr(point_snapshot, "_model_snapshot",
                        lambda c, s, la, lo, at, *a: {"depth": at, "values": {"temperature": column[float(at)]}})
    out = point_snapshot._model_between_levels(None, "LiveOcean", 0, 0, depth, "hourly", None, None)
    assert out["values"]["temperature"] == expected
