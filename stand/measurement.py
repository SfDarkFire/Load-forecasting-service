"""Запуск одного экземпляра и сбор исходных измерений калибровки."""

import logging
import os
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path

import docker

from .config import ROOT, Config
from .instances import InstanceManager

logger = logging.getLogger(__name__)


@contextmanager
def single_target(client: docker.DockerClient, config: Config) -> Iterator[str]:
    manager = InstanceManager(client, config)
    if any(
        c.name.startswith("vkr-target-") or c.labels.get("vkr.role") == "target"
        for c in client.containers.list()
    ):
        raise RuntimeError("Перед калибровкой остановите запущенные экземпляры vkr-target")
    manager.ensure_nginx()
    name = manager.start_instance()
    try:
        manager.wait_ready(name)
        manager.register(name)
        yield client.containers.get(name).attrs["Image"]
    finally:
        manager.stop_instance(name)


def run_load(client: docker.DockerClient, config: Config, output: Path, *, low: bool) -> None:
    cal = config.calibration
    start, end, seconds = (
        (cal.low_rps, cal.low_rps, cal.low_seconds)
        if low
        else (cal.start_rps, cal.end_rps, cal.step_seconds)
    )
    logger.info("Нагрузка %s–%s RPS, по %s с на ступень", start, end, seconds)
    load = config.k6
    env = {
        **os.environ,
        "BASE_URL": "http://nginx:80",
        "LOADGEN_IMAGE": load.image,
        "LOADGEN_CPUSET": load.cpuset or "",
        "START_RPS": str(start),
        "END_RPS": str(end),
        "STEP_RPS": str(cal.step_rps),
        "STEP_SECONDS": str(seconds),
        "PRE_ALLOCATED_VUS": str(load.pre_allocated_vus),
        "MAX_VUS": str(load.max_vus),
    }
    name = f"vkr-k6-{output.parent.name}-{output.stem}"
    command = [
        "docker",
        "compose",
        "run",
        "--rm",
        "--name",
        name,
        "-e",
        f"REQUEST_TIMEOUT_S={load.request_timeout_s}",
        "k6",
        "run",
        "-q",
        "--out",
        f"csv=/{output.relative_to(ROOT).as_posix()}",
        "/scripts/step.js",
    ]
    try:
        subprocess.run(command, cwd=ROOT, env=env, check=True)
    except (KeyboardInterrupt, subprocess.CalledProcessError):
        with suppress(docker.errors.NotFound):
            client.containers.get(name).stop(timeout=10)
        raise
