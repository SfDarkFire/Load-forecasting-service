"""Проверка точности воспроизведения профиля по CSV k6 без перегрузки."""

import argparse
import csv
import json
from collections import Counter
from pathlib import Path
from urllib.parse import parse_qs


def check_replay(profile: Path, raw: Path, compression: float) -> bool:
    data = json.loads(profile.read_text(encoding="utf-8"))
    duration = data["step_model_seconds"] / compression
    counts: Counter[int] = Counter()
    dropped = failed = 0
    with raw.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            if row["metric_name"] == "dropped_iterations":
                dropped += int(float(row["metric_value"]))
            elif row["metric_name"] == "http_req_duration":
                stage = int(parse_qs(row["extra_tags"])["stage"][0])
                counts[stage] += 1
                if row["status"] != "200" or row["error_code"]:
                    failed += 1

    print(f"Пропущено итераций: {dropped}, неуспешных запросов: {failed}")
    passed = not (failed or dropped)
    for index, rate in enumerate(data["rate_rps"], start=1):
        expected = rate * duration
        actual = counts.pop(index, 0)
        difference = abs(actual - expected)
        error = difference / expected if expected else float(bool(actual))
        print(f"Этап {index}: план {expected:g}, факт {actual}, отклонение {error:.2%}")
        if difference > 0.05 * expected:
            passed = False
    return passed and not counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--k", type=float, default=10)
    args = parser.parse_args()
    raise SystemExit(0 if check_replay(args.profile, args.csv, args.k) else 1)
