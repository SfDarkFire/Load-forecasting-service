"""Базовые прогнозы. Последняя минута истории уже известна."""

import numpy as np

from .config import DAY


def _check(history: np.ndarray, now: int, horizon: int, minimum: int) -> np.ndarray:
    values = np.asarray(history, dtype=float)
    if values.ndim != 1 or len(values) < minimum:
        raise ValueError(f"Нужно не менее {minimum} минут истории")
    if not np.isfinite(values).all() or (values < 0).any():
        raise ValueError("История содержит пропуски или недопустимые значения")
    if not isinstance(now, (int, np.integer)) or not 0 <= now < DAY:
        raise ValueError("Недопустимая минута суток")
    if not isinstance(horizon, (int, np.integer)) or not 1 <= horizon <= DAY:
        raise ValueError("Горизонт должен быть от 1 до 1440 минут")
    return values


def persistence(history: np.ndarray, now_minute_of_day: int, horizon: int = 15) -> np.ndarray:
    values = _check(history, now_minute_of_day, horizon, 1)
    return np.full(horizon, values[-1])


def seasonal_naive(history: np.ndarray, now_minute_of_day: int, horizon: int = 15) -> np.ndarray:
    values = _check(history, now_minute_of_day, horizon, DAY)
    return values[-DAY:][:horizon].copy()


def moving_avg_15(history: np.ndarray, now_minute_of_day: int, horizon: int = 15) -> np.ndarray:
    values = _check(history, now_minute_of_day, horizon, 15)
    return np.full(horizon, values[-15:].mean())
