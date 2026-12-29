"""Чтение суточных таблиц вызовов Azure Functions."""

import csv
from collections import Counter
from pathlib import Path
from typing import Literal

import pandas as pd
import yaml
from pydantic import PositiveInt

from stand.config import ROOT, Settings

FIELDS = ["HashOwner", "HashApp", "HashFunction", "Trigger"]


class Dataset(Settings):
    raw_dir: Path
    interim_dir: Path = ROOT / "data/interim"
    series_dir: Path = ROOT / "data/series"
    profiles_dir: Path = ROOT / "data/profiles"
    days: PositiveInt
    minutes_per_day: PositiveInt
    trigger: Literal["http"]


CONFIG = ROOT / "config/data.yaml"


def load_dataset(path: Path = CONFIG) -> Dataset:
    config = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(config, dict) or not isinstance(config.get("dataset"), dict):
        raise TypeError("Ожидается раздел dataset в конфигурации")
    data = config["dataset"]
    if not isinstance(data.get("raw_dir"), str) or not data["raw_dir"].strip():
        raise ValueError("Укажите dataset.raw_dir")
    for key in ("raw_dir", "interim_dir", "series_dir", "profiles_dir"):
        if key in data:
            data[key] = ROOT / data[key]
    return Dataset.model_validate(data)


def check_schema(path: Path, dataset: Dataset) -> list[str]:
    expected = FIELDS + [str(i) for i in range(1, dataset.minutes_per_day + 1)]
    with path.open(encoding="utf-8-sig", newline="") as stream:
        counts = Counter(next(csv.reader(stream), []))
    differences = {
        "отсутствуют": sorted(set(expected) - counts.keys()),
        "лишние": sorted(counts.keys() - set(expected)),
        "повторяются": [key for key, n in counts.items() if n > 1],
    }
    details = [f"{label}: {', '.join(names)}" for label, names in differences.items() if names]
    if details:
        raise ValueError(f"{path.name} — ошибка схемы: " + "; ".join(details))
    return expected


def read_day(path: Path, *, chunksize: int = 1024, dataset: Dataset | None = None) -> pd.DataFrame:
    """Сохранить строки HTTP-функций без агрегации по приложениям."""
    dataset = dataset or load_dataset()
    columns = check_schema(path, dataset)
    types = {name: "string" if name in FIELDS else "int64" for name in columns}
    parts = []
    with pd.read_csv(path, chunksize=chunksize, dtype=types, keep_default_na=False) as reader:
        for chunk in reader:
            selected = chunk.loc[chunk["Trigger"] == dataset.trigger, columns]
            if not selected.empty:
                parts.append(selected.copy())
    if not parts:
        return pd.DataFrame({name: pd.Series(dtype=t) for name, t in types.items()})
    return pd.concat(parts, ignore_index=True)
