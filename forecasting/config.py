"""Параметры горизонта и признаков."""

from pathlib import Path

import yaml
from pydantic import Field, NonNegativeInt, PositiveInt, field_validator, model_validator

from stand.config import Settings
from workload.series import FORECAST, Split

DAY = 1440


class Features(Settings):
    lags: list[NonNegativeInt] = Field(min_length=1)
    windows: list[PositiveInt] = Field(min_length=1)

    @field_validator("lags", "windows")
    @classmethod
    def unique(cls, values: list[int]) -> list[int]:
        if len(set(values)) != len(values):
            raise ValueError("Повторяющиеся параметры признаков")
        return values


class ForecastConfig(Settings):
    horizon: PositiveInt = Field(le=DAY - 5)
    max_window_start: PositiveInt
    first_origin: int = Field(ge=DAY)
    features: Features
    split: Split

    @model_validator(mode="after")
    def check_ranges(self) -> "ForecastConfig":
        self.split.validate_days(self.split.test_days[-1])
        if self.max_window_start > self.horizon:
            raise ValueError("max_window_start превышает горизонт")
        if (
            max(self.features.lags) > self.first_origin
            or max(self.features.windows) > self.first_origin + 1
        ):
            raise ValueError("Для лагов и окон недостаточно истории на first_origin")
        return self


def load_forecast(path: Path = FORECAST) -> ForecastConfig:
    return ForecastConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
