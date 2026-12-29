"""Поиск окон нагрузки по минутным рядам."""

import hashlib
import json
import logging
from pathlib import Path
from typing import Literal

import numpy as np
import pandas as pd
import yaml
from matplotlib.figure import Figure
from pydantic import Field, NonNegativeInt, PositiveFloat, PositiveInt, TypeAdapter

from scripts.make_profile import default_peak
from stand.config import Settings
from stand.profiles import Profile, scale_counts

from .load import CONFIG, Dataset
from .series import FORECAST, App, Apps, Split

logger = logging.getLogger(__name__)
HISTORY = 1440
COLUMNS = [
    "app",
    "type",
    "rank",
    "start_minute",
    "end_minute",
    "growth_ratio",
    "trend_r2",
    "slope",
    "spike_ratio",
    "spike_minutes",
]


class Growth(Settings):
    min_trend_r2: float = Field(ge=0, le=1)


class Spike(Settings):
    spike_level: PositiveFloat
    max_spike_minutes: NonNegativeInt


class Windows(Settings):
    window_minutes: int = Field(ge=30)
    window_step: PositiveInt
    growth: Growth
    spike: Spike


def load_series(dataset: Dataset, app: str) -> np.ndarray:
    path = dataset.series_dir / f"{app[:8]}.csv"
    meta = json.loads(path.with_suffix(".meta.json").read_text(encoding="utf-8"))
    if (
        meta.get("HashApp") != app
        or meta.get("sha256") != hashlib.sha256(path.read_bytes()).hexdigest()
    ):
        raise ValueError(f"{path}: не совпадает приложение или контрольная сумма")
    frame = pd.read_csv(path)
    minutes = np.arange(dataset.days * dataset.minutes_per_day)
    if list(frame.columns) != [
        "minute_index",
        "day",
        "minute_of_day",
        "count",
    ] or not np.array_equal(frame.minute_index, minutes):
        raise ValueError(f"{path}: нарушена схема или индексы минут")
    values = frame["count"].to_numpy()
    if not np.issubdtype(values.dtype, np.integer) or (values < 0).any():
        raise ValueError(f"{path}: нужны целые неотрицательные значения без пропусков")
    return values


def rolling_mean(x: np.ndarray) -> np.ndarray:
    return np.convolve(x, np.ones(5), mode="valid") / 5


def metrics(x: np.ndarray, level: float) -> dict:
    t = np.arange(len(x)) - (len(x) - 1) / 2
    centered = x - x.mean()
    slope = (t @ centered) / (t @ t)
    variance = centered @ centered
    r2 = (slope**2) * (t @ t) / variance if variance else 0.0
    base = x[:30].mean()
    median = np.median(x)
    smooth = rolling_mean(x)
    return {
        "growth_ratio": x[-30:].mean() / base if base else np.nan,
        "trend_r2": float(np.clip(r2, 0, 1)),
        "slope": slope,
        "spike_ratio": smooth.max() / median if median else np.nan,
        "spike_minutes": int(np.count_nonzero(smooth > level * median)),
    }


def candidates(values: np.ndarray, start: int, stop: int, rules: Windows) -> pd.DataFrame:
    """Границы теста заданы полуинтервалом [start, stop)."""
    size = rules.window_minutes
    if not 0 <= start < stop <= len(values):
        raise ValueError("Тестовая часть выходит за пределы ряда")
    rows = []
    for i in range(start, stop - size + 1, rules.window_step):
        if i >= HISTORY:
            rows.append(
                {
                    "start_minute": i,
                    "end_minute": i + size - 1,
                    **metrics(values[i : i + size], rules.spike.spike_level),
                }
            )
    result = []
    for kind in ("growth", "spike"):
        if kind == "growth":
            valid = [
                r for r in rows if r["slope"] > 0 and r["trend_r2"] >= rules.growth.min_trend_r2
            ]
        else:
            valid = [r for r in rows if r["spike_minutes"] <= rules.spike.max_spike_minutes]
        key = f"{kind}_ratio"
        valid = [r for r in valid if np.isfinite(r[key])]
        chosen = []
        for row in sorted(valid, key=lambda r: -r[key]):
            if any(2 * abs(row["start_minute"] - prev) < size for prev in chosen):
                continue
            chosen.append(row["start_minute"])
            result.append({"type": kind, "rank": len(chosen), **row})
            if len(chosen) == 3:
                break
        logger.info(
            "%s: проверено %d, прошли фильтр %d, отобрано %d",
            kind,
            len(rows),
            len(valid),
            len(chosen),
        )
    return pd.DataFrame(result, columns=COLUMNS[1:])


