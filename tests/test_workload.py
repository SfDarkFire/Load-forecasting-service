import io
import sys
import tarfile
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import requests

from workload import cli
from workload.download import PREFIX, fetch, unpack
from workload.load import check_schema, load_dataset, read_day

FIXTURES = Path(__file__).parent / "fixtures"
DAY = FIXTURES / f"{PREFIX}01.csv"


def test_read_day():
    frame = read_day(DAY, chunksize=2)
    assert frame.shape == (3, 1444)
    assert frame.Trigger.tolist() == ["http"] * 3
    assert frame.HashFunction.tolist() == ["f1", "f3", "f4"]
    assert frame.groupby("HashApp")[["1", "2"]].sum().to_dict("index") == {
        "a": {"1": 4, "2": 6},
        "b": {"1": 0, "2": 0},
    }
    assert read_day(FIXTURES / f"{PREFIX}02.csv").HashApp.tolist() == ["b"]


def test_schema(tmp_path):
    path = tmp_path / "bad.csv"
    path.write_text(DAY.read_text().replace("HashApp", "other").replace(",1440", ",1439"))
    with pytest.raises(ValueError) as exc:
        check_schema(path, load_dataset())
    assert all(key in str(exc.value) for key in ["HashApp", "other", "1440", "1439"])


def make_archive(tmp_path: Path, days: list[int]) -> Path:
    archive = tmp_path / "files.tar.xz"
    with tarfile.open(archive, "w:xz") as tar:
        for i, day in enumerate(days):
            tar.add(DAY, arcname=f"folder/{i}/{PREFIX}{day:02d}.csv")
        info = tarfile.TarInfo("../outside.txt")
        info.size = 1
        tar.addfile(info, io.BytesIO(b"x"))
    return archive


def test_archive_cli(tmp_path, monkeypatch, caplog):
    dataset = load_dataset().model_copy(update={"raw_dir": tmp_path / "raw"})
    archive = make_archive(tmp_path, list(range(1, 15)))
    monkeypatch.setattr(cli, "load_dataset", lambda: dataset)
    monkeypatch.setattr(cli, "fetch", lambda *a: pytest.fail("Запрос сети"))
    monkeypatch.setattr(sys, "argv", ["workload", "download", "--archive", str(archive)])
    with caplog.at_level("INFO"):
        cli.main()
    assert len(list(dataset.raw_dir.glob("*.csv"))) == 14
    assert (dataset.raw_dir / DAY.name).read_bytes() == DAY.read_bytes()
    assert not (tmp_path / "outside.txt").exists()
    assert "d14.csv" in caplog.text


@pytest.mark.parametrize(
    ("days", "message"), [([1], "d02.csv"), ([1, 1], "Повтор"), ([15], "Неожиданный")]
)
def test_bad_archive(tmp_path, days, message):
    dataset = load_dataset().model_copy(update={"raw_dir": tmp_path / "raw"})
    with pytest.raises(ValueError, match=message):
        unpack(make_archive(tmp_path, days), dataset)
    assert not list(dataset.raw_dir.iterdir())


@pytest.mark.parametrize(
    "yes,answer,expected", [(True, None, True), (False, "да", True), (False, "нет", False)]
)
def test_download(tmp_path, monkeypatch, capsys, yes, answer, expected):
    head = MagicMock()
    head.return_value.__enter__.return_value.headers = {"Content-Length": "123"}
    get = MagicMock()
    get.return_value.__enter__.return_value.iter_content.return_value = [b"a" * 123]
    monkeypatch.setattr(requests, "head", head)
    monkeypatch.setattr(requests, "get", get)

    def confirm(prompt):
        assert answer is not None
        assert "123" in capsys.readouterr().out
        get.assert_not_called()
        return answer

    monkeypatch.setattr("builtins.input", confirm)
    path = fetch(tmp_path, yes)
    head.assert_called_once()
    if expected:
        assert path.read_bytes() == b"a" * 123
    else:
        get.assert_not_called()
        assert path is None


def test_offline(tmp_path, monkeypatch):
    monkeypatch.setattr(requests, "head", MagicMock(side_effect=requests.ConnectionError))
    with pytest.raises(ValueError, match="--archive"):
        fetch(tmp_path, False)
