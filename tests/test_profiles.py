from pathlib import Path

import pytest

from stand.profiles import Profile, demos, from_csv


def test_demo_roundtrip(tmp_path: Path) -> None:
    profiles = demos(10, 8, 40, 0.5, 42)
    assert [p.name for p in profiles] == ["ramp", "spike", "steady"]
    assert [p.rate_rps for p in profiles] == [p.rate_rps for p in demos(10, 8, 40, 0.5, 42)]
    for p in profiles:
        path = tmp_path / f"{p.name}.json"
        p.save(path)
        assert Profile.model_validate_json(path.read_bytes()) == p
        assert len(p.rate_rps) == 10


@pytest.mark.parametrize("column", ["minute", "timestamp"])
def test_peak(tmp_path: Path, column: str) -> None:
    path = tmp_path / "series.csv"
    path.write_text(f"{column},count\n0,999\n1,60\n2,240\n3,120\n4,500\n")
    profile = from_csv(path, "series", "1", 3, 80)
    assert profile.rate_rps == [20, 80, 40]
    with pytest.raises(ValueError):
        from_csv(path, "series", "4", 2, 80)
