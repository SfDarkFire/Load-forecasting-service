import json
import subprocess
from pathlib import Path


def test_stages() -> None:
    script = """
        import { schedule, steps } from './loadgen/k6/stages.js';
        console.log(JSON.stringify({
            replay: schedule([5, 10, 12.5], 60, 10),
            calibration: steps(5, 15, 5),
            constant: steps(5, 5, 5),
        }));
    """
    output = subprocess.check_output(
        ["node", "--input-type=module", "-e", script],
        cwd=Path(__file__).resolve().parents[1],
        text=True,
    )
    plans = json.loads(output)
    assert plans["calibration"] == [5, 10, 15]
    assert plans["constant"] == [5]
    assert plans["replay"] == {
        "durationMs": 6000,
        "count": 3,
        "stages": [
            {"duration": "6000ms", "target": 5},
            {"duration": "0s", "target": 10},
            {"duration": "6000ms", "target": 10},
            {"duration": "0s", "target": 12},
            {"duration": "3000ms", "target": 12},
            {"duration": "0s", "target": 13},
            {"duration": "3000ms", "target": 13},
        ],
    }
