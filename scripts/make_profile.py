"""Подготовка профиля из поминутного ряда."""

import argparse
import json
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from stand.config import ROOT, load_config
from stand.profiles import from_csv


def default_peak() -> float:
    config = load_config()
    path = ROOT / "config/calibration.json"
    mu = json.loads(path.read_text(encoding="utf-8")).get("mu_rps") if path.is_file() else None
    if not isinstance(mu, (float, int)) or mu <= 0:
        raise ValueError("Нужна калибровка с определённым mu_rps или явный --peak-rps")
    return config.analysis.peak_fraction * config.instances.max * mu


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--start", help="Значение поля minute или timestamp первой строки окна")
    parser.add_argument("--length", type=int)
    parser.add_argument("--peak-rps", type=float)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    path = args.out or ROOT / "data/profiles" / (args.csv.stem + ".json")
    try:
        peak = default_peak() if args.peak_rps is None else args.peak_rps
        from_csv(args.csv, path.stem, args.start, args.length, peak).save(path)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
