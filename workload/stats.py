"""Статистики и отбор HTTP-приложений Azure Functions."""

import csv
import logging
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile
from typing import BinaryIO

import numpy as np
import pandas as pd
import yaml
from matplotlib.figure import Figure
from pydantic import Field, NonNegativeFloat, PositiveInt

from stand.config import Settings

from .download import PREFIX
from .load import CONFIG, Dataset, read_day

logger = logging.getLogger(__name__)
COLUMNS = [
    "HashApp",
    "days_present",
    "mean_per_min",
    "median_per_min",
    "max_per_min",
    "p99_per_min",
    "zero_share",
    "cv",
    "peak_to_mean",
    "daily_corr",
]
Index = dict[str, dict[int, int]]


class Selection(Settings):
    require_all_days: bool
    min_mean_per_min: NonNegativeFloat
    max_zero_share: float = Field(ge=0, le=1)
    min_daily_corr: float | None = Field(ge=-1, le=1)
    max_candidates: PositiveInt


def collect(dataset: Dataset, store: BinaryIO) -> Index:
    """Записать суммы на диск. В памяти между сутками остаются смещения строк."""
    index: Index = {}
    for day in range(dataset.days):
        path = dataset.raw_dir / f"{PREFIX}{day + 1:02d}.csv"
        frame = read_day(path, dataset=dataset)
        sums = frame.groupby("HashApp", sort=False)[frame.columns[4:]].sum()
        del frame
        for app, row in zip(sums.index, sums.to_numpy(dtype=np.int64), strict=True):
            index.setdefault(app, {})[day] = store.tell()
            store.write(row.tobytes())
        logger.info("Сутки %d: %d HTTP-приложений", day + 1, len(sums))
        del sums
    return index


def read_app(dataset: Dataset, store: BinaryIO, offsets: dict[int, int]) -> np.ndarray:
    values = np.full((dataset.days, dataset.minutes_per_day), np.nan)
    for day, offset in offsets.items():
        store.seek(offset)
        values[day] = np.frombuffer(store.read(dataset.minutes_per_day * 8), dtype=np.int64)
    return values


def ten_minutes(values: np.ndarray) -> np.ndarray:
    return values.reshape(len(values), -1, 10).sum(axis=2)


def daily_corr(values: np.ndarray) -> float:
    if np.isnan(values).any():
        return np.nan
    profiles = ten_minutes(values)
    varying = profiles[np.ptp(profiles, axis=1) > 0]
    if len(varying) < 2:
        return np.nan
    pairs = np.triu_indices(len(varying), k=1)
    return float(np.corrcoef(varying)[pairs].mean())


def summarize(app: str, values: np.ndarray) -> dict:
    present = values[~np.isnan(values[:, 0])]
    mean = present.mean()
    peak = present.max()
    median, p99 = np.percentile(present, [50, 99])
    return {
        "HashApp": app,
        "days_present": len(present),
        "mean_per_min": mean,
        "median_per_min": median,
        "max_per_min": int(peak),
        "p99_per_min": p99,
        "zero_share": np.mean(present == 0),
        "cv": present.std() / mean if mean else np.nan,
        "peak_to_mean": peak / mean if mean else np.nan,
        "daily_corr": daily_corr(values),
    }


def select(stats: pd.DataFrame, rules: Selection, days: int) -> pd.DataFrame:
    checks = []
    if rules.require_all_days:
        checks.append((f"days_present = {days}", stats.days_present == days))
    checks.extend(
        [
            (
                f"mean_per_min >= {rules.min_mean_per_min:g}",
                stats.mean_per_min >= rules.min_mean_per_min,
            ),
            (f"zero_share <= {rules.max_zero_share:g}", stats.zero_share <= rules.max_zero_share),
        ]
    )
    if rules.min_daily_corr is not None:
        checks.append(
            (f"daily_corr >= {rules.min_daily_corr:g}", stats.daily_corr >= rules.min_daily_corr)
        )
    mask = pd.Series(True, index=stats.index)
    print(f"{'Критерий':<32} {'Отдельно':>10} {'Осталось':>10}")
    print(f"{'Все HTTP-приложения':<32} {len(stats):10} {len(stats):10}")
    for label, check in checks:
        mask &= check
        print(f"{label:<32} {check.sum():10} {mask.sum():10}")
    result = (
        stats.loc[mask]
        .sort_values(["mean_per_min", "HashApp"], ascending=[False, True])
        .head(rules.max_candidates)
    )
    print(f"Кандидатов: {len(result)}")
    if result.empty:
        hints = ["уменьшить min_mean_per_min", "увеличить max_zero_share"]
        if rules.min_daily_corr is not None:
            hints.append("уменьшить или отключить min_daily_corr")
        if rules.require_all_days:
            hints.append(
                "отключить require_all_days только для обзора (экспорт требует полных суток)"
            )
        print("Кандидатов нет. Можно " + ", ".join(hints) + ".")
    return result


