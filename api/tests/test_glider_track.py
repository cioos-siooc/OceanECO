import gliders


def test_simplify_keeps_vertices_within_the_max_step():
    # A straight line sampled hourly for three days: RDP alone keeps two ends.
    pts = [(i * 0.01, 49.0, i * 3600) for i in range(72)]
    assert len(gliders._simplify(pts, 0.002)) == 2
    kept = gliders._simplify(pts, 0.002, 12 * 3600)
    steps = [b[2] - a[2] for a, b in zip(kept, kept[1:])]
    assert kept[0] == pts[0] and kept[-1] == pts[-1]
    assert max(steps) <= 12 * 3600


def test_simplify_leaves_a_real_data_gap_as_one_step():
    pts = [(0.0, 49.0, 0), (0.01, 49.0, 3600), (0.02, 49.0, 30 * 86400), (0.03, 49.0, 30 * 86400 + 3600)]
    kept = gliders._simplify(pts, 0.002, 12 * 3600)
    assert any(b[2] - a[2] > 12 * 3600 for a, b in zip(kept, kept[1:]))
    assert kept[0] == pts[0] and kept[-1] == pts[-1]


def test_argo_sections_fill_gaps_inside_a_profile_only():
    import numpy as np
    from gliders import _fill_vertical_gaps
    grid = np.array([[np.nan], [1.0], [np.nan], [np.nan], [4.0], [np.nan]])
    _fill_vertical_gaps(grid)
    assert np.isnan(grid[0, 0]) and np.isnan(grid[5, 0])
    assert grid[2, 0] == 2.0 and grid[3, 0] == 3.0


def test_glider_profile_reads_the_nearest_profile_and_argo_tables(monkeypatch):
    from datetime import datetime

    class Result:
        def __init__(self, rows): self.result_rows = rows

    class Client:
        def __init__(self): self.queries = []
        def query(self, q, parameters=None):
            self.queries.append((q, parameters))
            if "GROUP BY profile" in q:
                return Result([(41, datetime(2024, 6, 13), 49.4, -133.7)])
            return Result([(0.5, 10.0), (2.0, 9.5)])
        def close(self): pass

    client = Client()
    monkeypatch.setattr(gliders, "get_ch_client", lambda: client)
    out = gliders.glider_profile("argo-4902679", 40, "temperature")
    assert out["profile"] == 41 and out["depth"] == [0.5, 2.0] and out["model"] is None
    assert all("argo_profile_values" in q for q, _ in client.queries)
    assert client.queries[1][1]["p"] == 41


def test_levels_to_rows_interpolates_and_stops_at_seafloor():
    import numpy as np
    from gliders import _levels_to_rows

    levels = [0.5, 10.0, 20.0, 50.0]
    # Column 0 reaches 20 m (the 50 m level is below its seafloor); column 1 has no model.
    values = np.array([[10.0, np.nan], [8.0, np.nan], [6.0, np.nan], [np.nan, np.nan]])
    out = _levels_to_rows(levels, values, [0.0, 5.0, 15.0, 20.0, 30.0])
    assert out[:, 0].tolist()[:4] == [10.0, 10.0 - 2 * 4.5 / 9.5, 7.0, 6.0]
    assert np.isnan(out[4, 0]) and np.isnan(out[:, 1]).all()


def test_levels_to_rows_reaches_the_seafloor_through_the_bottom_value():
    import numpy as np
    from gliders import _levels_to_rows

    # The 100 m level is under this 80 m seafloor: the bottom value carries the column to 80 m.
    values = np.array([[10.0], [6.0], [np.nan]])
    out = _levels_to_rows([0.0, 50.0, 100.0], values, [40.0, 65.0, 80.0, 90.0], [(80.0, 5.0)])
    assert out[:3, 0].tolist() == [6.8, 5.5, 5.0] and np.isnan(out[3, 0])
