import argparse
import json
import logging
import os
import subprocess
from contextlib import closing

import docker
from docker.errors import DockerException

from .calibrate import calibrate
from .config import load_config
from .instances import InstanceManager

logger = logging.getLogger(__name__)


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m stand")
    commands = parser.add_subparsers(dest="command", required=True)
    for action in ("up", "down", "status", "reset", "calibrate"):
        commands.add_parser(action)
    commands.add_parser("scale").add_argument("--n", type=int, required=True)
    args = parser.parse_args()
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper(), format="%(message)s")
    try:
        config = load_config()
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