def plot(path: Path, app: str, values: np.ndarray) -> None:
    profiles = ten_minutes(values)
    fig = Figure(figsize=(12, 6), layout="constrained")
    series, average = fig.subplots(2, 1)
    fig.suptitle(f"HTTP-вызовы приложения {app[:8]}", fontweight="bold")
    steps = profiles.shape[1]
    series.plot(np.arange(profiles.size) / steps, profiles.ravel(), color="#20548a", lw=1)
    series.set(
        xticks=range(len(values) + 1), xlim=(0, len(values)), xlabel="Сутки от начала трассы"
    )
    average.plot(np.arange(steps) / 6, np.nanmean(profiles, axis=0), color="#00786c")
    average.set(
        xticks=range(0, 25, 2),
        xlim=(0, 24),
        xlabel="Час внутри суток трассы",
        title="Средний суточный профиль",
    )
    for axis in (series, average):
        axis.set_ylabel("Вызовы за 10 минут")
        axis.grid(alpha=0.2)
        axis.set_ylim(bottom=0)
    fig.savefig(path, dpi=130)


def build(dataset: Dataset, rules: Selection, folder: Path, store: BinaryIO) -> None:
    index = collect(dataset, store)
    records = []
    with (folder / "http_app_minutes.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["HashApp", "days_present", *range(dataset.days * dataset.minutes_per_day)])
        for app in sorted(index):
            offsets = index[app]
            values = read_app(dataset, store, offsets)
            records.append(summarize(app, values))
            row = [app, len(offsets)]
            for day, counts in enumerate(values):
                row.extend(
                    counts.astype(np.int64).tolist() if day in offsets else [""] * len(counts)
                )
            writer.writerow(row)
    stats = pd.DataFrame(records, columns=COLUMNS)
    stats.to_csv(folder / "http_app_stats.csv", index=False)
    candidates = select(stats, rules, dataset.days)
    candidates.to_csv(folder / "candidates.csv", index=False)
    plots = folder / "candidates"
    plots.mkdir()
    for app in candidates.HashApp:
        name = app[:8]
        if not name.isalnum() or (plots / f"{name}.png").exists():
            raise ValueError(f"Недопустимый или повторяющийся префикс HashApp: {name}")
        plot(plots / f"{name}.png", app, read_app(dataset, store, index[app]))


def run(dataset: Dataset, config: Path = CONFIG) -> None:
    rules = Selection.model_validate(
        yaml.safe_load(config.read_text(encoding="utf-8")).get("selection")
    )
    out = dataset.interim_dir
    out.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out) as tmp:
        folder = Path(tmp)
        with TemporaryFile(dir=folder) as store:
            build(dataset, rules, folder, store)
        plots = out / "candidates"
        plots.mkdir(exist_ok=True)
        previous = out / "candidates.csv"
        if previous.exists():
            with previous.open(encoding="utf-8", newline="") as stream:
                for record in csv.DictReader(stream):
                    name = record["HashApp"][:8]
                    if name.isalnum() and not (folder / "candidates" / f"{name}.png").exists():
                        (plots / f"{name}.png").unlink(missing_ok=True)
        for path in (folder / "candidates").iterdir():
            path.replace(plots / path.name)
        for path in folder.glob("*.csv"):
            path.replace(out / path.name)
