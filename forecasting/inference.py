"""Прогноз по истории завершённых минут без обращения к тестовым данным."""

from dataclasses import dataclass
from pathlib import Path

import joblib
import numpy as np
from lightgbm import LGBMRegressor

from stand.report import read_json

from .config import DAY, ForecastConfig
from .features import build_features
from .model import predict as predict_frame


@dataclass
class ForecastModel:
    model: LGBMRegressor
    config: ForecastConfig

    @classmethod
    def load(cls, model_dir: str) -> "ForecastModel":
        """Загружать только доверенные локальные файлы joblib."""
        directory = Path(model_dir)
        meta = read_json(directory / "model_meta.json")
        config = ForecastConfig.model_validate(meta.get("config"))
        name = f"{config.deploy_model}_h{config.horizon}.joblib"
        if meta.get("model_file") != name:
            raise ValueError("Имя модели не соответствует сохранённым параметрам")
        model = joblib.load(directory / name)
        if not isinstance(model, LGBMRegressor) or model.feature_name_ != meta.get("features"):
            raise ValueError("Модель и порядок признаков не соответствуют метаданным")
        return cls(model, config)

    @property
    def min_history(self) -> int:
        features = self.config.features
        return max(DAY + 60, max(features.lags) + 1, max(features.windows))

    def predict(self, history: np.ndarray, now_minute_of_day: int, horizon: int = 15) -> np.ndarray:
        values = np.asarray(history, dtype=float)
        if values.ndim != 1 or len(values) < self.min_history:
            raise ValueError(
                f"Требуется одномерная история длиной не менее {self.min_history} минут"
            )
        if not np.isfinite(values).all() or (values < 0).any():
            raise ValueError("В истории есть NaN, бесконечность или отрицательная нагрузка")
        if (
            isinstance(now_minute_of_day, bool)
            or not isinstance(now_minute_of_day, (int, np.integer))
            or not 0 <= now_minute_of_day < DAY
        ):
            raise ValueError("Минута суток должна быть целым числом от 0 до 1439")
        if (
            isinstance(horizon, bool)
            or not isinstance(horizon, (int, np.integer))
            or not 1 <= horizon <= self.config.horizon
        ):
            raise ValueError(f"Горизонт должен быть целым числом от 1 до {self.config.horizon}")
        t = len(values) - 1
        frame = build_features(
            values,
            np.array([t]),
            self.config,
            first_minute_of_day=(int(now_minute_of_day) - t) % DAY,
        )
        return predict_frame(self.model, frame.iloc[:horizon], self.config.clip_min)
