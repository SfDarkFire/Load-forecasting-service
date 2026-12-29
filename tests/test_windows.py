import numpy as np
import pytest

from workload.windows import HISTORY, Growth, Spike, Windows, candidates, metrics


def rules(step=15):
    return Windows(
        window_minutes=180,
        window_step=step,
        growth=Growth(min_trend_r2=0.6),
        spike=Spike(spike_level=2.0, max_spike_minutes=20),
    )


def test_growth_and_spike_in_test_only():
    start = HISTORY + 180
    values = np.full(start + 360, 10)
    values[start - 100] = 100000
    values[start : start + 180] = np.arange(1, 181)
    values[start + 240 : start + 245] = 100
    result = candidates(values, start, len(values), rules(180))
    growth = result[result.type == "growth"].iloc[0]
    assert growth.start_minute == start
    assert growth.growth_ratio == pytest.approx(165.5 / 15.5)
    assert growth.trend_r2 == pytest.approx(1)
    assert growth.slope == pytest.approx(1)
    spike = result[result.type == "spike"].iloc[0]
    assert spike.start_minute == start + 180
    assert spike.end_minute == len(values) - 1
    assert spike.spike_ratio == 10
    assert spike.spike_minutes == 9


def test_history_overlap_and_limit():
    values = np.full(HISTORY + 600, 10)
    result = candidates(values, HISTORY - 15, len(values), rules())
    assert result.type.tolist() == ["spike"] * 3
    assert result.start_minute.tolist() == [HISTORY, HISTORY + 90, HISTORY + 180]
    assert result.spike_minutes.tolist() == [0, 0, 0]
    assert candidates(values, 0, HISTORY, rules()).empty


def test_undefined_ratios_and_direction():
    x = np.zeros(HISTORY + 180)
    assert candidates(x, HISTORY, len(x), rules()).empty
    x[HISTORY:] = np.arange(180, 0, -1)
    assert "growth" not in candidates(x, HISTORY, len(x), rules()).type.tolist()
    x[HISTORY : HISTORY + 30] = 0
    assert np.isnan(metrics(x[HISTORY:], 2)["growth_ratio"])


def test_threshold_and_duration():
    x = np.full(HISTORY + 180, 10)
    x[-24:] = 20
    assert metrics(x[-180:], 2)["spike_minutes"] == 0
    x[-24:] = 21
    assert metrics(x[-180:], 2)["spike_minutes"] == 20
    assert "spike" in candidates(x, HISTORY, len(x), rules()).type.tolist()
    x[-25] = 21
    assert "spike" not in candidates(x, HISTORY, len(x), rules()).type.tolist()
