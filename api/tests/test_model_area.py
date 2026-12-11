from modules.model_area import level_weights

LV = [0.5, 1.5, 2.5, 10.0]


def test_level_weights_overlap_in_metres():
    assert level_weights(LV, 0, 2) == ([0.5, 1.5], [1.0, 1.0])
    # Layers end midway between centres; the last as deep below its centre as above.
    assert level_weights(LV, 0, 100) == (LV, [1.0, 1.0, 4.25, 7.5])


def test_level_weights_zero_width_and_below_bottom():
    assert level_weights(LV, 1.7, 1.7) == ([1.5], [1.0])
    assert level_weights(LV, 200, 300) == ([], [])
