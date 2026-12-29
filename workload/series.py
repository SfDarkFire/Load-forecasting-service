"""Экспорт непрерывных поминутных рядов Azure Functions."""

import csv
import hashlib
import json
import logging
import platform
from datetime import datetime
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated

import numpy as np
import pandas as pd
import yaml
from matplotlib.figure import Figure
from pydantic import Field, PositiveInt, TypeAdapter

from stand.config import ROOT, Settings
from stand.version import git_revision

from .load import CONFIG, Dataset
from .stats import Selection, summarize

logger = logging.getLogger(__name__)
FORECAST = ROOT / "config/forecast.yaml"
App = Annotated[str, Field(pattern=r"^[a-fA-F0-9]{64}$")]
Apps = TypeAdapter(Annotated[list[App], Field(min_length=1, max_length=2)])
Days = Annotated[list[PositiveInt], Field(min_length=2, max_length=2)]


class Split(Settings):
    train_days: Days
    val_days: Days
    test_days: Days

    def validate_days(self, days: int) -> None:
        first = 1
        for key, (start, end) in self.model_dump().items():
            if start != first or end < start or end > days:
                raise ValueError(
                    f"{key}: ожидается непрерывный интервал с суток {first} до {days} включительно или раньше"
                )
            first = end + 1
        if first != days + 1:
            raise ValueError(f"Разбиение должно покрывать все {days} суток")


def read_selected(dataset: Dataset, apps: list[str]) -> dict[str, np.ndarray]:
    path = dataset.interim_dir / "http_app_minutes.csv"
    size = dataset.days * dataset.minutes_per_day
    result = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        if next(csv.reader(stream), []) != ["HashApp", "days_present", *map(str, range(size))]:
            raise ValueError(f"Неверные столбцы или порядок минут в {path}")
        for line in stream:
            # В этой таблице только хеши, числа и пустые поля.
            app, _, rest = line.partition(",")
            if app not in apps:
                continue
            if app in result:
                raise ValueError(f"Повтор приложения {app} в {path}")
            days, *counts = rest.rstrip("\r\n").split(",")
            if len(counts) != size:
                raise ValueError(f"{app}: ожидается {size} минут")
            if int(days) != dataset.days or "" in counts:
                raise ValueError(
                    f"{app}: есть пропуски, нужны все {dataset.days} суток без пропусков"
                )
            values = np.array(counts, dtype=np.int64)
            if np.any(values < 0):
                raise ValueError(f"{app}: отрицательное число вызовов")
            result[app] = values
    missing = set(apps) - result.keys()
    if missing:
        raise ValueError("Нет данных для приложений: " + ", ".join(sorted(missing)))
    return result


def plot_series(path: Path, values: np.ndarray, split: Split) -> None:
    days, minutes = values.shape
    fig = Figure(figsize=(13, 7), layout="constrained")
    series, profile = fig.subplots(2, 1)
    fig.suptitle(f"HTTP-вызовы приложения {path.stem}", fontweight="bold")
    series.plot(1 + np.arange(values.size) / minutes, values.ravel(), lw=0.55, color="#164671")
    for (start, end), label, color in zip(
        split.model_dump().values(),
        ("Обучение", "Проверка", "Тест"),
        ("#c0e8de", "#ffe4a3", "#d6d4fb"),
        strict=True,
    ):
        series.axvspan(start, end + 1, color=color, alpha=0.5, label=f"{label} · {start}–{end}")
        if start > 1:
            series.axvline(start, ls="--", color="#354450", lw=1)
    series.set(
        xlim=(1, days + 1),
        xticks=np.arange(1, days + 1),
        xlabel="Номер суток (метка означает начало суток)",
    )
    series.legend(ncols=3, loc="lower center", bbox_to_anchor=(0.5, 1.0), frameon=False)
    profile.plot(np.arange(minutes) / 60, values.mean(axis=0), color="#00786c", lw=1)
    profile.set(
        xlim=(0, 24),
        xticks=range(0, 25, 2),
        xlabel="Час внутри суток трассы",
        title=f"Средний суточный профиль за {days} суток",
    )
    for axis in (series, profile):
        axis.set_ylim(bottom=0)
        axis.set_ylabel("Вызовы за минуту")
        axis.grid(alpha=0.2)
    fig.savefig(path, dpi=130)


def export_series(dataset: Dataset, config: Path = CONFIG, forecast: Path = FORECAST) -> None:
    data = yaml.safe_load(config.read_text(encoding="utf-8"))
    settings = yaml.safe_load(forecast.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(settings, dict):
        raise TypeError("Ожидаются словари параметров данных и прогноза")
    apps = Apps.validate_python(data.get("selected_apps"))
    if len({app[:8].lower() for app in apps}) != len(apps):
        raise ValueError("Первые восемь символов выбранных HashApp должны различаться")
    selection = Selection.model_validate(data.get("selection"))
    split = Split.model_validate(settings.get("split"))
    split.validate_days(dataset.days)
    rows = read_selected(dataset, apps)
    logger.info(
        "Обучение: %s, проверка: %s, тест: %s (сутки включительно)",
        split.train_days,
        split.val_days,
        split.test_days,
    )
    common = {
        "trace": {
            "name": "Azure Functions Trace 2019",
            "release": "dataset-functions-2019",
            "trigger": dataset.trigger,
        },
        "created_at": datetime.now().astimezone().isoformat(),
        "git_commit": git_revision(),
        "versions": {
            "python": platform.python_version(),
            **{
                key: version(key) for key in ("numpy", "pandas", "matplotlib", "pyyaml", "pydantic")
            },
        },
        "selection": selection.model_dump(),
        "split": split.model_dump(),
    }
    out = dataset.series_dir
    out.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out) as tmp:
        for app in apps:
            path = Path(tmp) / f"{app[:8]}.csv"
            counts = rows[app]
            minutes = np.arange(counts.size)
            day, minute = np.divmod(minutes, dataset.minutes_per_day)
            pd.DataFrame(
                {"minute_index": minutes, "day": day + 1, "minute_of_day": minute, "count": counts}
            ).to_csv(path, index=False, lineterminator="\n")
            values = counts.reshape(dataset.days, dataset.minutes_per_day)
            stats = summarize(app, values)
            stats.pop("HashApp")
            meta = {
                **common,
                "HashApp": app,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "statistics": {k: None if pd.isna(v) else v for k, v in stats.items()},
            }
            path.with_suffix(".meta.json").write_text(
                json.dumps(meta, indent=2, allow_nan=False) + "\n", encoding="utf-8"
            )
            plot_series(path.with_suffix(".png"), values, split)
        for file in Path(tmp).iterdir():
            file.replace(out / file.name)
    for app in apps:
        logger.info("%s: %d минут", out / f"{app[:8]}.csv", rows[app].size)
