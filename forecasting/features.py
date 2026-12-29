"""Поминутные признаки для пар (момент прогноза, горизонт)."""

import numpy as np
import pandas as pd

from .config import DAY, ForecastConfig


def build_features(
    y: np.ndarray, origins: np.ndarray, config: ForecastConfig, *, first_minute_of_day: int = 0
) -> pd.DataFrame:
    """Индексы t отсчитываются от начала переданного массива, включая неполные сутки."""
    origins = np.asarray(origins)
    values = np.asarray(y, dtype=float)
    if (
        values.ndim != 1
        or origins.ndim != 1
        or not origins.size
        or not np.issubdtype(origins.dtype, np.integer)
    ):
        raise ValueError("Нужны одномерный ряд и непустой массив целых индексов")
    if origins.min() < max(
        15, max(config.features.lags), max(config.features.windows) - 1
    ) or origins.max() >= len(values):
        raise ValueError("Точки отсчёта выходят за границы доступной истории")
    if not 0 <= first_minute_of_day < DAY:
        raise ValueError("Минута суток должна быть в диапазоне 0…1439")
    values = values[: int(origins.max()) + 1]
    if not np.isfinite(values).all() or (values < 0).any():
        raise ValueError("Ожидается история без пропусков и отрицательных значений")
    series = pd.Series(values)
    t = np.repeat(origins.astype(np.int64), config.horizon)
    h = np.tile(np.arange(1, config.horizon + 1), len(origins))
    columns = {"h": h}
    for lag in config.features.lags:
        columns[f"lag_{lag}"] = values[t - lag]
    for w in config.features.windows:
        rolling = series.rolling(w)
        columns[f"roll_mean_{w}"] = rolling.mean().to_numpy()[t]
        columns[f"roll_std_{w}"] = rolling.std(ddof=0).to_numpy()[t]
    for k in (5, 15):
        columns[f"diff_{k}"] = values[t] - values[t - k]
    angle = 2 * np.pi * ((first_minute_of_day + t + h) % DAY) / DAY
    columns["mod_sin"] = np.sin(angle)
    columns["mod_cos"] = np.cos(angle)
    # reindex оставляет NaN для отсутствующих минут до начала истории.
    yesterday = t + h - DAY
    columns["seasonal_same_time"] = series.reindex(yesterday).to_numpy()
    columns["seasonal_nb_mean"] = series.rolling(11).mean().reindex(yesterday + 5).to_numpy()
    hour = series.rolling(60).mean()
    prior = hour.shift(DAY)
    columns["level_ratio_1d"] = hour.div(prior).mask(prior == 0, 1.0).to_numpy()[t]
    return pd.DataFrame(columns, index=pd.MultiIndex.from_arrays([t, h], names=["t", "horizon"]))


def training_data(
    y: np.ndarray, stop: int, config: ForecastConfig
) -> tuple[pd.DataFrame, np.ndarray]:
    """Обучающий префикс заканчивается перед индексом stop."""
    if not config.first_origin + 1 < stop <= len(y):
        raise ValueError("Граница обучения не оставляет ни одной пары или выходит за ряд")
    history = np.asarray(y[:stop])
    frame = build_features(history, np.arange(config.first_origin, stop - 1), config)
    targets = frame.index.get_level_values("t").to_numpy() + frame["h"].to_numpy()
    keep = targets < stop
    return frame.loc[keep], history[targets[keep]]
