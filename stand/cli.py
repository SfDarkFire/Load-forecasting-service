import argparse
import logging
import os
import subprocess

from docker.errors import DockerException

from .calibrate import calibrate
from .config import load_config

logger = logging.getLogger(__name__)


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m stand")
    parser.add_argument("command", choices=["calibrate"])
    parser.parse_args()
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper(), format="%(message)s")
    try:
        calibrate(load_config())
    except KeyboardInterrupt:
        logger.warning("Калибровка прервана. Собранные CSV сохранены.")
        return 130
    except (
        DockerException,
        OSError,
        subprocess.CalledProcessError,
        ValueError,
        RuntimeError,
    ) as exc:
        logger.error("Калибровка не завершена: %s", exc)
        return 1
    return 0
