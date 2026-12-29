"""Ошибки прогнозов. Строки матрицы соответствуют t, столбцы — h от 1 до H."""

import numpy as np


def _scores(actual: np.ndarray, predicted: np.ndarray) -> dict:
    error = predicted - actual
    absolute = np.abs(error)
    positive = actual > 0
    excluded = int(actual.size - np.count_nonzero(positive))
    skip = excluded * 20 > actual.size
    total = actual.sum()
    return {
        "mae": float(absolute.mean()),
        "rmse": float(np.sqrt(np.mean(error**2))),
        "wape": float(absolute.sum() / total) if total else None,
        "mape": None if skip else float(np.mean(absolute[positive] / actual[positive])),
        "mape_excluded": excluded,
        "mape_note": "Более 5 % фактических значений равны нулю" if skip else None,
        "bias": float(error.mean()),
        "underestimation_share": float(np.mean(error < 0)),
    }


def evaluate_metrics(y_true: np.ndarray, y_pred: np.ndarray, max_window_start: int = 5) -> dict:
    """Сводка по всем парам, ошибки максимумов и отдельные оценки по горизонтам."""
    actual = np.asarray(y_true, dtype=float)
    predicted = np.asarray(y_pred, dtype=float)
    if actual.ndim != 2 or not actual.size or actual.shape != predicted.shape:
        raise ValueError("Нужны непустые матрицы одинаковой формы (точки отсчёта, горизонты)")
    if not np.isfinite(actual).all() or not np.isfinite(predicted).all() or (actual < 0).any():
        raise ValueError("Проверьте пропуски и отрицательные фактические значения")
    if (
        not isinstance(max_window_start, (int, np.integer))
        or not 1 <= max_window_start <= actual.shape[1]
    ):
        raise ValueError("max_window_start должен лежать в пределах горизонта")
    start = max_window_start - 1
    errors = predicted[:, start:].max(axis=1) - actual[:, start:].max(axis=1)
    overall = _scores(actual, predicted)
    overall.update(
        mae_max=float(np.abs(errors).mean()),
        bias_max=float(errors.mean()),
        underestimation_share_max=float(np.mean(errors < 0)),
    )
    return {
        "overall": overall,
        "by_horizon": [
            {"h": i + 1, **_scores(actual[:, i], predicted[:, i])} for i in range(actual.shape[1])
        ],
    }
