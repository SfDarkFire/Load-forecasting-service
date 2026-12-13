import json
from pathlib import Path

import pytest

from stand.analyze import analyze, calculate
from stand.profiles import Profile
from stand.report import compare


def fixture(folder: Path, profile: str = "a") -> Path:
    folder.mkdir()
    Profile(name=profile, source="demo", rate_rps=[1, 1, 1]).save(folder / "profile.json")
    meta = {
        "run_id": folder.name,
        "date": "2026-01-01",
        "profile_sha256": profile,
        "n": 1,
        "k": 10,
        "git_commit": "abc",
        "dirty": False,
        "calibration": {"slo_ms": 100, "mu_rps": 20},
        "config": {"analysis": {"warmup_model_minutes": 1, "min_requests_per_bin": 2}},
    }
    (folder / "run_meta.json").write_text(json.dumps(meta))
    (folder / "k6_raw.csv").write_text(
        "metric_name,timestamp,metric_value,status,error_code\n"
        "vus,100,2,,\n"
        "http_req_duration,101,500,502,1502\n"
        "http_req_duration,106,10,200,\n"
        "http_req_duration,107,110,200,\n"
        "http_req_duration,108,5000,0,1050\n"
        "dropped_iterations,112,1,,\n"
        "http_req_duration,115,100,200,\n"
    )
    (folder / "cpu_samples.csv").write_text("t_epoch,instance,cpu_percent\n101,a,5\n110,a,60\n")
    (folder / "host_samples.csv").write_text("t_epoch,cpu_percent\n105,30\n109,90\n")
    events = [
        (98, "container_started", "a", 1),
        (109, "container_started", "b", 2),
        (112, "container_stopped", "b", 1),
        (118, "run_finished", "", 1),
    ]
    (folder / "events.jsonl").write_text(
        "".join(
            json.dumps(
                {"t_epoch": t, "event": event, "instance": name, "n_running": n, "n_registered": n}
            )
            + "\n"
            for t, event, name, n in events
        )
    )
    return folder


def test_metrics(tmp_path: Path) -> None:
    path = fixture(tmp_path / "run")
    m, _ = calculate(path)
    assert m["requests_total"] == 4 and m["requests_failed"] == 1
    assert m["slo_violation_share"] == 0.5
    assert m["latency_p95_ms"] == 109
    assert m["latency_p95_by_minute"] == [105, None]
    assert m["initial_instances"] == 1 and m["scaling_ops"] == 2
    assert m["container_minutes"] == 2.5
    assert m["cpu_mean_by_instance"] == {"a": 60}
    assert m["host_cpu_mean"] == 90
    assert m["dropped_share"] == pytest.approx(1 / 12)
    assert len(m["warnings"]) == 3
    with (path / "events.jsonl").open("a") as stream:
        stream.write('{"t_epoch":116,"event":"container_stopped"}\n')
    assert len(calculate(path)[0]["warnings"]) == 4


@pytest.mark.parametrize(("finished", "warning"), [(117.99, False), (116, True)])
def test_timestamp_precision(tmp_path: Path, finished: float, warning: bool) -> None:
    directory = fixture(tmp_path / "precision")
    path = directory / "events.jsonl"
    records = [json.loads(line) for line in path.read_text().splitlines()]
    records[-1]["t_epoch"] = finished
    path.write_text("".join(json.dumps(row) + "\n" for row in records))
    metrics, _ = calculate(directory)
    assert any("время работы" in w for w in metrics["warnings"]) is warning


def test_reports(tmp_path: Path) -> None:
    first = fixture(tmp_path / "run_A")
    second = fixture(tmp_path / "run_B", "b")
    for folder in (first, second):
        analyze(folder)
    combined = compare([second, first], tmp_path / "comparison.html")
    for path, count in [(first / "report.html", 3), (combined, 2)]:
        html = path.read_text(encoding="utf-8")
        assert "run_A" in html and "109" in html
        assert "<script" not in html and 'src="http' not in html and 'href="http' not in html
        assert html.count("data:image/png;base64,") == count
        assert path.stat().st_size < 5_000_000
    assert "Профили нагрузки различаются" in html
    assert html.index("run_B") < html.index("run_A")
