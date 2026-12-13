import argparse
import json
import logging
import os
import subprocess
from contextlib import closing
from pathlib import Path

import docker
from docker.errors import DockerException

from .analyze import analyze
from .calibrate import calibrate
from .config import load_config
from .instances import InstanceManager
from .report import compare, report
from .run import run

logger = logging.getLogger(__name__)


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m stand")
    commands = parser.add_subparsers(dest="command", required=True)
    for action in ("up", "down", "status", "reset", "calibrate"):
        commands.add_parser(action)
    commands.add_parser("scale").add_argument("--n", type=int, required=True)
    playback = commands.add_parser("run")
    playback.add_argument("--profile", type=Path, required=True)
    playback.add_argument("--n", type=int, required=True)
    playback.add_argument("--k", type=float)
    playback.add_argument("--label", default="")
    playback.add_argument("--policy", choices=["fixed"], default="fixed")
    commands.add_parser("analyze").add_argument("directory", type=Path)
    reports = commands.add_parser("report")
    reports.add_argument("directory", type=Path, nargs="?")
    reports.add_argument("--compare", type=Path, nargs="+")
    reports.add_argument("--out", type=Path)
    args = parser.parse_args()
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper(), format="%(message)s")
    try:
        if args.command == "report":
            if args.compare and not args.directory:
                print(compare(args.compare, args.out))
            elif args.directory and not args.compare and not args.out:
                print(report(args.directory))
            else:
                parser.error("Укажите каталог прогона или --compare с каталогами")
            return 0
        if args.command == "analyze":
            analyze(args.directory)
            print(args.directory / "report.html")
            return 0
        config = load_config()
        if args.command == "run":
            k = config.time_compression if args.k is None else args.k
            print(run(config, args.profile, args.n, k, args.label) / "report.html")
            return 0
        if args.command == "calibrate":
            calibrate(config)
            return 0
        with closing(docker.from_env()) as client:
            manager = InstanceManager(client, config)
            match args.command:
                case "up":
                    running = sum(item["status"] == "running" for item in manager.list())
                    manager.set_count(max(config.instances.min, running))
                case "scale":
                    manager.set_count(args.n)
                case "down":
                    manager.down()
                case "reset":
                    manager.reset()
            print(
                json.dumps({"nginx": manager.nginx_status(), "instances": manager.list()}, indent=2)
            )
    except KeyboardInterrupt:
        logger.warning("Команда %s прервана.", args.command)
        return 130
    except (
        DockerException,
        OSError,
        subprocess.CalledProcessError,
        ValueError,
        RuntimeError,
    ) as exc:
        logger.error("Ошибка команды %s: %s", args.command, exc)
        return 1
    return 0
