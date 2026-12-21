from datetime import datetime

import pytest

import obs_area


class FakeResult:
    def __init__(self, rows):
        self.result_rows = rows
        self.first_row = rows[0] if rows else None


class FakeClient:
    """Answers each of obs_area's queries by the table it reads, and records them."""

    def __init__(self, tables):
        self.tables = tables
        self.queries = []

    def query(self, query, parameters=None, external_data=None, settings=None):
        q = " ".join(query.lower().split())
        self.queries.append((q, parameters, external_data))
        # The band's query reads every source table: answered only when a test asks.
        if "quantiles(" in q and "quantiles(" not in self.tables:
            return FakeResult([])
        for key, rows in self.tables.items():
            if key in q:
                return FakeResult(rows)
        return FakeResult([])

    def close(self):
        pass


SENSOR = "7ec78034-b369-43c5-9261-e275eab566c4"


@pytest.fixture(autouse=True)
def no_model(monkeypatch):
    """No model unless a test asks: its grid lookup needs the real database."""
    monkeypatch.setattr(obs_area, "_model_levels", lambda *a: [])


def test_rebin_weights_means_by_count():
    rows = [("a", datetime(2024, 1, 1), 10.0, 9.0, 11.0, 3, 50.0, 11.0),
            ("a", datetime(2024, 1, 20), 20.0, 19.0, 21.0, 1, 54.0, None),
            ("a", datetime(2024, 1, 21), 20.0, 19.0, 21.0, 1, 54.0, 15.0)]
    [(p, b, mean, lo, hi, n, depth, model)] = obs_area._rebin(rows, "month")
    assert (p, b, n, lo, hi) == ("a", datetime(2024, 1, 1), 5, 9.0, 21.0)
    assert mean == pytest.approx(14.0)
    assert depth == pytest.approx(51.6)
    # Weighted by the counts of the rows that have a model.
    assert model == pytest.approx(12.0)


def test_week_bins_start_on_monday():
    assert obs_area._bin_start(datetime(2024, 1, 7, 15), "week") == datetime(2024, 1, 1)


def test_only_listed_sources_are_read(monkeypatch):
    client = FakeClient({})
    monkeypatch.setattr(obs_area, "get_ch_client", lambda: client)
    out = obs_area.obs_area("temperature", 49.0, -123.4, 5, 0, 100)
    assert client.queries == []
    assert out["platforms"] == [] and out["points"]["time"] == []


def test_sensor_depth_uses_catalog_depth_for_fixed_sensors(monkeypatch):
    client = FakeClient({
        "from sensors final": [(SENSOR, "IOS SOGS 150 m", 49.03, -123.42, 150.0, "DFO IOS", 1200.0)],
        "from sensor_timeseries": [(SENSOR, datetime(2008, 10, 22), 9.1, 9.0, 9.2, 24, 150.0, None)],
    })
    monkeypatch.setattr(obs_area, "get_ch_client", lambda: client)
    out = obs_area.obs_area("temperature", 49.03, -123.42, 5, 100, 200, sensor_ids=[SENSOR, "not-a-uuid"])
    series_q, params, _ = next(q for q in client.queries if "from sensor_timeseries" in q[0])
    # Fixed-depth rows are stored at depth 0: the depth range must test the catalog depth.
    assert "if(transform(" in series_q and params["sdep"] == [150.0]
    assert next(p for q, p, _ in client.queries if "from sensors final" in q)["ids"] == [SENSOR]
    assert out["platforms"][0]["distanceKm"] == 1.2
    assert out["points"]["value"] == [9.1] and out["points"]["platform"] == [0]


def test_casts_are_averaged_over_the_depth_range(monkeypatch):
    client = FakeClient({
        # Values first: their query also reads ship_casts, in the subquery picking the casts.
        "from ship_cast_values": [("c1", 9.5, 9.0, 10.0, 12, 60.0, None)],
        "from ship_casts final": [("c1", "ctd", datetime(2020, 5, 1, 12), 49.0, -123.4, "2020-01", 300.0)],
    })
    monkeypatch.setattr(obs_area, "get_ch_client", lambda: client)
    out = obs_area.obs_area("temperature", 49.0, -123.4, 5, 0, 120, casts=True, diel="night")
    assert out["platforms"][0]["type"] == "ctd"
    assert out["points"]["time"] == ["2020-05-01T12:00:00Z"]
    assert out["castsTotal"] == 1 and not out["castsTruncated"]
    casts_q = next(q for q, _, _ in client.queries if "from ship_casts final" in q)
    assert "and not (sin(radians(latitude))" in casts_q


@pytest.mark.parametrize("kw", [
    {"radius_km": 0}, {"radius_km": 500}, {"depth_min": 50, "depth_max": 10},
    {"diel": "dusk"}, {"bin": "decade"}, {"variable": "nope"},
])
def test_bad_boxes_are_rejected(kw):
    args = {"variable": "temperature", "lat": 49.0, "lon": -123.4, "radius_km": 5, "depth_min": 0, "depth_max": 100}
    args.update(kw)
    with pytest.raises(ValueError):
        obs_area.obs_area(**args)


