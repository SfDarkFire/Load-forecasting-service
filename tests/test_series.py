import csv
import hashlib
import json
from pathlib import Path

import pytest
import yaml

from workload.load import CONFIG, load_dataset
from workload.series import Split, export_series

APP = "a" * 64
OTHER = "b" * 64


def prepare(tmp_path: Path, missing: bool = False):
    dataset = load_dataset().model_copy(
        update={"interim_dir": tmp_path, "series_dir": tmp_path / "series"}
    )
    data = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    data["selected_apps"] = [APP, OTHER]
    config = tmp_path / "data.yaml"
    config.write_text(yaml.safe_dump(data), encoding="utf-8")
    with (tmp_path / "http_app_minutes.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["HashApp", "days_present", *range(20160)])
        writer.writerow([APP, 14, *range(20160)])
        if missing:
            writer.writerow([OTHER, 13, *([""] * 1440), *([0] * 18720)])
        else:
            writer.writerow([OTHER, 14, *([0] * 20160)])
    return dataset, config


def test_export(tmp_path):
    dataset, config = prepare(tmp_path)
    export_series(dataset, config)
    for app in [APP, OTHER]:
        path = dataset.series_dir / f"{app[:8]}.csv"
        with path.open() as stream:
            reader = csv.reader(stream)
            assert next(reader) == ["minute_index", "day", "minute_of_day", "count"]
            for i, row in zip(range(20160), reader, strict=True):
                assert list(map(int, row)) == [i, 1 + i // 1440, i % 1440, i if app == APP else 0]
        meta = json.loads(path.with_suffix(".meta.json").read_text())
        assert meta["HashApp"] == app
        assert meta["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
        assert meta["split"] == {"train_days": [1, 10], "val_days": [11, 12], "test_days": [13, 14]}
        assert meta["statistics"]["days_present"] == 14
        assert path.with_suffix(".png").read_bytes().startswith(b"\x89PNG")
        if app == OTHER:
            assert meta["statistics"]["daily_corr"] is None


def test_missing_day(tmp_path):
    dataset, config = prepare(tmp_path, True)
    with pytest.raises(ValueError, match="пропуски"):
        export_series(dataset, config)
    assert not dataset.series_dir.exists()


@pytest.mark.parametrize("val", [[10, 12], [12, 12], [11, 10], [11, 13]])
def test_bad_split(val):
    with pytest.raises(ValueError, match="должно|интервал"):
        Split(train_days=[1, 10], val_days=val, test_days=[13, 14]).validate_days(14)
