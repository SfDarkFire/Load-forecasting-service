"""Временные границы без перемешивания наблюдений."""

import numpy as np

from .config import DAY, Window


def evaluation_origins(window: Window, horizon: int) -> np.ndarray:
    """И момент прогноза, и все его цели должны принадлежать тесту."""
    start = (window.test[0] - 1) * DAY
    stop = window.test[1] * DAY
    if start != window.train[1] * DAY or not 1 <= horizon < stop - start:
        raise ValueError("Проверьте границы обучения, теста и горизонт")
    return np.arange(start, stop - horizon)
