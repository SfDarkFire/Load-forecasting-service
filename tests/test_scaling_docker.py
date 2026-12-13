"""Проверка распределения и уменьшения числа экземпляров на локальном стенде."""

import json
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection

import docker
import pytest

from stand.config import ROOT, load_config
from stand.instances import EMPTY, LABEL, UPSTREAM


def command(*args: str) -> None:
    subprocess.run([sys.executable, "-m", "stand", *args], cwd=ROOT, check=True)


def request() -> str:
    with closing(HTTPConnection("localhost", 8080, timeout=5)) as connection:
        connection.request("GET", "/work")
        response = connection.getresponse()
        assert response.status == 200
        name = response.getheader("X-Instance-Id")
        assert name and json.loads(response.read())["instance"] == name
        return name


@pytest.mark.docker
def test_scaling() -> None:
    config = load_config()
    assert config.nginx.balancing == "round_robin"
    events = ROOT / "runtime/events.jsonl"
    offset = events.stat().st_size if events.exists() else 0
    with closing(docker.from_env()) as client:
        client.images.get(config.target.image)
        client.images.get("nginx:1.28.3-alpine")
        assert not client.containers.list(all=True, filters={"label": LABEL}), (
            "Выполните make reset"
        )
        try:
            command("scale", "--n", "3")
            counts = Counter(request() for _ in range(300))
            print("Распределение:", dict(counts))
            assert set(counts) == {f"vkr-target-{i}" for i in range(1, 4)}
            assert all(85 <= count <= 115 for count in counts.values())
            samples = []
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(command, "scale", "--n", "1")
                while not future.done():
                    samples.append((time.time(), request()))
                    time.sleep(0.2)
                future.result()
            assert request() == "vkr-target-1"
            print("Успешных запросов во время уменьшения:", len(samples))
        finally:
            command("reset")
        assert not client.containers.list(all=True, filters={"label": LABEL})
        assert UPSTREAM.read_text() == EMPTY
    with events.open("rb") as stream:
        stream.seek(offset)
        records = [json.loads(line) for line in stream]
    stopped = [r["instance"] for r in records if r["event"] == "container_stopped"]
    assert stopped == ["vkr-target-3", "vkr-target-2", "vkr-target-1"]
    for name in stopped:
        history = [r for r in records if r["instance"] == name]
        assert [r["event"] for r in history] == [
            "container_started",
            "ready",
            "registered",
            "deregistered",
            "container_stopped",
        ]
        start, end = (r["t_epoch"] for r in history[-2:])
        assert end - start >= config.instances.drain_seconds
        if name != "vkr-target-1":
            assert any(start <= timestamp <= end for timestamp, _ in samples)
    assert records[-1]["n_running"] == records[-1]["n_registered"] == 0
