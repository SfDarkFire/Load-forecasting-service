"""Расчёт метрик по снимку прогона и исходным файлам."""

import csv
import json
from collections import defaultdict
from pathlib import Path
from statistics import fmean

import numpy as np

from .plots import plot_run
from .profiles import Profile
from .report import read_json, report


def read_csv(path: Path):
    with path.open(encoding="utf-8", newline="") as stream:
        yield from csv.DictReader(stream)


def planned(profile: Profile) -> tuple[list[float], list[int]]:
    """Усреднить профиль по минутам, включая неполную последнюю минуту."""
    step = profile.step_model_seconds
    duration = step * len(profile.rate_rps)
    lengths = [min(60, duration - t) for t in range(0, duration, 60)]
    totals = [0.0] * len(lengths)
    for i, rate in enumerate(profile.rate_rps):
        t = i * step
        while t < (i + 1) * step:
            end = min((i + 1) * step, (t // 60 + 1) * 60)
            totals[t // 60] += rate * (end - t)
            t = end
    return [v / d for v, d in zip(totals, lengths)], lengths


def calculate(directory: Path) -> tuple[dict, dict]:
    meta = read_json(directory / "run_meta.json")
    profile = Profile.model_validate_json((directory / "profile.json").read_bytes())
    config = meta["config"]["analysis"]
    k = meta["k"]
    slo = meta["calibration"]["slo_ms"]
    target, lengths = planned(profile)
    warm = config["warmup_model_minutes"]
    events = [
        json.loads(line)
        for line in (directory / "events.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    raw = directory / "k6_raw.csv"
    origin = min((float(r["timestamp"]) for r in read_csv(raw)), default=None)
    if origin is None:
        raise ValueError("CSV k6 не содержит измерений")
    end = origin + sum(lengths) / k
    finished = next((e["t_epoch"] for e in events if e["event"] in ("run_finished", "error")), end)
    # В CSV k6 метки округлены до секунд, журнал стенда точнее.
    stop = finished if finished < end - 1 else end
    start = min(origin + warm * 60 / k, stop)
    counts = [0] * len(target)
    samples = [[] for _ in target]
    failed = violations = dropped = 0
    for row in read_csv(raw):
        t = float(row["timestamp"])
        if t >= stop:
            continue
        if row["metric_name"] == "dropped_iterations" and t >= start:
            dropped += int(float(row["metric_value"]))
        if row["metric_name"] != "http_req_duration":
            continue
        index = min(len(counts) - 1, int((t - origin) * k / 60))
        counts[index] += 1
        error = row["status"] != "200" or bool(row.get("error_code"))
        latency = float(row["metric_value"])
        if not error:
            samples[index].append(latency)
        if t >= start:
            failed += int(error)
            violations += int(error or latency > slo)

    total = sum(counts[warm:])
    valid = [v for group in samples[warm:] for v in group]
    percentiles = np.percentile(valid, [50, 95, 99]).tolist() if valid else [None] * 3
    p95 = [
        float(np.percentile(group, 95)) if len(group) >= config["min_requests_per_bin"] else None
        for group in samples
    ]
    actual = [count * k / d for count, d in zip(counts, lengths)]
    errors = [abs(a - b) / b if b else float(a != 0) for a, b in zip(actual[warm:], target[warm:])]
    deviation = fmean(errors) if errors else None
    expected = sum(rate * d / k for rate, d in zip(target[warm:], lengths[warm:]))
    lost = dropped / expected if expected else None

    # Площадь под ступенчатой кривой учитывает и ещё не зарегистрированные экземпляры.
    changes = sorted(
        (e["t_epoch"], 1 if e["event"] == "container_started" else -1)
        for e in events
        if e["event"] in ("container_started", "container_stopped")
    )
    initial = sum(delta for t, delta in changes if t <= origin)
    ops = sum(start <= t < stop and t > origin for t, _ in changes)
    cost = sum(delta * max(0, stop - max(t, start)) for t, delta in changes) * k / 60
    timeline = [(0.0, initial)]
    for t, delta in changes:
        if origin < t < stop:
            timeline.append(((t - origin) * k / 60, timeline[-1][1] + delta))
    timeline.append(((stop - origin) * k / 60, timeline[-1][1]))
    cpu = defaultdict(list)
    for row in read_csv(directory / "cpu_samples.csv"):
        if start <= float(row["t_epoch"]) < stop:
            cpu[row["instance"]].append(float(row["cpu_percent"]))
    host = [
        float(row["cpu_percent"])
        for row in read_csv(directory / "host_samples.csv")
        if start <= float(row["t_epoch"]) < stop
    ]
    host_mean = fmean(host) if host else None
    warnings = []
    if lost is not None and lost > 0.005:
        warnings.append("Доля пропущенных итераций k6 превышает 0,5%.")
    if host_mean is not None and host_mean > 85:
        warnings.append("Средняя загрузка CPU хоста превышает 85%.")
    if deviation is not None and deviation > 0.05:
        warnings.append("Среднее отклонение интенсивности от профиля превышает 5%.")
    if stop < end or any(n <= 0 for _, n in timeline):
        warnings.append("Профиль выходит за время работы стенда.")
    if not total:
        warnings.append("После исключения прогрева в окне анализа нет запросов.")
    metrics = {
        "run_id": meta["run_id"],
        "profile": profile.name,
        "n": meta["n"],
        "k": k,
        "requests_total": total,
        "requests_failed": failed,
        "slo_ms": slo,
        "slo_violation_share": violations / total if total else None,
        "latency_p50_ms": percentiles[0],
        "latency_p95_ms": percentiles[1],
        "latency_p99_ms": percentiles[2],
        "latency_p95_by_minute": p95[warm:],
        "container_minutes": cost,
        "scaling_ops": ops,
        "initial_instances": initial,
        "dropped_iterations": dropped,
        "dropped_share": lost,
        "achieved_vs_target_rps_mean_abs_error_share": deviation,
        "cpu_mean_by_instance": {name: fmean(values) for name, values in cpu.items()},
        "host_cpu_mean": host_mean,
        "warnings": warnings,
    }
    series = {"target": target, "actual": actual, "p95": p95, "instances": timeline, "warmup": warm}
    return metrics, {"series": series, "latencies": [v for group in samples for v in group]}


def analyze(directory: Path) -> dict:
    metrics, plots = calculate(directory)
    for name, data in (("metrics", metrics), ("series", plots["series"])):
        (directory / f"{name}.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8"
        )
    plot_run(directory, metrics, **plots)
    report(directory)
    return metrics


def append_summary(root: Path, metrics: dict) -> None:
    path = root / "summary.csv"
    row = {key: value for key, value in metrics.items() if not isinstance(value, (dict, list))}
    row["warnings"] = " ".join(metrics["warnings"])
    with path.open("a", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(row))
        if not stream.tell():
            writer.writeheader()
        writer.writerow(row)
