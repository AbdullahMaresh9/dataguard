"""Write every test fixture to a folder, e.g. for manual Excel verification (EV-01/EV-02).

Usage (from backend/):  .venv/bin/python ../scripts/gen_fixtures.py [OUT_DIR] [--large N]

OUT_DIR defaults to ``<repo>/fixtures-out`` (git-ignored). ``--large N`` also writes
``students_<N>.xlsx`` for performance work. Hostile fixtures (zip bomb, XXE, traversal) are
written too: they are what the importer must reject, so handle them with care.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "backend"))


def main() -> None:
    from tests.fixtures import factory

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", nargs="?", type=Path, default=REPO / "fixtures-out")
    parser.add_argument("--large", type=int, action="append", default=[])
    args = parser.parse_args()
    out: Path = args.out
    out.mkdir(parents=True, exist_ok=True)
    for name, build in factory.BUILDERS.items():
        target = out / name
        target.unlink(missing_ok=True)
        build(target)
        print(f"{target.stat().st_size:>12,}  {name}")
    for n in args.large:
        target = out / f"students_{n}.xlsx"
        target.unlink(missing_ok=True)
        factory.normal_students(target, rows=n)
        print(f"{target.stat().st_size:>12,}  {target.name}")


if __name__ == "__main__":
    main()
