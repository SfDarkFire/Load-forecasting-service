from contextlib import closing
from pathlib import Path

import docker
import pytest

from stand.config import load_config
from stand.instances import LABEL
from stand.profiles import Profile
from stand.run import run


@pytest.mark.docker
def test_short_run(tmp_path: Path) -> None:
    config = load_config()
    path = tmp_path / "smoke.json"
    Profile(name="smoke", source="demo", rate_rps=[6, 10]).save(path)
    with closing(docker.from_env()) as client:
        for image in (config.target.image, config.k6.image, "nginx:1.28.3-alpine"):
            client.images.get(image)
        assert not client.containers.list(all=True, filters={"label": LABEL}), (
            "Выполните make reset"
        )
        directory = run(config, path, 2, 10)
        assert not client.containers.list(all=True, filters={"label": LABEL})
    for name in (
        "run_meta.json",
        "events.jsonl",
        "k6_raw.csv",
        "nginx_access.log",
        "cpu_samples.csv",
        "host_samples.csv",
        "metrics.json",
        "plots/load_vs_time.png",
        "plots/latency_vs_time.png",
        "plots/latency_hist.png",
        "report.html",
        "profile.json",
        "series.json",
    ):
        assert (directory / name).stat().st_size > 0
    for name in ("cpu_samples.csv", "host_samples.csv", "k6_raw.csv"):
        assert len((directory / name).read_text().splitlines()) > 1
