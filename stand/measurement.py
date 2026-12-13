"""Запуск одного экземпляра и сбор исходных измерений калибровки."""

import json
import logging
import os
import subprocess
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from urllib.request import urlopen

import docker
from docker.models.containers import Container

from .config import ROOT, Config

logger = logging.getLogger(__name__)

UPSTREAM = ROOT / "nginx/upstream.d/targets.conf"
EMPTY = "server 127.0.0.1:8000 down;\n"
NAME = "vkr-target-1"


def reload_nginx(nginx: Container, contents: str) -> None:
    temporary = UPSTREAM.with_suffix(".tmp")
    temporary.write_text(contents, encoding="ascii")
    temporary.replace(UPSTREAM)
    for option in (["-t"], ["-s", "reload"]):
        result = nginx.exec_run(["nginx", *option])
        if result.exit_code:
            raise RuntimeError(result.output.decode(errors="replace"))


def wait_ready(port: int) -> None:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            with urlopen(f"http://127.0.0.1:{port}/health", timeout=1) as response:
                if response.status == 200 and json.load(response) == {"status": "ok"}:
                    return
        except (OSError, ValueError):
            pass
        time.sleep(0.25)
    raise RuntimeError("За 30 с не получен ответ /health от экземпляра")


@contextmanager
def single_target(client: docker.DockerClient, config: Config) -> Iterator[str]:
    if any(
        c.name.startswith("vkr-target-") or c.labels.get("vkr.role") == "target"
        for c in client.containers.list()
    ):
        raise RuntimeError("Перед калибровкой остановите запущенные экземпляры vkr-target")
    UPSTREAM.parent.mkdir(parents=True, exist_ok=True)
    UPSTREAM.write_text(EMPTY, encoding="ascii")
    subprocess.run(["docker", "compose", "up", "-d", "nginx"], cwd=ROOT, check=True)
    nginx = client.containers.get(config.nginx.container)
    target = config.target
    container = client.containers.create(
        target.image,
        network="vkr_net",
        name=NAME,
        hostname=NAME,
        nano_cpus=round(target.cpu_limit * 1e9),
        mem_limit=target.mem_limit,
        cpuset_cpus=target.cpuset,
        labels={"vkr.role": "target"},
        environment={"WORK_ITERATIONS": str(target.work_iterations)},
    )
    try:
        container.start()
        reload_nginx(nginx, f"server {NAME}:8000;\n")
        wait_ready(config.nginx.public_port)
        yield container.attrs["Image"]
    finally:
        try:
            reload_nginx(nginx, EMPTY)
        finally:
            container.remove(force=True)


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
