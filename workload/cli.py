"""Подготовка данных нагрузки."""

import argparse
import csv
import logging
import lzma
import tarfile
from pathlib import Path

import yaml

from .download import fetch, unpack
from .load import load_dataset

logger = logging.getLogger(__name__)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True, dest="command")
    commands.add_parser("stats", help="Рассчитать статистику и построить графики кандидатов")
    commands.add_parser("export-series", help="Экспортировать ряды выбранных приложений")
    commands.add_parser("windows", help="Найти окна роста и всплеска в тестовой части")
    profiles = commands.add_parser("make-profiles", help="Создать профили выбранных окон")
    profiles.add_argument("--peak-rps", type=float, help="Целевой пик в запросах за секунду")
    download = commands.add_parser("download", help="Получить файлы Azure Functions 2019")
    download.add_argument("--archive", type=Path, help="Путь к локальному архиву tar.xz")
    download.add_argument("--yes", action="store_true", help="Скачать без вопроса")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        dataset = load_dataset()
        if args.command == "make-profiles":
            from .windows import make_profiles

            make_profiles(dataset, args.peak_rps)
            return
        if args.command == "windows":
            from .windows import run_windows

            run_windows(dataset)
            return
        if args.command == "export-series":
            from .series import export_series

            export_series(dataset)
            return
        if args.command == "stats":
            from .stats import run

            run(dataset)
            return
        archive = args.archive or fetch(dataset.raw_dir, args.yes)
        if archive is None:
            return
        files = unpack(archive, dataset)
        logger.info("Проверено файлов: %d. Каталог: %s", len(files), dataset.raw_dir)
    except (
        ValueError,
        TypeError,
        OSError,
        tarfile.TarError,
        EOFError,
        lzma.LZMAError,
        csv.Error,
        yaml.YAMLError,
    ) as exc:
        parser.error(str(exc) or "Ввод или архив неожиданно закончился")