@pytest.mark.parametrize("unit", ["week", "month", "year"])
def test_wide_bins_are_datetimes(unit):
    # ClickHouse's toStartOfWeek/Month/Year return Dates, which don't sort
    # against the casts' datetimes.
    assert obs_area._BIN_SQL[unit].startswith("toDateTime64(")


def test_gliders_carry_sampled_fixes(monkeypatch):
    client = FakeClient({
        "grouparraysample": [("g1", [(-134.2, 49.2, 50.0), (-134.21, 49.21, 120.0)])],
        "from glider_deployments final": [("g1",)],
        "from glider_profiles": [("g1", datetime(2021, 2, 1), 7.1, 6.9, 7.3, 40, 80.0, 49.2, -134.2, None)],
    })
    monkeypatch.setattr(obs_area, "get_ch_client", lambda: client)
    out = obs_area.obs_area("temperature", 49.2, -134.2, 30, 0, 500, glider_ids=["g1"], bin="day")
    assert out["platforms"][0]["samples"] == [[-134.2, 49.2, 50.0], [-134.21, 49.21, 120.0]]


def test_argo_floats_read_their_own_tables_and_skip_the_glider_bbox(monkeypatch):
    client = FakeClient({
        "grouparraysample": [("argo-4902585", [(-134.5, 53.0, 10.0)])],
        "from argo_profile_values": [("argo-4902585", datetime(2024, 3, 1), 7.1, 6.9, 7.3, 12, 40.0, 53.0, -134.5, None)],
    })
    monkeypatch.setattr(obs_area, "get_ch_client", lambda: client)
    out = obs_area.obs_area("temperature", 53.0, -134.5, 100, 0, 100, glider_ids=["argo-4902585"], bin="day")
    assert [(p["id"], p["type"]) for p in out["platforms"]] == [("argo-4902585", "argo")]
    assert not any("glider_deployments" in q or "from glider_profiles" in q for q, _, _ in client.queries)
    # Rows and the band name the ids g_argo; the 3D samples, g.
    assert all(p.get("g", p.get("g_argo")) == ["argo-4902585"] for q, p, _ in client.queries if "argo_profile_values" in q)


def test_model_is_sampled_per_level_where_observed_and_count_weighted(monkeypatch):
    from scipy.spatial import cKDTree
    import numpy as np
    monkeypatch.setattr(obs_area, "_model_levels", lambda *a: [0.5, 10.0])
    monkeypatch.setattr(obs_area.grid_lookup, "_build_kdtree",
                        lambda table: (cKDTree([[-123.42, 49.03]]), np.array([200]), np.array([400])))
    day = datetime(2024, 5, 1)
    client = FakeClient({
        "from sensors final": [(SENSOR, "Profiler", 49.03, -123.42, -1.0, "ONC", 0.0)],
        # One day's bin, split over two model levels: 3 obs near 0.5 m, 1 near 10 m.
        "from sensor_timeseries": [(SENSOR, day, 10.0, 9.0, 11.0, 3, 1.0, 0.5),
                                   (SENSOR, day, 8.0, 8.0, 8.0, 1, 9.0, 10.0)],
        "from salishseacast_daily": [(200, 400, 0.5, day.date(), 11.0), (200, 400, 10.0, day.date(), 7.0)],
    })
    monkeypatch.setattr(obs_area, "get_ch_client", lambda: client)
    out = obs_area.obs_area("temperature", 49.03, -123.42, 5, 0, 20, sensor_ids=[SENSOR], bin="day")
    assert out["points"]["value"] == [pytest.approx(9.5)]
    assert out["points"]["model"] == [pytest.approx(10.0)]
    ext = next(q[2] for q in client.queries if "from salishseacast_daily" in q[0])
    assert ext.files[0].data == b"200\t400\t0.5\t2024-05-01\n200\t400\t10.0\t2024-05-01\n"


def test_points_have_no_model_without_one(monkeypatch):
    client = FakeClient({
        "from sensors final": [(SENSOR, "S", 49.03, -123.42, 5.0, "X", 0.0)],
        "from sensor_timeseries": [(SENSOR, datetime(2024, 5, 1), 9.0, 9.0, 9.0, 1, 5.0, None)],
    })
    monkeypatch.setattr(obs_area, "get_ch_client", lambda: client)
    out = obs_area.obs_area("temperature", 49.03, -123.42, 5, 0, 20, sensor_ids=[SENSOR])
    assert out["points"]["model"] is None


