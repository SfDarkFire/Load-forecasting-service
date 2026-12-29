import json

import joblib
import numpy as np
import pandas as pd
import pytest
from pydantic import ValidationError

from forecasting.config import DAY, ForecastConfig, load_forecast
from forecasting.evaluate import read_series, summary
from forecasting.features import build_features
from forecasting.metrics import evaluate_metrics
from forecasting.model import fit, predict, save_model
from forecasting.split import evaluation_origins


def test_all_windows():
    config = load_forecast()
    for window, days in zip(config.rolling_windows, [8, 10, 12], strict=True):
        origins = evaluation_origins(window, config.horizon)
        assert origins[0] == days * DAY
        assert origins[-1] + config.horizon == (days + 2) * DAY - 1
        assert np.all(np.diff(origins) == 1)
        assert len(origins) == 2 * DAY - config.horizon
    raw = config.model_dump()
    raw["rolling_windows"][1]["test"] = [10, 11]
    with pytest.raises(ValidationError):
        ForecastConfig.model_validate(raw)


def test_repeat_and_reload(tmp_path):
    config = load_forecast()
    config.model.n_estimators = 5
    config.model.n_jobs = 1
    rng = np.random.default_rng(42)
    y = rng.integers(0, 200, size=DAY + 300)
    stop = DAY + 200
    origins = np.arange(stop, stop + 60)
    inputs = build_features(y, origins, config)
    actual = y[origins[:, None] + np.arange(1, config.horizon + 1)]
    model = fit(y, stop, config)
    first = predict(model, inputs, 0).reshape(actual.shape)
    metrics = evaluate_metrics(actual, first)
    second = fit(y, stop, config)
    assert metrics == evaluate_metrics(actual, predict(second, inputs, 0).reshape(actual.shape))
    save_model(tmp_path, model, config, "test", metrics)
    saved = joblib.load(tmp_path / "lgbm_h15.joblib")
    np.testing.assert_array_equal(first, predict(saved, inputs, 0).reshape(actual.shape))
    meta = json.loads((tmp_path / "model_meta.json").read_text(encoding="utf-8"))
    assert meta["features"] == inputs.columns.tolist()
    assert meta["metrics_window3"] == metrics
    assert meta["parameters"]["deterministic"] and meta["parameters"]["force_row_wise"]


def test_clip_and_summary():
    class Negative:
        def predict(self, frame, validate_features):
            return np.array([-3.0, 2.0])

    np.testing.assert_array_equal(predict(Negative(), pd.DataFrame(), 0), [0, 2])
    table = pd.DataFrame(
        {"window": [1, 2, 3], "model": ["a"] * 3, "mae": [1, 2, 3], "mape": [None, 1.0, 2.0]}
    )
    row = summary(table).iloc[0]
    assert row.mae_mean == 2
    assert row.mae_std == pytest.approx(np.sqrt(2 / 3))
    assert row.mape_windows == 2


def test_series_integrity(tmp_path):
    path = tmp_path / "series.csv"
    index = np.arange(DAY)
    frame = pd.DataFrame({"minute_index": index, "day": 1, "minute_of_day": index, "count": index})
    frame.to_csv(path, index=False)
    np.testing.assert_array_equal(read_series(path, 1), index)
    frame.loc[1, "minute_index"] = 0
    frame.to_csv(path, index=False)
    with pytest.raises(ValueError, match="непрерывный"):
        read_series(path, 1)
