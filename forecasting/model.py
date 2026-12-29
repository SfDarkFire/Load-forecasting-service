"""Обучение одного регрессора для всех горизонтов."""

import json
import platform
from datetime import datetime
from importlib.metadata import version
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from lightgbm import LGBMRegressor

from stand.version import git_revision

from .config import ForecastConfig
from .features import training_data


def fit(y: np.ndarray, stop: int, config: ForecastConfig) -> LGBMRegressor:
    frame, target = training_data(y, stop, config)
    model = LGBMRegressor(
        **config.model.model_dump(), deterministic=True, force_row_wise=True, verbosity=-1
    )
    return model.fit(frame, target)


def predict(model: LGBMRegressor, frame: pd.DataFrame, clip_min: float) -> np.ndarray:
    return np.maximum(model.predict(frame, validate_features=True), clip_min)


def save_model(
    directory: Path, model: LGBMRegressor, config: ForecastConfig, series_hash: str, metrics: dict
) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    name = f"{config.deploy_model}_h{config.horizon}.joblib"
    metadata = {
        "series": directory.name,
        "series_sha256": series_hash,
        "model_file": name,
        "git_commit": git_revision(),
        "trained_at": datetime.now().astimezone().isoformat(),
        "versions": {
            "python": platform.python_version(),
            **{
                key: version(key)
                for key in (
                    "numpy",
                    "pandas",
                    "scipy",
                    "lightgbm",
                    "scikit-learn",
                    "joblib",
                    "matplotlib",
                    "pydantic",
                    "pyyaml",
                )
            },
        },
        "features": model.feature_name_,
        "parameters": model.get_params(),
        "config": config.model_dump(),
        "train_days": config.rolling_windows[-1].train,
        "test_days": config.rolling_windows[-1].test,
        "metrics_window3": metrics,
    }
    joblib.dump(model, directory / name, compress=3)
    (directory / "model_meta.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
