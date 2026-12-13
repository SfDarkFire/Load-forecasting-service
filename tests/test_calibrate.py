from pathlib import Path

import pytest

from stand.calibrate import Stage, calculate_slo, capacity, read_stages
from stand.config import ROOT, load_config


@pytest.mark.parametrize(("median", "expected"), [(20.9, 100), (25, 100), (25.01, 150)])
def test_slo(median: float, expected: int) -> None:
    assert calculate_slo(median, load_config().calibration) == expected


def stage(index: int, p95: float = 100, errors: float = 0.01) -> Stage:
    return Stage(index, index * 5, 100, errors, 20, p95, 140)


@pytest.mark.parametrize(
    "bad", [stage(2, 101), stage(2, errors=0.02), Stage(2, 10, 0, None, None, None, None)]
)
def test_first_failure_ends_prefix(bad: Stage) -> None:
    assert capacity([stage(1), bad, stage(3)], 100, 0.01) == 5


def test_limits(caplog: pytest.LogCaptureFixture) -> None:
    assert capacity([stage(1), stage(2)], 100, 0.01) == 10
    assert "увеличьте end_rps" in caplog.text
    assert capacity([stage(1, 200)], 100, 0.01) is None
    assert "Уменьшите start_rps" in caplog.text


def test_read_stages(tmp_path: Path) -> None:
    raw = tmp_path / "raw.csv"
    raw.write_text(
        "metric_name,metric_value,status,error_code,extra_tags\n"
        "http_req_duration,10,200,,stage=1\n"
        "http_req_failed,0,200,,stage=1\n"
        "http_req_duration,30,200,,stage=1\n"
        "http_req_duration,5000,0,1050,stage=1\n"
        "http_req_duration,3,502,1502,stage=2\n",
        encoding="utf-8",
    )
    first, second = read_stages(raw, range(5, 15, 5))
    assert first.requests_total == 3
    assert first.error_share == pytest.approx(1 / 3)
    assert (first.p50_ms, first.p95_ms, first.p99_ms) == pytest.approx((20, 29, 29.8))
    assert second == Stage(2, 10, 1, 1, None, None, None)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("low_rps", "true"),
        ("step_seconds", "0"),
        ("slo_factor", ".nan"),
        ("start_rps", "101"),
        ("max_error_share", "1.1"),
        ("max_vus", "1"),
        ("cpu_limit", "-1"),
        ("work_iterations", "'10'"),
    ],
)
def test_bad_config(tmp_path: Path, key: str, value: str) -> None:
    text = (ROOT / "config/stand.yaml").read_text(encoding="utf-8")
    path = tmp_path / "bad.yaml"
    lines = [
        f"  {key}: {value}" if line.strip().startswith(key + ":") else line
        for line in text.splitlines()
    ]
    path.write_text("\n".join(lines), encoding="utf-8")
    with pytest.raises(ValueError, match="Ошибка конфигурации"):
        load_config(path)