def test_by_depth_averages_casts_per_kind_and_level_and_skips_the_model(monkeypatch):
    t = datetime(2020, 5, 1)
    client = FakeClient({
        "from ship_cast_values": [("casts-ctd", t, 9.5, 9.0, 10.0, 4, 2.0, 49.0, -123.4, 2.0),
                                  ("casts-ctd", t, 8.0, 7.9, 8.1, 6, 50.0, 49.0, -123.4, 50.0),
                                  ("casts-bottle", t, 8.2, 8.2, 8.2, 1, 50.0, 49.0, -123.4, 50.0)],
        "from ship_casts final": [(40,)],
    })
    monkeypatch.setattr(obs_area, "get_ch_client", lambda: client)
    monkeypatch.setattr(obs_area, "_model_levels", lambda *a: pytest.fail("no model in the Depth view"))
    out = obs_area.obs_area("temperature", 49.0, -123.4, 5, 0, 120, casts=True, by_depth=True)
    assert [p["type"] for p in out["platforms"]] == ["bottle", "ctd"]
    assert sorted(out["points"]["depth"]) == [2.0, 50.0, 50.0]
    assert out["points"]["model"] is None
    assert out["castsTotal"] == 40 and not out["castsTruncated"]
    assert not any("limit" in q for q, _, _ in client.queries)
    assert next(p for q, p, _ in client.queries if "from ship_cast_values" in q)["lv"][:2] == [0.0, 1.0]


def test_band_pools_raw_values_per_bin_width(monkeypatch):
    client = FakeClient({
        "quantiles(": [("month", datetime(2008, 10, 1), [9.0, 9.2], 24), ("year", datetime(2008, 1, 1), [9.0, 9.2], 24)],
        "from sensors final": [(SENSOR, "IOS SOGS 150 m", 49.03, -123.42, 150.0, "DFO IOS", 1200.0)],
        "from sensor_timeseries": [(SENSOR, datetime(2008, 10, 1), 9.1, 9.0, 9.2, 24, 150.0, None)],
    })
    monkeypatch.setattr(obs_area, "get_ch_client", lambda: client)
    out = obs_area.obs_area("temperature", 49.03, -123.42, 5, 100, 200, sensor_ids=[SENSOR], bin="month")
    q, params, _ = next(x for x in client.queries if "quantiles(" in x[0])
    # Raw rows, not the per-platform bins; only the bin and wider ones.
    assert "from sensor_timeseries" in q and "group by sensor_id" not in q and params["sdep"] == [150.0]
    assert "('month'," in q and "('year'," in q and "('week'," not in q
    assert out["band"]["month"] == {"time": ["2008-10-01T00:00:00Z"], "p10": [9.0], "p90": [9.2], "n": [24]}


def test_depth_view_has_no_band(monkeypatch):
    client = FakeClient({
        "from sensors final": [(SENSOR, "IOS SOGS 150 m", 49.03, -123.42, 150.0, "DFO IOS", 1200.0)],
    })
    monkeypatch.setattr(obs_area, "get_ch_client", lambda: client)
    out = obs_area.obs_area("temperature", 49.03, -123.42, 5, 100, 200, sensor_ids=[SENSOR], by_depth=True)
    assert out["band"] == {} and not any("quantiles(" in q for q, _, _ in client.queries)


def test_a_polygon_narrows_the_circle(monkeypatch):
    client = FakeClient({"from ship_casts final": []})
    monkeypatch.setattr(obs_area, "get_ch_client", lambda: client)
    ring = [[-123.55, 48.70], [-123.45, 48.66], [-123.555, 48.49]]
    obs_area.obs_area("temperature", 48.6, -123.5, 12, 0, 100, casts=True, polygon=ring)
    q, params, _ = next(q for q in client.queries if "from ship_casts final" in q[0])
    assert "pointinpolygon((longitude, latitude), {poly:multipolygon})" in q
    assert params["poly"] == [[[tuple(p) for p in ring]]]


@pytest.mark.parametrize("polygon", [[[0, 0], [1, 1]], [[0, 0], [1, 1], [200, 0]], [[0, 0], [1, float("nan")], [1, 0]],
                                     [], [[[[0, 0], [1, 1]]]], [[[[0, 0], [1, 1], [1, 0]], []]], [["a", "b"]]])
def test_bad_polygons_are_rejected(polygon):
    with pytest.raises(ValueError):
        obs_area.obs_area("temperature", 49.0, -123.4, 5, 0, 100, polygon=polygon)


def test_in_polygon_is_even_odd():
    import numpy as np
    ring = [(0, 0), (4, 0), (4, 4), (0, 4)]
    lon, lat = np.array([2, 5, 2, -1]), np.array([2, 2, 3.9, 1])
    assert obs_area.in_polygon(lon, lat, [[ring]]).tolist() == [True, False, True, False]


def test_in_polygon_takes_holes_and_parts():
    import numpy as np
    mp = obs_area.check_polygon([[[[0, 0], [4, 0], [4, 4], [0, 4], [0, 0]], [[1, 1], [1, 2], [2, 2], [2, 1], [1, 1]]],
                                 [[[10, 10], [11, 10], [11, 11], [10, 11], [10, 10]]]])
    lon, lat = np.array([0.5, 1.5, 10.5, 6]), np.array([0.5, 1.5, 10.5, 6])
    assert obs_area.in_polygon(lon, lat, mp).tolist() == [True, False, True, False]
