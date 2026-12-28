import csv
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from workload.load import load_dataset
from workload.stats import Selection, daily_corr, run, select, summarize, ten_minutes

FIXTURES = Path(__file__).parent / "fixtures"


def test_fixture_stats(tmp_path, capsys):
    dataset = load_dataset().model_copy(
        update={"days": 2, "raw_dir": FIXTURES, "interim_dir": tmp_path}
    )
    config = tmp_path / "test.yaml"
    config.write_text(
        """selection:
  require_all_days: true
  min_mean_per_min: 0
  max_zero_share: 1
  min_daily_corr: null
  max_candidates: 20
""",
        encoding="utf-8",
    )
    run(dataset, config)
    with (tmp_path / "http_app_minutes.csv").open(newline="") as stream:
        header, a, b = csv.reader(stream)
    assert header == ["HashApp", "days_present", *map(str, range(2880))]
    assert a == ["a", "1", "4", "6"] + ["0"] * 1438 + [""] * 1440
    assert b == ["b", "2"] + ["0"] * 2880
    stats = pd.read_csv(tmp_path / "http_app_stats.csv", index_col="HashApp")
    app = stats.loc["a"]
    assert app.days_present == 1
    assert app.mean_per_min == pytest.approx(10 / 1440)
    assert app.zero_share == pytest.approx(1438 / 1440)
    assert app.median_per_min == app.p99_per_min == 0
    assert app.max_per_min == 6
    assert app.peak_to_mean == pytest.approx(864)
    assert app.cv == pytest.approx((52 / 1440 - (10 / 1440) ** 2) ** 0.5 / (10 / 1440))
    assert np.isnan(app.daily_corr)
    assert stats.loc["b", "zero_share"] == 1
    assert stats.loc["b", ["cv", "peak_to_mean", "daily_corr"]].isna().all()
    assert pd.read_csv(tmp_path / "candidates.csv").HashApp.tolist() == ["b"]
    assert (tmp_path / "candidates/b.png").read_bytes().startswith(b"\x89PNG")
    assert "days_present = 2" in capsys.readouterr().out
    unrelated = tmp_path / "candidates/personal.png"
    unrelated.touch()
    config.write_text(
        config.read_text(encoding="utf-8").replace("min_mean_per_min: 0", "min_mean_per_min: 1"),
        encoding="utf-8",
    )
    run(dataset, config)
    assert pd.read_csv(tmp_path / "candidates.csv").empty
    assert not (tmp_path / "candidates/b.png").exists()
    assert unrelated.exists()


def test_daily_profiles():
    # Две одинаковые суммы по интервалам и один обратный профиль.
    values = np.zeros((3, 1440))
    values[0, 0:2] = [1, 2]
    values[1, 9] = 3
    values[2, 10::10] = 3
    assert ten_minutes(values)[0].tolist() == [3] + [0] * 143
    assert daily_corr(values) == pytest.approx((1 - 1 - 1) / 3)
    values[2] = 0
    assert daily_corr(values) == pytest.approx(1)
    values[2] = np.nan
    assert np.isnan(daily_corr(values))


def test_selection(capsys):
    stats = pd.DataFrame(
        [
            summarize(app, np.full((2, 1440), count, dtype=float))
            for app, count in [("c", 2), ("a", 2), ("b", 3), ("d", 1)]
        ]
    )
    stats["daily_corr"] = [0.6, 0.6, 0.7, 0.9]
    rules = Selection(
        require_all_days=True,
        min_mean_per_min=2,
        max_zero_share=0,
        min_daily_corr=0.6,
        max_candidates=2,
    )
    assert select(stats, rules, 2).HashApp.tolist() == ["b", "a"]
    assert select(stats, rules.model_copy(update={"min_daily_corr": 0.8}), 2).empty
    output = capsys.readouterr().out
    assert "Кандидатов нет" in output and "min_daily_corr" in output
