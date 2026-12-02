#!/usr/bin/env python3
"""Fail CI when the mutation score drops below the threshold.

Run after `mutmut run` and `mutmut export-cicd-stats`:

    python scripts/mutation_gate.py --min-score 80

Score = killed / (killed + survived + no_tests). Timeouts count as killed (the mutant made tests hang,
so tests noticed it); skipped and suspicious mutants are excluded.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def score(stats: dict) -> float:
    killed = stats.get("killed", 0) + stats.get("timeout", 0) + stats.get("segfault", 0)
    judged = killed + stats.get("survived", 0) + stats.get("no_tests", 0)
    return 100.0 * killed / judged if judged else 0.0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--stats", default="mutants/mutmut-cicd-stats.json")
    parser.add_argument("--min-score", type=float, default=80.0)
    args = parser.parse_args(argv)
    path = Path(args.stats)
    if not path.exists():
        print(f"missing {path}: run `mutmut run` and `mutmut export-cicd-stats` first", file=sys.stderr)
        return 2
    stats = json.loads(path.read_text())
    value = score(stats)
    print(f"mutation score {value:.1f}% (killed {stats.get('killed', 0)}, survived {stats.get('survived', 0)}, "
          f"no tests {stats.get('no_tests', 0)}, timeout {stats.get('timeout', 0)}); minimum {args.min_score}%")
    return 0 if value >= args.min_score else 1


if __name__ == "__main__":
    raise SystemExit(main())
