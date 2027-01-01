"""Print the taxonomy top-up's size from the newest run record under a results directory.

    python scripts/topup_line.py results

`scripts/weekly_run.sh` calls this after the pipeline so the weekly log says how many taxids
the top-up asked NCBI about and placed. Four weekly lines are what decide when the tracked
cache is next refreshed by pull request (#94, user story 10). Reads
`results/DATE/taxonomy-topup.json`, which the Snakefile's `taxonomy_topup` rule writes.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def _line(results: Path) -> str:
    records = sorted(results.glob("????-??-??*/taxonomy-topup.json"))
    if not records:
        return f"taxonomy top-up: no run record under {results}"
    path = records[-1]
    doc = json.loads(path.read_text())
    return (
        f"taxonomy top-up ({path.parent}): asked {doc['asked']}, placed {doc['placed']}, "
        f"merged {len(doc['merged'])}, NCBI has no record of {len(doc['deleted'])}; "
        f"the top-up holds {doc['topup']['taxids_held']} taxids"
    )


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: topup_line.py RESULTS_DIR", file=sys.stderr)
        return 2
    print(_line(Path(args[0])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
