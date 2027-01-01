#!/usr/bin/env python3
"""What does a taxonomy cache rebuild change on a run's calls? (assaywatch#92)

    python scripts/cache_rebuild_effect.py --before CACHE --after CACHE \\
        [--calls results/2026-11-10/calls.tsv.gz] [--registry registry] \\
        [--retrieved data/retrieved] [--config PATH] [--today YYYY-MM-DD]

Read-only: it writes nothing, under `results/` or anywhere else. Progress goes to
standard error, the four sections to standard output, tab-separated inside each.

The calls are assessed twice with `drift.assess`, through the same
`report.assessment_inputs` bundle `report.md` uses, once per cache (each file is
named as `drift.scope_taxonomy` in a copy of the config). Nothing else differs
between the two readings: same calls, dates, config, registry and taxid map.

  missing taxids     called taxids with no parent link in each cache
  status             assay, status before, status after, where they differ
  scope and lineage  assay, out-of-scope count before and after, and whether the
                     lineage rows differ, for each assay where either differs
  species            taxid, species before, species after, for each called taxid
                     whose species differs (`-` is no species)

Exit 0 when it ran, 2 when an input is missing.
"""

from __future__ import annotations

import argparse
import copy
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from assaywatch import report  # noqa: E402
from assaywatch.calls import read_dates  # noqa: E402
from assaywatch.drift import AssayDrift, assess  # noqa: E402
from assaywatch.score import load_config  # noqa: E402
from assaywatch.validate import iter_files, load_assay  # noqa: E402


def _strip(acc: str) -> str:
    return acc.split(".", 1)[0]


def _lineage_rows(d: AssayDrift | None) -> list[tuple[Any, ...]]:
    """The lineage table of one assessment, in a form two of them can be compared by."""
    if d is None:
        return []
    return sorted(
        (s.lineage_name, s.taxid or 0, s.n_evaluable, s.n_detected) for s in (d.lineage_stats or [])
    )


def _read(calls: list[dict], assays: dict, retrieved: Path, cfg: dict, cache: Path, today: date, dates: dict):
    """(drift by assay, inputs) with `cache` as the taxonomy."""
    cfg = copy.deepcopy(cfg)
    cfg.setdefault("drift", {})["scope_taxonomy"] = str(cache)
    # This script compares a cache that has gaps, which is the case the stop on an unplaced
    # taxid (#94) exists to refuse; the comparison is its whole purpose, so the check is off here.
    with mock.patch("assaywatch.taxonomy.check_placed", lambda *a, **k: None):
        inputs = report.assessment_inputs(calls, assays, retrieved, cfg)
    return assess(calls, dates, cfg, today=today, **inputs), inputs


def _called_taxids(calls: list[dict], taxids: dict[str, int] | None) -> set[int]:
    by_acc = {_strip(k): v for k, v in (taxids or {}).items()}
    return {by_acc[a] for a in (_strip(r["record_id"]) for r in calls) if a in by_acc}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--before", type=Path, required=True, help="the taxonomy cache before the rebuild")
    ap.add_argument("--after", type=Path, required=True, help="the taxonomy cache after the rebuild")
    ap.add_argument("--calls", type=Path, default=Path("results/2026-11-10/calls.tsv.gz"))
    ap.add_argument("--registry", type=Path, default=Path("registry"))
    ap.add_argument("--retrieved", type=Path, default=Path("data/retrieved"))
    ap.add_argument("--config", type=Path, default=None)
    ap.add_argument("--today", default=None, help="the run date the recent window is anchored to")
    args = ap.parse_args(argv)

    needed = [args.before, args.after, args.calls, args.registry, args.retrieved]
    if args.config:
        needed.append(args.config)
    missing = [p for p in needed if not p.exists()]
    if missing:
        for p in missing:
            print(f"missing input: {p}", file=sys.stderr)
        return 2

    t0 = time.monotonic()

    def stage(name: str) -> None:
        print(f"[{time.monotonic() - t0:7.1f} s] {name}", file=sys.stderr, flush=True)

    cfg = load_config(args.config)
    assays = {a.id: a for a in (load_assay(p) for p in iter_files(args.registry))}
    today = date.fromisoformat(args.today or args.calls.parent.name[:10])
    calls = report.load_calls_as_reported(args.calls, assays, cfg)
    stage("calls loaded")
    dates = read_dates(args.retrieved)
    stage("dates read")
    before, in_b = _read(calls, assays, args.retrieved, cfg, args.before, today, dates)
    stage("BEFORE assessed")
    after, in_a = _read(calls, assays, args.retrieved, cfg, args.after, today, dates)
    stage("AFTER assessed")

    tax_b, tax_a = in_b["taxonomy"], in_a["taxonomy"]
    if tax_b is None or tax_a is None:
        print("the config does not read a taxonomy (drift.scope_taxonomy)", file=sys.stderr)
        return 2
    called = _called_taxids(calls, in_a["taxids"])

    def lacks(tax: Any) -> int:
        return sum(tax.canonical(t) not in tax.parent for t in called)

    print("missing taxids")
    print(f"before\t{lacks(tax_b)}\tafter\t{lacks(tax_a)}")

    ids = sorted(set(before) | set(after))
    print("\nstatus")
    for aid in ids:
        sb, sa = getattr(before.get(aid), "status", "-"), getattr(after.get(aid), "status", "-")
        if sb != sa:
            print(f"{aid}\t{sb}\t{sa}")

    print("\nscope and lineage")
    for aid in ids:
        ob, oa = getattr(before.get(aid), "out_of_scope", 0), getattr(after.get(aid), "out_of_scope", 0)
        lineage = "yes" if _lineage_rows(before.get(aid)) != _lineage_rows(after.get(aid)) else "no"
        if ob != oa or lineage == "yes":
            print(f"{aid}\t{ob}\t{oa}\tlineage rows differ: {lineage}")

    print("\nspecies")
    for tx in sorted(called):
        sb, sa = tax_b.species_of(tx), tax_a.species_of(tx)
        if sb != sa:
            print(f"{tx}\t{sb or '-'}\t{sa or '-'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
