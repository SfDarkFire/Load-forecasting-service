"""Воспроизведение профиля с фиксированным числом экземпляров."""

import csv
import hashlib
import json
import logging
import math
import os
import platform
import re
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, suppress
from datetime import datetime
from pathlib import Path

import docker
import psutil
from docker.models.containers import Container

from .analyze import analyze, append_summary
from .calibrate import git_revision
from .config import ROOT, Config
from .events import write_event
from .instances import InstanceManager
from .profiles import Profile

logger = logging.getLogger(__name__)
ACCESS = ROOT / "runtime/nginx_logs/access.log"


def cpu_percent(container: Container, limit: float) -> float | None:
    stats = container.stats(stream=False)
    current, previous = stats["cpu_stats"], stats["precpu_stats"]
    if not previous.get("system_cpu_usage"):
        return None
    system = current["system_cpu_usage"] - previous["system_cpu_usage"]
    used = current["cpu_usage"]["total_usage"] - previous["cpu_usage"]["total_usage"]
    cpus = current.get("online_cpus") or len(current["cpu_usage"]["percpu_usage"])
    return 100 * used * cpus / system / limit if system > 0 else None


def sample(
    process: subprocess.Popen, directory: Path, targets: list[Container], config: Config
) -> None:
    with (
        (directory / "host_samples.csv").open("w", newline="") as host,
        (directory / "cpu_samples.csv").open("w", newline="") as cpu,
        ThreadPoolExecutor(len(targets)) as pool,
    ):
        host_writer, cpu_writer = csv.writer(host), csv.writer(cpu)
        host_writer.writerow(["t_epoch", "cpu_percent"])
        cpu_writer.writerow(["t_epoch", "instance", "cpu_percent"])
        host.flush()
        cpu.flush()
        psutil.cpu_percent()
        while process.poll() is None:
            deadline = time.monotonic() + config.sampling.cpu_interval_s
            futures = [pool.submit(cpu_percent, c, config.target.cpu_limit) for c in targets]
            for c, future in zip(targets, futures):
                value = future.result()
                if value is not None:
                    cpu_writer.writerow([time.time(), c.name, value])
                    cpu.flush()
            host_writer.writerow([time.time(), psutil.cpu_percent()])
            host.flush()
            with suppress(subprocess.TimeoutExpired):
                process.wait(timeout=max(0, deadline - time.monotonic()))
    if process.returncode:
        raise RuntimeError(f"k6 завершился с кодом {process.returncode}")


def replay(
    client: docker.DockerClient, directory: Path, config: Config, targets: list[Container], k: float
) -> None:
    load = config.k6
    name = "vkr-k6-" + directory.name.split("_")[0]
    env = {
        **os.environ,
        "LOADGEN_IMAGE": load.image,
        "LOADGEN_CPUSET": load.cpuset or "",
        "BASE_URL": "http://nginx:80",
        "TIME_COMPRESSION": str(k),
        "PRE_ALLOCATED_VUS": str(load.pre_allocated_vus),
        "MAX_VUS": str(load.max_vus),
        "PROFILE": f"/results/{directory.name}/profile.json",
    }
    cmd = [
        "docker",
        "compose",
        "run",
        "--rm",
        "--pull",
        "never",
        "--name",
        name,
        "-e",
        f"REQUEST_TIMEOUT_S={load.request_timeout_s}",
        "k6",
        "run",
        "-q",
        "--log-output=none",
        "--out",
        f"csv=/results/{directory.name}/k6_raw.csv",
        "/scripts/replay.js",
    ]
    with subprocess.Popen(cmd, cwd=ROOT, env=env) as process:
        try:
            sample(process, directory, targets, config)
        except (Exception, KeyboardInterrupt):
            with suppress(docker.errors.NotFound):
                client.containers.get(name).stop(timeout=10)
            if process.poll() is None:
                process.terminate()
            raise


def rotate(nginx: Container, run_id: str) -> None:
    if ACCESS.exists():
        ACCESS.replace(ACCESS.with_name(f"access-{run_id}.log"))
    result = nginx.exec_run(["nginx", "-s", "reopen"])
    if result.exit_code:
        raise RuntimeError(result.output.decode(errors="replace"))
    for _ in range(50):
        if ACCESS.exists():
            return
        time.sleep(0.1)
    raise RuntimeError("Nginx не открыл новый журнал")


def run(config: Config, path: Path, n: int, k: float, label: str = "") -> Path:
    raw = path.read_bytes()
    profile = Profile.model_validate_json(raw)
    if not math.isfinite(k) or k <= 0 or not config.instances.min <= n <= config.instances.max:
        raise ValueError("Проверьте k и допустимый диапазон N")
    if label and not re.fullmatch(r"[\w.-]+", label):
        raise ValueError("В метке разрешены буквы, цифры, точка, дефис и подчёркивание")
    calibration = json.loads((ROOT / "config/calibration.json").read_text(encoding="utf-8"))
    now = datetime.now().astimezone()
    run_id = f"{now:%Y%m%d-%H%M%S}_{profile.name}_N{n}" + ("_" + label if label else "")
    directory = ROOT / "results" / run_id
    revision = git_revision()
    dirty = bool(revision and subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT))
    with closing(docker.from_env()) as client:
        images = {
            key: client.images.get(tag).id
            for key, tag in [("target", config.target.image), ("k6", config.k6.image)]
        }
        manager = InstanceManager(client, config)
        directory.mkdir(parents=True)
        logger.info("Каталог прогона: %s", directory)
        (directory / "profile.json").write_bytes(raw)
        manager.reset()
        manager.events = directory / "events.jsonl"
        rotated = False
        try:
            manager.set_count(n)
            targets = [client.containers.get(row["instance"]) for row in manager.list()]
            nginx = client.containers.get(config.nginx.container)
            images["nginx"] = nginx.attrs["Image"]
            rotate(nginx, run_id)
            rotated = True
            meta = {
                "run_id": run_id,
                "date": now.isoformat(),
                "profile": profile.name,
                "profile_sha256": hashlib.sha256(raw).hexdigest(),
                "k": k,
                "n": n,
                "policy": "fixed",
                "config": config.model_dump(),
                "calibration": calibration,
                "images": images,
                "cpu_count": os.cpu_count(),
                "os": platform.platform(),
                "git_commit": revision,
                "dirty": dirty,
                "k6_started_at": time.time(),
            }
            (directory / "run_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
            write_event(manager.events, "run_started", "", n, n)
            replay(client, directory, config, targets, k)
            write_event(manager.events, "run_finished", "", n, n)
        except (KeyboardInterrupt, Exception):
            state = manager.list()
            write_event(
                manager.events,
                "error",
                "",
                sum(s["status"] == "running" for s in state),
                sum(bool(s["registered"]) for s in state),
            )
            raise
        finally:
            try:
                if rotated:
                    shutil.copyfile(ACCESS, directory / "nginx_access.log")
            finally:
                manager.reset()
    metrics = analyze(directory)
    append_summary(directory.parent, metrics)
    return directory
