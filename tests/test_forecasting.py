import numpy as np
import pandas as pd
import pytest
from pydantic import ValidationError

from forecasting.baselines import moving_avg_15, persistence, seasonal_naive
from forecasting.config import DAY, ForecastConfig, load_forecast
from forecasting.features import build_features, training_data
from forecasting.metrics import evaluate_metrics


@pytest.mark.parametrize("t", [1440, 1498, 1499, 2879, 3200])
def test_no_future_leakage(t):
    cfg = load_forecast()
    rng = np.random.default_rng(42)
    y = rng.integers(1, 100, size=4000)
    origins = np.array([t, t + 100])
    expected = build_features(y, origins, cfg).loc[t]
    y[t + 1 :] = rng.integers(1000, 100000, size=len(y) - t - 1)
    pd.testing.assert_frame_equal(expected, build_features(y, origins, cfg).loc[t])
    pd.testing.assert_frame_equal(expected, build_features(y[: t + 1], [t], cfg).loc[t])


def test_feature_values_and_clock():
    cfg = load_forecast()
    t = 2879
    y = np.arange(t + 1)
    frame = build_features(y, [t], cfg)
    assert frame.shape == (15, 24)
    row = frame.loc[(t, 1)]
    assert row.h == 1
    for lag in cfg.features.lags:
        assert row[f"lag_{lag}"] == t - lag
    for w in cfg.features.windows:
        assert row[f"roll_mean_{w}"] == y[-w:].mean()
        assert row[f"roll_std_{w}"] == pytest.approx(y[-w:].std())
    assert row.diff_5 == 5 and row.diff_15 == 15
    assert row.mod_sin == 0 and row.mod_cos == 1
    assert row.seasonal_same_time == row.seasonal_nb_mean == 1440
    assert row.level_ratio_1d == pytest.approx(y[-60:].mean() / y[-1500:-1440].mean())
    recent = build_features(y[-1500:], [1499], cfg, first_minute_of_day=(t - 1499) % DAY)
    pd.testing.assert_frame_equal(frame.loc[t], recent.loc[1499])
    y[-1500:-1440] = 0
    assert (build_features(y, [t], cfg).level_ratio_1d == 1).all()


def test_start_has_no_wraparound():
    y = np.arange(2000)
    frame = build_features(y, [1440, 1498, 1499], load_forecast())
    assert frame.loc[(1440, 1)].seasonal_same_time == 1
    assert np.isnan(frame.loc[(1440, 4)].seasonal_nb_mean)
    assert frame.loc[(1440, 5)].seasonal_nb_mean == 5
    assert np.isnan(frame.loc[(1498, 1)].level_ratio_1d)
    assert np.isfinite(frame.loc[(1499, 1)].level_ratio_1d)


@pytest.mark.parametrize("days", [8, 10, 12])
def test_training_boundary(days):
    stop = days * DAY
    y = np.arange(stop + 2 * DAY)
    cfg = load_forecast()
    frame, target = training_data(y, stop, cfg)
    origins = frame.index.get_level_values("t")
    assert origins.min() == 1440
    assert origins.max() == stop - 2
    assert frame.loc[stop - 2].h.tolist() == [1]
    np.testing.assert_array_equal(target, origins + frame.h.to_numpy())
    assert target.max() == stop - 1
    assert len(frame) == sum(stop - 1440 - h for h in range(1, 16))


def test_baselines():
    history = np.arange(1500)
    np.testing.assert_array_equal(persistence(history, 59, 3), [1499] * 3)
    np.testing.assert_array_equal(moving_avg_15(history, 59, 3), [1492] * 3)
    np.testing.assert_array_equal(seasonal_naive(history, 59, 3), [60, 61, 62])
    np.testing.assert_array_equal(seasonal_naive(history[-DAY:], 59), np.arange(60, 75))
    for fn, size in [(persistence, 1), (moving_avg_15, 15), (seasonal_naive, 1440)]:
        with pytest.raises(ValueError):
            fn(np.zeros(size - 1), 0)
        with pytest.raises(ValueError):
            fn(np.full(size, np.nan), 0)


def test_metrics():
    result = evaluate_metrics([[20, 4, 2], [10, 1, 6]], [[21, 3, 5], [8, 4, 2]], 2)
    scores = result["overall"]
    # Ошибки 1, -1, 3, -2, 3, -4. Ошибки максимумов 1 и -2.
    assert scores["mae"] == pytest.approx(14 / 6)
    assert scores["rmse"] == pytest.approx(np.sqrt(40 / 6))
    assert scores["bias"] == 0
    assert scores["underestimation_share"] == 0.5
    assert scores["wape"] == pytest.approx(14 / 43)
    assert scores["mape"] == pytest.approx((1 / 20 + 1 / 4 + 3 / 2 + 2 / 10 + 3 + 4 / 6) / 6)
    assert scores["mae_max"] == 1.5
    assert scores["bias_max"] == -0.5
    assert scores["underestimation_share_max"] == 0.5
    assert [r["mae"] for r in result["by_horizon"]] == [1.5, 2, 3.5]
    assert [r["h"] for r in result["by_horizon"]] == [1, 2, 3]


def test_zero_threshold():
    true = np.ones((4, 5))
    true[0, 0] = 0
    result = evaluate_metrics(true, np.full_like(true, 2))
    assert result["overall"]["mape"] == 1
    assert result["overall"]["mape_excluded"] == 1
    assert result["by_horizon"][0]["mape"] is None
    true[1, 1] = 0
    scores = evaluate_metrics(true, true)["overall"]
    assert scores["mape"] is None and scores["mape_note"]
    assert scores["mape_excluded"] == 2
    assert evaluate_metrics(true * 0, true)["overall"]["wape"] is None


@pytest.mark.parametrize(
    "key,value", [("horizon", 1436), ("first_origin", 1439), ("max_window_start", 16)]
)
def test_bad_config(key, value):
    raw = load_forecast().model_dump()
    raw[key] = value
    with pytest.raises(ValidationError):
        ForecastConfig.model_validate(raw)
