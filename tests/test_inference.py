import io

import numpy as np
import pandas as pd
import pytest

from forecasting.cli import show_prediction
from forecasting.config import DAY, load_forecast
from forecasting.features import build_features
from forecasting.inference import ForecastModel
from forecasting.metrics import evaluate_metrics
from forecasting.model import fit, predict, save_model
from forecasting.report import report


@pytest.fixture
def trained(tmp_path):
    cfg = load_forecast()
    cfg.model.n_estimators = 5
    cfg.model.n_jobs = 1
    cfg.results_dir = str(tmp_path / "results")
    cfg.models_dir = str(tmp_path / "models")
    y = np.random.default_rng(42).integers(0, 200, size=2 * DAY + 20)
    model = fit(y, 2000, cfg)
    path = tmp_path / "test.csv"
    t = np.arange(len(y))
    pd.DataFrame(
        {"minute_index": t, "day": 1 + t // DAY, "minute_of_day": t % DAY, "count": y}
    ).to_csv(path, index=False)
    directory = tmp_path / "models/test"
    save_model(directory, model, cfg, "test", {})
    return y, path, directory, ForecastModel.load(str(directory))


def test_prediction_matches_batch(trained):
    y, _, _, f = trained
    assert f.min_history == 1500
    origins = np.array([2400, 2879, 2880])
    expected = predict(f.model, build_features(y, origins, f.config), 0).reshape(-1, 15)
    for t, target in zip(origins, expected, strict=True):
        np.testing.assert_array_equal(f.predict(y[: t + 1], t % DAY), target)
        np.testing.assert_array_equal(
            f.predict(y[t + 1 - f.min_history : t + 1], t % DAY, 5), target[:5]
        )


def test_invalid_input(trained):
    y, _, _, f = trained
    for history, minute, h in [
        (y[:1499], 0, 15),
        (y, 1440, 1),
        (y, -1, 1),
        (y, 0, 16),
        (y, 0, 0),
        (y.reshape(-1, 1), 0, 1),
        (np.append(y, np.nan), 0, 1),
    ]:
        with pytest.raises(ValueError):
            f.predict(history, minute, h)


def test_cli_partial_facts(trained, capsys):
    y, path, directory, f = trained
    t = len(y) - 3
    show_prediction(path, t, directory)
    result = pd.read_csv(io.StringIO(capsys.readouterr().out))
    assert result.h.tolist() == list(range(1, 16))
    assert result.y_true.dropna().tolist() == y[-2:].tolist()
    np.testing.assert_allclose(result.forecast, f.predict(y[: t + 1], t % DAY))


def test_offline_report(trained):
    _, path, _, f = trained
    cfg = f.config
    out = path.parent / "results/test"
    out.mkdir(parents=True)
    metrics = evaluate_metrics(np.zeros((1, 15)), np.ones((1, 15)))
    rows = [{"model": "lgbm", "window": 1, **metrics["overall"]}]
    pd.DataFrame(rows).to_csv(out / "metrics_by_window.csv", index=False)
    pd.DataFrame([{"model": "lgbm", "window": 1, **row} for row in metrics["by_horizon"]]).to_csv(
        out / "metrics_by_horizon.csv", index=False
    )
    pd.DataFrame(
        [{"model": "lgbm", **{k + "_mean": v for k, v in metrics["overall"].items()}}]
    ).to_csv(out / "metrics_summary.csv", index=False)
    pd.DataFrame({"t": [18000]}).to_csv(out / "predictions_window3.csv", index=False)
    for stem in ("forecast_h5", "forecast_h15", "mae_by_horizon", "importance_gain", "errors"):
        (out / f"{stem}.png").write_bytes(b"png")
    html = report(path, cfg).read_text(encoding="utf-8")
    assert html.count('src="data:image/png;base64,') == 5
    assert "<script" not in html and "https://" not in html
    assert "короче периода" in html and "MAPE не рассчитана" in html
