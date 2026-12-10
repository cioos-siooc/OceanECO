import gsw
import numpy as np

from onc_casts_to_ch import ML_PER_L, bin_profile, cast_values, depth_at


def test_bins_downcast_only_and_needs_two_samples():
    # 0.4 alone in bin 0; 0.6, 1.4 → bin 1; 1.5 (half up), 2.2 → bin 2; heave back to 0.9 dropped;
    # 3.0 alone in bin 3; NaN depth dropped.
    z = np.array([0.4, 0.6, 1.4, 1.5, 0.9, 2.2, 3.0, np.nan])
    v = np.array([1.0, 2.0, 3.0, 4.0, 99.0, 5.0, 6.0, 7.0])
    d, m = bin_profile(z, v)
    assert d.tolist() == [1.0, 2.0]
    assert m.tolist() == [2.5, 4.5]


def test_depth_at_interpolates_and_is_nan_outside():
    z = depth_at(np.array([0.5, 5.0]), np.array([0.0, 1.0, 2.0]), np.array([1.0, 2.0, np.nan]))
    assert z[0] == 1.5 and np.isnan(z[1])


def _series(t, **vals):
    return {k: (t, np.asarray(v, float)) for k, v in vals.items()}


def test_cast_values_units_and_saturation_fallback():
    t = np.arange(8.0)
    z = np.array([1.0, 1.1, 2.0, 2.1, 3.0, 3.1, 4.0, 4.1])
    s = {("CTD", "depth"): (t, z),
         ("CTD", "temperature"): (t, np.full(8, 10.0)),
         ("CTD", "salinity"): (t, np.full(8, 30.0)),
         ("OXYSENSOR", "oxygen_saturation"): (t, np.full(8, 50.0))}
    out = cast_values(s)
    assert out["temperature"][0].tolist() == [1.0, 2.0, 3.0, 4.0]
    expect = 0.5 * float(gsw.O2sol_SP_pt(30.0, 10.0)) * 1.025
    assert np.allclose(out["dissolved_oxygen"][1], expect)

    s[("OXYSENSOR", "oxygen_corrected")] = (t, np.full(8, 5.0))
    assert np.allclose(cast_values(s)["dissolved_oxygen"][1], 5.0 * ML_PER_L)


def test_no_depth_no_values_and_gross_range():
    t = np.arange(4.0)
    assert cast_values({("CTD", "temperature"): (t, np.ones(4))}) == {}
    out = cast_values({("CTD", "depth"): (t, np.array([1.0, 1.1, 2.0, 2.1])),
                       ("CTD", "temperature"): (t, np.array([99.0, 99.0, 9.0, 9.0]))})
    assert out["temperature"][0].tolist() == [2.0]
