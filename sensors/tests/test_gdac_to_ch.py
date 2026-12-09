from datetime import datetime

import pytest

from gdac_to_ch import iter_rows, pick_variants, profile_index


def _d(id_, start, end):
    return {"id": id_, "start": datetime(2022, *start), "end": datetime(2022, *end)}


def test_pick_variants():
    picked = {e["deployment_id"]: e for e in pick_variants([
        # Delayed covers the mission: it wins.
        _d("ce_1-20220101T0000", (1, 1), (3, 1)),
        _d("ce_1-20220101T0000-delayed", (1, 1), (2, 28)),
        # Delayed covers only weeks of an 8-month mission: real-time stays.
        _d("sg236-20220504T2302", (3, 25), (11, 18)),
        _d("sg236-20220504T2302-delayed", (5, 4), (5, 27)),
        # Only delayed.
        _d("SG187-20140625T1330-delayed", (6, 25), (9, 1)),
    ])}
    assert picked["ce_1-20220101T0000"]["dataset"] == "ce_1-20220101T0000-delayed"
    assert picked["ce_1-20220101T0000"]["provider"] == "OOI Endurance"
    assert picked["sg236-20220504T2302"]["variant"] == "realtime"
    assert picked["SG187-20140625T1330"]["provider"] == "UW APL"


def test_parse_binned_csv(tmp_path):
    path = tmp_path / "b.csv"
    path.write_text(
        "profile_id,time,latitude,longitude,depth,temperature,oxygen,density\n"
        ",UTC,degrees_north,degrees_east,m,Celsius,micromol/kg,kg m-3\n"
        # Profile 9 comes first in the file but is later in time.
        "9,2026-12-02T20:00:00Z,47.0,-125.0,0.0,10.0,200.0,1020.0\n"
        "9,2026-12-02T20:00:00Z,47.0,-125.0,1.0,99.0,200.0,NaN\n"
        "3,2026-12-02T18:00:00Z,46.9,-124.9,0.0,11.0,NaN,1024.0\n"
        # A fix in radians: dropped.
        "5,2026-12-02T19:00:00Z,0.82,-2.18,0.0,11.0,200.0,1024.0\n"
    )
    index = profile_index(str(path))
    assert {pid: i for pid, (i, _) in index.items()} == {"3": 0, "9": 1}

    rows = list(iter_rows(str(path), "dep", ["temperature", "oxygen", "density"], index))
    got = {(r[1], r[5], r[6]): r[7] for r in rows}
    # 99 °C fails the gross range; µmol/kg × density/1000 → µmol/L, 1025 when density is missing.
    assert got == {
        (1, "temperature", 0.0): 10.0,
        (1, "dissolved_oxygen", 0.0): pytest.approx(204.0),
        (1, "dissolved_oxygen", 1.0): pytest.approx(205.0),
        (0, "temperature", 0.0): 11.0,
    }
    assert rows[0][2] == datetime(2026, 12, 2, 20)
