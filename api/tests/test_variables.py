from datetime import date, datetime

from variables import _get_ssc_variables

_SSC_VARS = {
    'temperature', 'salinity', 'total_alkalinity', 'dissolved_oxygen',
    'dissolved_inorganic_carbon', 'ph_total', 'omega_arag', 'omega_cal',
    'nitrate', 'diatoms', 'flagellates',
}


class FakeResult:
    def __init__(self, rows):
        self.result_rows = rows


class FakeChClient:
    def __init__(self, sync_dates):
        self.sync_dates = sync_dates
        self.closed = False

    def command(self, query, **kwargs):
        pass

    def query(self, query, parameters=None):
        q = " ".join(query.lower().split())
        if "from salishseacast_sync_log" in q:
            return FakeResult([(d,) for d in self.sync_dates])
        raise AssertionError(f"unexpected query: {query}")

    def close(self):
        self.closed = True


def test_get_ssc_variables_expands_24_hourly_dts(monkeypatch):
    fake = FakeChClient(sync_dates=[date(2026, 1, 1), date(2026, 1, 2)])
    monkeypatch.setattr('variables.get_ch_client', lambda: fake)

    variables = _get_ssc_variables()

    assert {v['var'] for v in variables} == _SSC_VARS
    assert fake.closed

    temp = next(v for v in variables if v['var'] == 'temperature')
    assert len(temp['dts']) == 48  # 2 days x 24 hours
    assert temp['dts'][0] == datetime(2026, 1, 1, 0, 30)
    assert temp['dts'][23] == datetime(2026, 1, 1, 23, 30)
    assert temp['dts'][24] == datetime(2026, 1, 2, 0, 30)
    assert temp['precision'] == 0.01
    assert temp['unit'] == '°C'
    assert temp['colormap'] == 'thermal'
    assert temp['source'] == 'SalishSeaCast'
    assert len(temp['depths']) == 41  # 40 native sigma levels + the -1 bottom layer
    assert temp['depths'][0] == 0.5
    assert temp['depths'][-2] == 441.5  # deepest native sigma level
    assert temp['depths'][-1] == -1
    assert temp['bounds'][0] < temp['bounds'][2]  # min_lon < max_lon

    # All variables share the exact same dts/depths/bounds, since they move
    # through the pipeline as a bundle (see _get_ssc_variables docstring).
    for v in variables:
        assert v['dts'] == temp['dts']
        assert v['depths'] == temp['depths']
        assert v['bounds'] == temp['bounds']


def test_get_ssc_variables_no_synced_dates(monkeypatch):
    fake = FakeChClient(sync_dates=[])
    monkeypatch.setattr('variables.get_ch_client', lambda: fake)

    variables = _get_ssc_variables()
    assert len(variables) == 11
    assert all(v['dts'] == [] for v in variables)


class FakeLoClient:
    def __init__(self, days, exists=1):
        self.days, self.exists = days, exists

    def command(self, query, **kwargs):
        return self.exists

    def query(self, query, parameters=None):
        return FakeResult(self.days)

    def close(self):
        pass


def test_lo_variables_expand_each_days_steps(monkeypatch):
    from variables import _get_lo_variables
    days = [(date(2026, 12, 1), 6, date(2026, 12, 1)), (date(2026, 12, 2), 1, date(2026, 12, 1))]
    monkeypatch.setattr('variables.get_ch_client', lambda: FakeLoClient(days))

    variables = _get_lo_variables()

    assert len(variables) == 10
    temp = next(v for v in variables if v['var'] == 'temperature')
    assert temp['dts'][0] == datetime(2026, 12, 1, 0, 0)
    assert temp['dts'][5] == datetime(2026, 12, 1, 20, 0)
    assert temp['dts'][-1] == datetime(2026, 12, 2, 0, 0) and len(temp['dts']) == 7
    assert temp['source'] == 'LiveOcean' and temp['forecast'] and temp['stepHours'] == 4
    assert temp['runDate'] == '2026-12-01' and temp['depths'][-1] == -1


def test_lo_variables_absent_until_synced(monkeypatch):
    from variables import _get_lo_variables
    monkeypatch.setattr('variables.get_ch_client', lambda: FakeLoClient([], exists=0))
    assert _get_lo_variables() == []


def test_get_ssc_variables_limits_dts_to_retention_window(monkeypatch):
    # newest 2026-12-01, 92 days -> first date offered 2026-09-01
    fake = FakeChClient(sync_dates=[date(2026, 8, 30), date(2026, 8, 31), date(2026, 9, 1), date(2026, 12, 1)])
    monkeypatch.setattr('variables.get_ch_client', lambda: fake)
    monkeypatch.setattr('variables.HOURLY_RETENTION_DAYS', 92)

    temp = next(v for v in _get_ssc_variables() if v['var'] == 'temperature')
    assert len(temp['dts']) == 48
    assert temp['dts'][0] == datetime(2026, 9, 1, 0, 30)
