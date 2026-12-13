"""Профили открытой нагрузки."""

import csv
import math
import random
from datetime import datetime
from pathlib import Path
from typing import Annotated

from pydantic import Field, PositiveInt, field_validator

from .config import Settings


class Profile(Settings):
    name: str = Field(pattern=r"^[\w.-]+$")
    source: str
    step_model_seconds: PositiveInt = 60
    created_at: str = Field(default_factory=lambda: datetime.now().astimezone().isoformat())
    params: dict = Field(default_factory=dict)
    rate_rps: list[Annotated[float, Field(ge=0)]] = Field(min_length=1)

    @field_validator("rate_rps")
    @classmethod
    def check_rates(cls, rates: list[float]) -> list[float]:
        if not any(rates):
            raise ValueError("Профиль не содержит запросов")
        return rates

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.model_dump_json(indent=2) + "\n", encoding="utf-8")


def demos(minutes: int, base: float, peak: float, noise: float, seed: int) -> list[Profile]:
    if minutes < 1 or not 0 <= base <= peak or noise < 0:
        raise ValueError("Проверьте длительность, базовый уровень, пик и шум")
    rng = random.Random(seed)
    params = {"minutes": minutes, "base_rps": base, "peak_rps": peak, "noise": noise, "seed": seed}
    result = []
    for name in ("ramp", "spike", "steady"):
        rates = []
        for i in range(minutes):
            if name == "ramp":
                value = base + (peak - base) * i / max(1, minutes - 1)
            elif name == "spike" and i == minutes // 2:
                value = peak
            else:
                value = base
            value += rng.uniform(-noise, noise)
            rates.append(round(max(0, min(peak, value)), 4))
        if name != "steady":
            rates[-1 if name == "ramp" else minutes // 2] = peak
        result.append(Profile(name=name, source="demo", params=params, rate_rps=rates))
    return result


def from_csv(path: Path, name: str, start: str | None, length: int | None, peak: float) -> Profile:
    if not math.isfinite(peak) or peak <= 0 or (length is not None and length <= 0):
        raise ValueError("Пик и длина окна должны быть положительными")
    rates = []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream)
        keys = rows.fieldnames or []
        key = "timestamp" if "timestamp" in keys else "minute"
        if key not in keys or "count" not in keys:
            raise ValueError("Ожидается timestamp,count или minute,count")
        for row in rows:
            if not rates and start is not None and row[key] != start:
                continue
            count = float(row["count"])
            if not math.isfinite(count) or count < 0:
                raise ValueError(f"Недопустимый count в строке {rows.line_num}")
            rates.append(count / 60)
            if len(rates) == length:
                break
    if not rates or (length and len(rates) != length) or max(rates) == 0:
        raise ValueError("Нет полного окна с ненулевой нагрузкой")
    maximum = max(rates)
    return Profile(
        name=name,
        source="other",
        params={"start": start, "length": len(rates), "peak_rps": peak},
        rate_rps=[v / maximum * peak for v in rates],
    )
