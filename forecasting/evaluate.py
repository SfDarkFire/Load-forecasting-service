"""Скользящая оценка на последовательных отрезках одного ряда."""

import hashlib
import logging
from pathlib import Path

import numpy as np
import pandas as pd

from stand.config import ROOT

from .baselines import moving_avg_15, persistence, seasonal_naive
from .config import DAY, ForecastConfig
from .features import build_features
from .metrics import evaluate_metrics
from .model import fit, predict, save_model
from .plots import plot_results
from .split import evaluation_origins

logger = logging.getLogger(__name__)


def read_series(path: Path, days: int | None = None) -> np.ndarray:
    frame = pd.read_csv(path)
    minutes = np.arange(days * DAY if days is not None else len(frame))
    expected = {"minute_index": minutes, "day": minutes // DAY + 1, "minute_of_day": minutes % DAY}
    if "count" not in frame or any(
        k not in frame or not np.array_equal(frame[k], v) for k, v in expected.items()
    ):
        raise ValueError(
            f"{path}: ожидается непрерывный минутный ряд от нулевой минуты, проверьте длину и индексы"
        )
    values = frame["count"].to_numpy(dtype=float)
    if not np.isfinite(values).all() or (values < 0).any() or (values % 1 != 0).any():
        raise ValueError("Нужны целые неотрицательные значения без пропусков")
    return values


def summary(scores: pd.DataFrame) -> pd.DataFrame:
    fields = [key for key in scores if key not in {"window", "model", "mape_note", "mape_excluded"}]
    grouped = scores.groupby("model", sort=False)[fields]
    result = grouped.mean().add_suffix("_mean").join(grouped.std(ddof=0).add_suffix("_std"))
    result["mape_windows"] = grouped.count()["mape"]
    return result.reset_index()


def evaluate(path: Path, config: ForecastConfig) -> Path:
    y = read_series(path, config.split.test_days[-1])
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    directory = ROOT / config.results_dir / path.stem
    directory.mkdir(parents=True, exist_ok=True)
    windows = []
    horizons = []
    for number, window in enumerate(config.rolling_windows, 1):
        logger.info(
            "Ряд %s, окно %d: обучение %s, тест %s", path.stem, number, window.train, window.test
        )
        origins = evaluation_origins(window, config.horizon)
        actual = y[origins[:, None] + np.arange(1, config.horizon + 1)]
        model = fit(y, window.train[1] * DAY, config)
        frame = build_features(y, origins, config)
        forecasts = {}
        for fn in (persistence, seasonal_naive, moving_avg_15):
            forecasts[fn.__name__] = np.stack(
                [fn(y[t - DAY + 1 : t + 1], int(t % DAY), config.horizon) for t in origins]
            )
        forecasts["lgbm"] = predict(model, frame, config.clip_min).reshape(actual.shape)
        for name, values in forecasts.items():
            metrics = evaluate_metrics(actual, values, config.max_window_start)
            key = {"window": number, "model": name}
            windows.append({**key, **metrics["overall"]})
            horizons.extend({**key, **row} for row in metrics["by_horizon"])
            if metrics["overall"]["mape_excluded"]:
                logger.info(
                    "%s: для MAPE исключено %d пар. %s",
                    name,
                    metrics["overall"]["mape_excluded"],
                    metrics["overall"]["mape_note"] or "",
                )
            if number == 3 and name == "lgbm":
                save_model(ROOT / config.models_dir / path.stem, model, config, digest, metrics)

    scores = pd.DataFrame(windows)
    by_h = pd.DataFrame(horizons)
    predictions = pd.DataFrame(
        {
            "t": frame.index.get_level_values("t"),
            "h": frame["h"].to_numpy(),
            "y_true": actual.ravel(),
            **{name: values.ravel() for name, values in forecasts.items()},
        }
    )
    for name, table in (
        ("metrics_by_window", scores),
        ("metrics_by_horizon", by_h),
        ("metrics_summary", summary(scores)),
        ("predictions_window3", predictions),
    ):
        table.to_csv(directory / f"{name}.csv", index=False)
    plot_results(directory, predictions, by_h, model)
    logger.info("Результаты: %s", directory)
    return directory
