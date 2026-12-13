"""Автономные HTML-отчёты."""

import base64
import json
from datetime import UTC, datetime
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from .config import ROOT
from .plots import comparison_plot

ENV = Environment(
    loader=FileSystemLoader(ROOT / "stand/templates"), autoescape=True, undefined=StrictUndefined
)
FIELDS = [
    ("requests_total", "Запросы"),
    ("requests_failed", "Ошибки"),
    ("slo_violation_share", "Нарушения SLO, %"),
    ("latency_p50_ms", "p50, мс"),
    ("latency_p95_ms", "p95, мс"),
    ("latency_p99_ms", "p99, мс"),
    ("container_minutes", "Контейнеро-минуты"),
    ("scaling_ops", "Операции масштабирования"),
    ("dropped_iterations", "Пропуски k6"),
    ("slo_ms", "SLO, мс"),
    ("mu_rps", "μ, запросов/с"),
]


def display(value, key: str = "") -> str:
    if value is None:
        return "—"
    if key == "slo_violation_share":
        return f"{100 * value:.3f}".replace(".", ",")
    if isinstance(value, float):
        return f"{value:.3f}".rstrip("0").rstrip(".").replace(".", ",")
    return str(value)


ENV.filters["display"] = display
ENV.filters["clock"] = lambda t: datetime.fromtimestamp(t, UTC).isoformat(timespec="milliseconds")


def table(data: dict, prefix: str = "") -> list[tuple[str, object]]:
    rows = []
    for key, value in data.items():
        if isinstance(value, dict):
            rows.extend(table(value, prefix + key + "."))
        else:
            rows.append((prefix + key, value))
    return rows


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def load(directory: Path) -> dict:
    meta = read_json(directory / "run_meta.json")
    metrics = read_json(directory / "metrics.json")
    metrics["mu_rps"] = meta["calibration"]["mu_rps"]
    return {"meta": meta, "metrics": metrics, "series": read_json(directory / "series.json")}


def encode(data: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(data).decode("ascii")


def render(template: str, path: Path, **params) -> Path:
    html = ENV.get_template(template).render(fields=FIELDS, **params)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")
    return path


def report(directory: Path) -> Path:
    run = load(directory)
    with (directory / "events.jsonl").open(encoding="utf-8") as stream:
        events = [json.loads(line) for _, line in zip(range(101), stream)]
    charts = [
        (title, encode((directory / "plots" / (name + ".png")).read_bytes()))
        for name, title in [
            ("load_vs_time", "Нагрузка и экземпляры"),
            ("latency_vs_time", "Время отклика p95"),
            ("latency_hist", "Распределение времени отклика"),
        ]
    ]
    return render(
        "report.html.j2",
        directory / "report.html",
        **run,
        charts=charts,
        events=events,
        settings=[
            ("Параметры стенда", table(run["meta"]["config"])),
            ("Калибровка", table(run["meta"]["calibration"])),
        ],
    )


def compare(directories: list[Path], out: Path | None = None) -> Path:
    runs = [load(path) for path in directories]
    warnings = []
    if len({r["meta"]["profile_sha256"] for r in runs}) > 1:
        warnings.append("Профили нагрузки различаются.")
    if len({r["metrics"]["k"] for r in runs}) > 1:
        warnings.append("Коэффициенты сжатия времени различаются.")
    charts = [
        (title, encode(comparison_plot(runs, latency)))
        for title, latency in [("Время отклика p95", True), ("Число экземпляров", False)]
    ]
    path = out or ROOT / "results" / datetime.now().strftime("comparison_%Y%m%d-%H%M%S.html")
    return render("compare.html.j2", path, runs=runs, warnings=warnings, charts=charts)
