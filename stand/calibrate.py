"""Расчёт порога SLO и пропускной способности одного экземпляра."""

import csv
import json
import logging
import math
import subprocess
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs

import docker
import numpy as np

from .config import ROOT, Calibration, Config
from .measurement import run_load, single_target

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Stage:
    stage: int
    rate_rps: int
    requests_total: int
    error_share: float | None
    p50_ms: float | None
    p95_ms: float | None
    p99_ms: float | None


def read_stages(path: Path, rates: range) -> list[Stage]:
    times: list[list[float]] = [[] for _ in rates]
    totals = [0] * len(rates)
    dropped = 0
    with path.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            if row["metric_name"] == "dropped_iterations":
                dropped += int(float(row["metric_value"]))
            if row["metric_name"] != "http_req_duration":
                continue
            index = int(parse_qs(row["extra_tags"]).get("stage", ["0"])[0]) - 1
            if not 0 <= index < len(rates):
                raise ValueError(f"В {path} отсутствует или неверен номер ступени")
            totals[index] += 1
            if row["status"] == "200" and not row["error_code"]:
                times[index].append(float(row["metric_value"]))
    if dropped:
        logger.warning("k6 пропустил %d итераций. Проверьте лимиты VU.", dropped)
    stages = []
    for i, rate in enumerate(rates):
        count = totals[i]
        errors = (count - len(times[i])) / count if count else None
        values = np.percentile(times[i], [50, 95, 99]).tolist() if times[i] else [None] * 3
        stages.append(Stage(i + 1, rate, count, errors, *values))
    return stages


def calculate_slo(p50: float, cal: Calibration) -> int:
    return math.ceil(cal.slo_factor * p50 / cal.slo_round_ms) * cal.slo_round_ms


def capacity(stages: list[Stage], slo_ms: int, max_error_share: float) -> int | None:
    result = None
    for stage in stages:
        if (
            stage.p95_ms is None
            or stage.p95_ms > slo_ms
            or stage.error_share is None
            or stage.error_share > max_error_share
        ):
            break
        result = stage.rate_rps
    if result is None:
        logger.warning("Нет допустимой начальной ступени. Уменьшите start_rps или step_rps.")
    elif result == stages[-1].rate_rps:
        logger.warning("Все ступени прошли. Предел не достигнут, увеличьте end_rps.")
    return result


def save_stages(directory: Path, stages: list[Stage], slo: int) -> None:
    from matplotlib.figure import Figure

    with (directory / "stages.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(asdict(stages[0])))
        writer.writeheader()
        writer.writerows(asdict(stage) for stage in stages)

    fig = Figure(figsize=(10, 5), layout="constrained")
    ax = fig.subplots()
    for label, color in zip(("p50", "p95", "p99"), ("#007772", "#2555b2", "#ac4e18")):
        ax.plot(
            [s.rate_rps for s in stages],
            [getattr(s, label + "_ms") for s in stages],
            label=label,
            color=color,
            marker="o",
            markersize=4,
        )
    ax.axhline(slo, linestyle="--", color="#89235a", label=f"SLO = {slo} мс")
    ax.set(
        title="Время отклика одного экземпляра",
        xlabel="Заданная интенсивность, запросов/с",
        ylabel="Время отклика, мс",
        yscale="log",
    )
    ax.grid(alpha=0.25, which="both")
    ax.legend()
    fig.savefig(directory / "stages.png", dpi=150)


def git_revision() -> str | None:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True, stderr=subprocess.DEVNULL
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def calibrate(config: Config) -> None:
    now = datetime.now().astimezone()
    directory = ROOT / "results/calibration" / now.strftime("%Y%m%d-%H%M%S")
    cal = config.calibration
    revision = git_revision()
    with closing(docker.from_env()) as client, single_target(client, config) as image_id:
        directory.mkdir(parents=True)
        logger.info("Результаты: %s", directory)
        low = directory / "low.csv"
        run_load(client, config, low, low=True)
        baseline = read_stages(low, range(cal.low_rps, cal.low_rps + 1))[0].p50_ms
        if baseline is None or baseline <= 0:
            raise RuntimeError("Нет корректных измерений при низкой нагрузке")
        slo = calculate_slo(baseline, cal)
        logger.info("p50 = %.3f мс, SLO = %d мс", baseline, slo)
        raw = directory / "k6_raw.csv"
        run_load(client, config, raw, low=False)

    stages = read_stages(raw, cal.rates)
    mu = capacity(stages, slo, cal.max_error_share)
    save_stages(directory, stages, slo)
    result = {
        "slo_ms": slo,
        "mu_rps": mu,
        "p50_low_ms": baseline,
        "slo_factor": cal.slo_factor,
        "date": now.isoformat(),
        "target": config.target.model_dump(),
        "image_id": image_id,
        "git_commit": revision,
        "calibration": cal.model_dump(),
    }
    output = ROOT / "config/calibration.json"
    temporary = output.with_suffix(".tmp")
    temporary.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    temporary.replace(output)
    logger.info("SLO = %d мс, mu_rps = %s. Файл %s", slo, mu, output)
