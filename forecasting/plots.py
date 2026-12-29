"""Графики ошибок, прогнозов и вклада признаков."""

from pathlib import Path

import numpy as np
import pandas as pd
from lightgbm import LGBMRegressor
from matplotlib.figure import Figure

COLORS = {
    "persistence": "#2267a3",
    "seasonal_naive": "#a64321",
    "moving_avg_15": "#08775d",
    "lgbm": "#8551ac",
}


def plot_results(
    directory: Path, predictions: pd.DataFrame, scores: pd.DataFrame, model: LGBMRegressor
) -> None:
    for h in (5, 15):
        part = predictions[predictions.h == h]
        if part.empty:
            continue
        fig = Figure(figsize=(13, 9), layout="constrained")
        axes = fig.subplots(4, 1, sharex=True, sharey=True)
        fig.suptitle(f"{directory.name} · Окно 3 · Прогноз на {h} мин вперёд", fontweight="bold")
        hours = (part.t + h - part.t.min()) / 60
        for axis, (name, color) in zip(axes, COLORS.items(), strict=True):
            axis.plot(hours, part.y_true, color="#525962", lw=1, label="Факт")
            axis.plot(hours, part[name], color=color, lw=0.8, alpha=0.85, label=name)
            axis.legend(loc="upper left", ncols=2, fontsize=9)
            axis.set(xticks=np.arange(0, 49, 4), xlim=(0, 48), ylabel="Вызовы/мин")
            axis.grid(alpha=0.2)
        axes[-1].set_xlabel("Часы с начала тестового отрезка · целевое время")
        fig.savefig(directory / f"forecast_h{h}.png", dpi=130)

    fig = Figure(figsize=(9, 5), layout="constrained")
    axis = fig.subplots()
    for name, color in COLORS.items():
        means = scores[scores.model == name].groupby("h").mae.mean()
        axis.plot(means.index, means, color=color, marker="o", ms=4, label=name)
    axis.set(
        title=f"{directory.name} · Средняя MAE по трём окнам",
        xlabel="Горизонт, мин",
        ylabel="MAE, вызовы/мин",
        xticks=sorted(scores.h.unique()),
    )
    axis.grid(alpha=0.2)
    axis.legend()
    fig.savefig(directory / "mae_by_horizon.png", dpi=130)

    fig = Figure(figsize=(11, 6), layout="constrained")
    fig.suptitle(f"{directory.name} · Распределение ошибок в окне 3 · все горизонты")
    errors = predictions[list(COLORS)].sub(predictions.y_true, axis=0)
    bins = np.histogram_bin_edges(errors.to_numpy(), bins=120)
    for axis, (name, color) in zip(
        fig.subplots(2, 2, sharex=True, sharey=True).flat, COLORS.items(), strict=True
    ):
        axis.hist(errors[name], bins=bins, color=color, log=True)
        axis.axvline(0, color="#303840", lw=1, ls="--")
        axis.set_title(name)
    fig.supxlabel("Прогноз минус факт, вызовы/мин")
    fig.supylabel("Число пар, логарифмическая шкала")
    fig.savefig(directory / "errors.png", dpi=130)

    fig = Figure(figsize=(9, 7), layout="constrained")
    axis = fig.subplots()
    gain = pd.Series(
        model.booster_.feature_importance(importance_type="gain"), index=model.feature_name_
    ).sort_values()
    axis.barh(gain.index, gain, color="#326585")
    axis.set(
        title=f"{directory.name} · Важность признаков LightGBM в окне 3",
        xlabel="Суммарное уменьшение функции потерь (gain)",
    )
    fig.savefig(directory / "importance_gain.png", dpi=130)
