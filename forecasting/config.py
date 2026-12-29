"""Параметры горизонта и признаков."""

from pathlib import Path
from typing import Literal

import yaml
from pydantic import (
    Field,
    NonNegativeInt,
    PositiveFloat,
    PositiveInt,
    field_validator,
    model_validator,
)

from stand.config import Settings
from workload.series import FORECAST, Days, Split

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


class Window(Settings):
    train: Days
    test: Days


class Parameters(Settings):
    n_estimators: PositiveInt
    learning_rate: PositiveFloat
    num_leaves: int = Field(ge=2)
    min_child_samples: PositiveInt
    subsample: float = Field(gt=0, le=1)
    subsample_freq: NonNegativeInt
    colsample_bytree: float = Field(gt=0, le=1)
    random_state: NonNegativeInt
    n_jobs: PositiveInt


class ForecastConfig(Settings):
    deploy_model: Literal["lgbm"] = "lgbm"
    horizon: PositiveInt = Field(le=DAY - 5)
    max_window_start: PositiveInt
    first_origin: int = Field(ge=DAY)
    features: Features
    split: Split
    rolling_windows: list[Window] = Field(min_length=3, max_length=3)
    model: Parameters
    clip_min: float = Field(ge=0, le=0)
    models_dir: str = Field(min_length=1)
    results_dir: str = Field(min_length=1)

    @model_validator(mode="after")
    def check_ranges(self) -> "ForecastConfig":
        self.split.validate_days(self.split.test_days[-1])
        previous = None
        for window in self.rolling_windows:
            end = window.train[1]
            if (
                window.train[0] != 1
                or end * DAY <= self.first_origin + 1
                or window.test != [end + 1, end + 2]
                or (previous is not None and end != previous)
            ):
                raise ValueError("Ожидается расширяющееся обучение и следующие двое суток теста")
            previous = window.test[1]
        if self.rolling_windows[-1].test != self.split.test_days:
            raise ValueError("Последнее окно должно совпадать с тестовыми сутками")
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