def plot_window(path: Path, values: np.ndarray, row: dict, rules: Windows) -> None:
    start = row["start_minute"]
    x = values[start : row["end_minute"] + 1]
    fig = Figure(figsize=(11, 6), layout="constrained")
    past, detail = fig.subplots(2, 1)
    growth = row["type"] == "growth"
    title = "Рост" if growth else "Всплеск"
    fig.suptitle(
        f"{row['app'][:8]} · {title} №{row['rank']} · минуты {start}–{row['end_minute']}",
        fontweight="bold",
    )
    past.plot(np.arange(-HISTORY, 0), values[start - HISTORY : start], color="#546c84", lw=0.8)
    past.plot(np.arange(len(x)), x, color="#00786c", lw=1)
    past.axvspan(0, len(x), color="#a4ebdc", alpha=0.4)
    past.set(
        xlim=(-HISTORY, len(x)),
        xlabel="Минуты относительно начала окна",
        title="Предыдущие 24 часа и окно нагрузки",
    )
    detail.plot(x, color="#20548a", label="Исходный ряд", lw=1)
    if growth:
        trend = x.mean() + row["slope"] * (np.arange(len(x)) - (len(x) - 1) / 2)
        detail.plot(trend, color="#b54618", label="Линейный тренд")
        subtitle = f"Отношение средних {row['growth_ratio']:.3f} · R² = {row['trend_r2']:.3f}"
    else:
        detail.plot(
            np.arange(4, len(x)), rolling_mean(x), color="#00786c", label="Среднее за 5 минут"
        )
        detail.axhline(
            rules.spike.spike_level * np.median(x), color="#b54618", ls="--", label="Порог"
        )
        subtitle = f"Отношение пика к медиане {row['spike_ratio']:.3f} · минут выше порога: {row['spike_minutes']}"
    detail.set(xlim=(0, len(x) - 1), xlabel="Минута внутри окна", title=subtitle)
    detail.legend(loc="upper center", bbox_to_anchor=(0.5, -0.23), ncols=3, frameon=False)
    for axis in (past, detail):
        axis.set_ylabel("Вызовы за минуту")
        axis.grid(alpha=0.2)
    fig.savefig(path, dpi=130)


class SelectedWindow(Settings):
    app: App
    type: Literal["growth", "spike"]
    start_minute: NonNegativeInt


def load_windows(
    dataset: Dataset, config: Path, forecast: Path
) -> tuple[dict, list[str], Windows, int, int]:
    data = yaml.safe_load(config.read_text(encoding="utf-8"))
    settings = yaml.safe_load(forecast.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(settings, dict):
        raise TypeError("Ожидаются словари параметров данных и прогноза")
    apps = Apps.validate_python(data.get("selected_apps"))
    rules = Windows.model_validate(data.get("windows"))
    split = Split.model_validate(settings.get("split"))
    split.validate_days(dataset.days)
    first, last = split.test_days
    return data, apps, rules, (first - 1) * dataset.minutes_per_day, last * dataset.minutes_per_day


def run_windows(dataset: Dataset, config: Path = CONFIG, forecast: Path = FORECAST) -> None:
    _, apps, rules, start, stop = load_windows(dataset, config, forecast)
    plots = dataset.interim_dir / "windows"
    plots.mkdir(parents=True, exist_ok=True)
    for app in apps:
        name = app[:8]
        values = load_series(dataset, app)
        logger.info("Приложение %s", name)
        frame = candidates(values, start, stop, rules)
        frame.insert(0, "app", app)
        for row in frame.to_dict("records"):
            path = plots / f"{name}_{row['type']}_{row['rank']}.png"
            plot_window(path, values, row, rules)
            if row["type"] == "spike" and not row["spike_minutes"]:
                logger.warning("%s: нет превышений порога всплеска", path.name)
        frame.to_csv(dataset.interim_dir / f"windows_{name}.csv", index=False)


def make_profiles(
    dataset: Dataset, peak: float | None = None, config: Path = CONFIG, forecast: Path = FORECAST
) -> None:
    data, apps, rules, first, stop = load_windows(dataset, config, forecast)
    selected = TypeAdapter(list[SelectedWindow]).validate_python(data.get("selected_windows"))
    if not selected:
        raise ValueError("Укажите выбранные окна в selected_windows")
    if peak is None:
        peak = default_peak()
    profiles = {}
    for window in selected:
        if window.app not in apps:
            raise ValueError("Приложение окна отсутствует в selected_apps")
        app = window.app[:8]
        name = f"azure_{app}_{window.type}"
        if name in profiles:
            raise ValueError(f"Два окна имеют одно имя профиля: {name}")
        values = load_series(dataset, window.app)
        start = window.start_minute
        end = start + rules.window_minutes
        if start < max(first, HISTORY) or end > stop:
            raise ValueError(f"{name}: окно вне тестовой части или недостаточно истории")
        counts = values[start:end].tolist()
        rates, factor = scale_counts(counts, peak)
        profiles[name] = Profile(
            name=name,
            source=f"azure:{app}",
            params={"peak_rps": peak},
            rate_rps=rates,
            counts_per_min=counts,
            history_counts_per_min=values[start - HISTORY : start].tolist(),
            scale_factor=factor,
            window={
                "app": app,
                "type": window.type,
                "start_minute": start,
                "days": list(
                    range(
                        start // dataset.minutes_per_day + 1,
                        (end - 1) // dataset.minutes_per_day + 2,
                    )
                ),
            },
        )
    for name, profile in profiles.items():
        path = dataset.profiles_dir / f"{name}.json"
        profile.save(path)
        logger.info(
            "%s: %d минут, пик %.3f RPS", path, len(profile.rate_rps), max(profile.rate_rps)
        )
