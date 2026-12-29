from pathlib import Path

import numpy as np
import pytest
import yaml

from scripts import make_profile
from stand.profiles import Profile
from workload import windows
from workload.load import CONFIG, load_dataset


def build(tmp_path: Path, monkeypatch, start: int = 17280, peak: float | None = 75):
    dataset = load_dataset().model_copy(update={"profiles_dir": tmp_path})
    config = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    app = "a" * 64
    config["selected_apps"] = [app]
    config["selected_windows"] = [{"app": app, "type": "growth", "start_minute": start}]
    path = tmp_path / "data.yaml"
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    monkeypatch.setattr(windows, "load_series", lambda *_: np.arange(20160))
    monkeypatch.setattr(make_profile, "ROOT", tmp_path)
    windows.make_profiles(dataset, peak, config=path)
    return Profile.model_validate_json((tmp_path / "azure_aaaaaaaa_growth.json").read_bytes())


def test_azure_profile(tmp_path, monkeypatch):
    start = 18660
    profile = build(tmp_path, monkeypatch, start)
    assert profile.source == "azure:aaaaaaaa"
    assert profile.window == {
        "app": "aaaaaaaa",
        "type": "growth",
        "start_minute": start,
        "days": [13, 14],
    }
    assert profile.counts_per_min == list(range(start, start + 180))
    assert profile.history_counts_per_min == list(range(start - 1440, start))
    assert max(profile.rate_rps) == pytest.approx(75)
    assert np.array(profile.rate_rps) * 60 / profile.scale_factor == pytest.approx(
        profile.counts_per_min
    )


def test_missing_calibration(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="--peak-rps"):
        build(tmp_path, monkeypatch, peak=None)


@pytest.mark.parametrize("start", [17279, 19981])
def test_outside_test_days(tmp_path, monkeypatch, start):
    with pytest.raises(ValueError, match="вне тестовой части"):
        build(tmp_path, monkeypatch, start)


def test_calibrated_peak(tmp_path, monkeypatch):
    (tmp_path / "config").mkdir()
    (tmp_path / "config/calibration.json").write_text('{"mu_rps": 11}')
    profile = build(tmp_path, monkeypatch, peak=None)
    config = make_profile.load_config()
    assert max(profile.rate_rps) == pytest.approx(
        11 * config.analysis.peak_fraction * config.instances.max
    )
