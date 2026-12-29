"""Оценка прогноза нагрузки."""

import argparse
import logging
from pathlib import Path

import yaml
from lightgbm.basic import LightGBMError

from stand.config import ROOT

from .config import DAY, load_forecast
from .evaluate import evaluate, read_series
from .inference import ForecastModel
from .report import report


def show_prediction(path: Path, t: int, directory: Path) -> None:
    y = read_series(path)
    if not 0 <= t < len(y):
        raise ValueError(f"Значение t должно быть от 0 до {len(y) - 1}")
    model = ForecastModel.load(str(directory))
    values = model.predict(y[: t + 1], t % DAY)
    print("t,h,forecast,y_true")
    for h, value in enumerate(values, 1):
        actual = int(y[t + h]) if t + h < len(y) else ""
        print(f"{t},{h},{value},{actual}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("evaluate", help="Оценить прогнозы на трёх временных окнах")
    command.add_argument("--series", type=Path, required=True)
    summary = commands.add_parser("report", help="Собрать автономный HTML-отчёт")
    summary.add_argument("--series", type=Path, required=True)
    prediction = commands.add_parser("predict", help="Показать прогноз и доступные факты")
    prediction.add_argument("--series", type=Path, required=True)
    prediction.add_argument(
        "--t", type=int, required=True, help="Индекс последней известной минуты"
    )
    prediction.add_argument("--model", type=Path, help="Каталог доверенной модели")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        config = load_forecast()
        if args.command == "predict":
            show_prediction(
                args.series, args.t, args.model or ROOT / config.models_dir / args.series.stem
            )
        elif args.command == "report":
            print(report(args.series, config))
        else:
            evaluate(args.series, config)
    except (OSError, ValueError, yaml.YAMLError, LightGBMError) as exc:
        parser.error(str(exc))
