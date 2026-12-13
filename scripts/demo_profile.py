"""Создание демонстрационных профилей для проверки стенда."""

import argparse
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from stand.config import ROOT
from stand.profiles import demos


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--minutes", type=int, default=10)
    parser.add_argument("--base-rps", type=float, default=10)
    parser.add_argument("--peak-rps", type=float, default=50)
    parser.add_argument("--noise", type=float, default=0.5)
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    for profile in demos(args.minutes, args.base_rps, args.peak_rps, args.noise, args.seed):
        profile.save(ROOT / "data/profiles" / f"{profile.name}.json")


if __name__ == "__main__":
    main()
