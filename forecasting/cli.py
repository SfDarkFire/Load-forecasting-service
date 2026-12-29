"""Оценка прогноза нагрузки."""

import argparse
import logging
from pathlib import Path

import yaml
from lightgbm.basic import LightGBMError

from .config import load_forecast
from .evaluate import evaluate


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("evaluate", help="Оценить прогнозы на трёх временных окнах")
    command.add_argument("--series", type=Path, required=True)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        evaluate(args.series, load_forecast())
    except (OSError, ValueError, yaml.YAMLError, LightGBMError) as exc:
        parser.error(str(exc))
