#!/usr/bin/env python3
"""Did the missing `asm` taxids move any scope, lineage or status? (assaywatch#30 item 1)

    python scripts/asm_taxid_effect.py                      # from the repo root, on the Mac
    python scripts/asm_taxid_effect.py --calls results/2026-11-10/calls.tsv.gz --today 2026-11-10

Read-only. Until the backfill of 2026-12-29 no `asm` record had a taxid: the assembly
writer wrote no `taxid` column and the sidecar held no `GCA_` accession. This script
assesses one run's calls twice with `drift.assess`, through the same
`report.assessment_inputs` bundle `report.md` uses:

  WITH     the taxid map as it stands now (sidecar plus archive columns), which covers
           the `asm` accessions;
  WITHOUT  the same map with the taxid of every accession listed in an `asm` archive's
           metadata taken out, which is what every assessment before the backfill saw.

Nothing else differs between the two: same calls, dates, config, registry, scope map
and taxonomy. It then lists, for every assay, each field that differs. "Moved" means a
difference in one of the fields in `_FIELDS` and `_INTERVALS` (status, pooled status,
recent and baseline counts, out-of-scope count, lineage verdict, override and coverage,
the footprint counts, clustered intervals and cluster failures, the note), the
out-of-scope calls, the per-lineage counts or the per-species counts. The
`hierarchical` fit is not compared: nothing reads it for a status.

`--assays asm` assesses only the `asm` assays, which takes minutes instead of half an
hour; `--trace ID` prints one assay's baseline lineage-year table under both maps, the
table the lineage gates (`lineage.lineages_never_covered`, `lineages_ever_covered`)
reduce to sets. Every number in docs/journal/2026-12-31-asm-taxid-effect.md is printed
by this script, in one of the two runs the entry names.

`asm` accessions are found by reading the `accession` column of every
`<taxid>/asm/*.meta.tsv.gz`, not by prefix, so a `GCA_` record anywhere else is not
counted as one.
"""

from __future__ import annotations

import argparse
import gzip
import inspect
import sys
import time
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from assaywatch import report  # noqa: E402
from assaywatch.drift import EVALUABLE, AssayDrift, assess  # noqa: E402
from assaywatch.lineage import DETECTED_DEFAULT, lineage_of  # noqa: E402
from assaywatch.score import load_config  # noqa: E402
from assaywatch.validate import iter_files, load_assay  # noqa: E402

#: The AssayDrift fields compared one by one. The lineage and species tables are
#: compared separately, as whole tables, in `_summary`.
_FIELDS = (
    "status",
    "status_pooled",
    "recent_detected",
    "recent_evaluable",
    "baseline_detected",
    "baseline_evaluable",
    "out_of_scope",
    "lineage_verdict",
    "lineage_override",
    "lineage_coverage",
    "recent_footprints",
    "baseline_footprints",
    "recent_footprints_detected",
    "flag_survives_clustering",
    "cluster_failures",
    "coarse_footprint_rows",
    "note",
)
#: Interval fields, compared rounded to `_PLACES` like the lineage coverage.
_INTERVALS = ("recent_ci_clustered", "recent_ci_by_footprint", "change_ci_clustered")
_PLACES = 6


def _strip(acc: str) -> str:
    return acc.split(".", 1)[0]


def _asm_accessions(retrieved: Path) -> set[str]:
    """Every accession, without version, listed in an `asm` archive's metadata."""
    out: set[str] = set()
    for meta in sorted(Path(retrieved).glob("*/asm/*.meta.tsv.gz")):
        with gzip.open(meta, "rt") as fh:
            header = (fh.readline() or "").rstrip("\n").split("\t")
            if "accession" not in header:
                continue
            ai = header.index("accession")
            for line in fh:
                cells = line.rstrip("\n").split("\t")
                if len(cells) > ai and cells[ai]:
                    out.add(_strip(cells[ai]))
    return out


def _without(taxids: dict[str, int], accessions: set[str]) -> dict[str, int]:
    """A copy of `taxids` with every key whose bare accession is in `accessions` dropped."""
    return {k: v for k, v in taxids.items() if _strip(k) not in accessions}


def _summary(d: AssayDrift) -> dict[str, Any]:
    """The comparable reading of one AssayDrift."""
    out = {f: getattr(d, f) for f in _FIELDS}
    if out["lineage_coverage"] is not None:
        out["lineage_coverage"] = round(out["lineage_coverage"], _PLACES)
    for f in _INTERVALS:
        out[f] = tuple(round(x, _PLACES) for x in getattr(d, f))
    out["lineages"] = sorted(
        (s.lineage_name, s.taxid or 0, s.n_evaluable, s.n_detected) for s in (d.lineage_stats or [])
    )
    out["species"] = sorted(((k or 0), tuple(v)) for k, v in (d.species_counts or {}).items())
    out["out_of_scope_calls"] = sorted(
        (tx, tuple(sorted(c.items()))) for tx, c in (d.out_of_scope_calls or {}).items()
    )
    return out


def _year_table(
    baseline_calls: list[dict],
    taxa_cache: dict[int, str],
    taxids: dict[str, int],
    resolvers: list | None,
    *,
    threshold: float,
    min_records_for_year: int,
    detected_calls: tuple[str, ...] = DETECTED_DEFAULT,
) -> list[tuple[str, int, int, int, bool, bool]]:
    """(lineage, year, detected, evaluable, measured, cleared) for each baseline lineage-year.

    The table `lineage._measured_and_working` reduces to two sets, kept per year so
    the entry can say which year moved a lineage between "worked" and "never covered".
    """
    counts: dict[tuple[str, int], list[int]] = {}
    for c in baseline_calls:
        if c["call"] not in EVALUABLE:
            continue
        key = (lineage_of(c, taxa_cache, taxids, resolvers), c["year"])
        k = counts.setdefault(key, [0, 0])
        k[0] += c["call"] in detected_calls
        k[1] += 1
    return [
        (lin, year, det, n, n >= min_records_for_year, det / n >= threshold)
        for (lin, year), (det, n) in sorted(counts.items())
    ]


def _moved(before: dict[str, Any], after: dict[str, Any], ids: list[str]) -> list[tuple[str, str, Any, Any]]:
    """(assay, field, before, after) for each compared field that differs."""
    rows: list[tuple[str, str, Any, Any]] = []
    for aid in ids:
        a, b = before.get(aid), after.get(aid)
        if (a is None) != (b is None):
            rows.append((aid, "present", a is not None, b is not None))
            continue
        if a is None:
            continue
        sa, sb = _summary(a), _summary(b)
        for k in sa:
            if sa[k] != sb[k]:
                rows.append((aid, k, sa[k], sb[k]))
    return rows


def _at_species(calls: list[dict], taxonomy: Any) -> list[dict]:
    """Copies of `calls` with each taxid replaced by its species (kept when it has none).

    For the trace only: what the baseline would look like if strain-level taxids the
    taxa cache does not name were grouped with their species.
    """
    out = []
    for c in calls:
        tx = c.get("taxid")
        sp = taxonomy.species_of(tx) if (taxonomy is not None and tx) else None
        out.append({**c, "taxid": sp or tx})
    return out


@contextmanager
def _capture_lineage_inputs(assay_ids: set[str], into: dict[str, dict]):
    """Record what `AssayDrift._lineage_check` is given for each of `assay_ids`.

    `drift.assess` builds the baseline calls inside and does not return them, and the
    lineage gates read nothing else, so this is the one place they can be seen. The
    method itself runs unchanged; the wrapper is removed on exit.
    """
    original = AssayDrift._lineage_check
    sig = inspect.signature(original)

    def wrapped(self, *args, **kwargs):
        if self.assay_id in assay_ids:
            bound = sig.bind(self, *args, **kwargs)
            bound.apply_defaults()
            into[self.assay_id] = dict(bound.arguments)
        return original(self, *args, **kwargs)

    AssayDrift._lineage_check = wrapped
    try:
        yield
    finally:
        AssayDrift._lineage_check = original


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--calls", type=Path, default=Path("results/2026-11-10/calls.tsv.gz"))
    ap.add_argument("--registry", type=Path, default=Path("registry"))
    ap.add_argument("--retrieved", type=Path, default=Path("data/retrieved"))
    ap.add_argument("--config", type=Path, default=None)
    ap.add_argument("--today", default=None, help="the run date the recent window is anchored to")
    ap.add_argument(
        "--assays",
        default=None,
        help="assess only these assays (comma-separated ids, or `asm` for the asm assays); default all",
    )
    ap.add_argument(
        "--trace",
        default=None,
        help="comma-separated assay ids: print each one's baseline lineage-year table under both maps",
    )
    args = ap.parse_args(argv)

    t0 = time.monotonic()

    def stage(name: str) -> None:
        print(f"[{time.monotonic() - t0:7.1f} s] {name}", file=sys.stderr, flush=True)

    cfg = load_config(args.config)
    assays = {a.id: a for a in (load_assay(p) for p in iter_files(args.registry))}
    asm_taxa = set((cfg.get("assemblies") or {}).get("taxa") or [])
    asm_assays = sorted(
        aid for aid, a in assays.items() if a.target.taxid in asm_taxa and a.status.value != "deprecated"
    )
    today = date.fromisoformat(args.today or args.calls.parent.name[:10])

    stage("registry and config loaded")
    calls = report.load_calls_as_reported(args.calls, assays, cfg)
    if args.assays:
        keep = set(asm_assays) if args.assays == "asm" else set(args.assays.split(","))
        calls = [r for r in calls if r["assay_id"] in keep]
    stage("calls loaded")
    dates = report.read_dates(args.retrieved)
    stage("dates read")
    inputs = report.assessment_inputs(calls, assays, args.retrieved, cfg)
    stage("assessment inputs built")
    taxids = inputs["taxids"] or {}
    asm = _asm_accessions(args.retrieved)
    without = dict(inputs, taxids=_without(taxids, asm) or None)

    called = {_strip(r["record_id"]) for r in calls}
    asm_called = {_strip(r["record_id"]) for r in calls if _strip(r["record_id"]) in asm}
    asm_rows = [r for r in calls if _strip(r["record_id"]) in asm]
    mapped = {_strip(k) for k in taxids}

    print(f"calls file\t{args.calls}")
    print(f"recent window anchored to\t{today.isoformat()}")
    print(f"assays in the registry\t{len(assays)}")
    print(f"assays with calls assessed\t{len({r['assay_id'] for r in calls})}")
    print(f"asm taxa in config\t{len(asm_taxa)}")
    print(f"asm assays (registry taxid in assemblies.taxa, not deprecated)\t{len(asm_assays)}")
    print(f"asm accessions in archive metadata\t{len(asm)}")
    print(f"asm accessions with a taxid now\t{len(asm & mapped)}")
    print(
        f"asm accessions with a taxid in WITHOUT\t{len(asm & {_strip(k) for k in without['taxids'] or {}})}"
    )
    print(f"accessions in the calls\t{len(called)}")
    print(f"asm accessions in the calls\t{len(asm_called)}")
    print(f"call rows on asm accessions\t{len(asm_rows)}")
    by_assay: dict[str, int] = {}
    for r in asm_rows:
        by_assay[r["assay_id"]] = by_assay.get(r["assay_id"], 0) + 1
    print(f"assays with a call row on an asm accession\t{len(by_assay)}")

    traced = set(args.trace.split(",")) if args.trace else set()
    seen: dict[str, dict] = {}
    with _capture_lineage_inputs(traced, seen):
        with_ = assess(calls, dates, cfg, today=today, **inputs)
    seen_with, seen = seen, {}
    stage("WITH assessed")
    with _capture_lineage_inputs(traced, seen):
        without_ = assess(calls, dates, cfg, today=today, **without)
    seen_without = seen
    stage("WITHOUT assessed")
    for aid in sorted(traced):
        for label, got in (("WITHOUT", seen_without), ("WITH", seen_with)):
            kw = got.get(aid)
            if kw is None:
                print(f"\ntrace\t{aid}\t{label}\tno lineage check ran")
                continue
            d = (with_ if label == "WITH" else without_)[aid]
            print(f"\ntrace\t{aid}\t{label}\tnote\t{d.note}")
            print(
                f"trace\t{aid}\t{label}\tthreshold\t{d.threshold}\tmin_records_for_year\t{kw['min_records_for_year']}"
            )
            base = kw["baseline_calls"] or []
            tables = [("trace", base)]
            if label == "WITH":
                rolled = _at_species(base, inputs.get("taxonomy"))
                unnamed = {c["taxid"] for c in base if c["taxid"] and c["taxid"] not in kw["taxa_cache"]}
                still = {c["taxid"] for c in rolled if c["taxid"] and c["taxid"] not in kw["taxa_cache"]}
                print(
                    f"trace\t{aid}\tbaseline taxids the taxa cache does not name\t{len(unnamed)}"
                    f"\tof them the taxonomy cannot place at a named species\t{len(still)}"
                )
                tables.append(("trace at species", rolled))
            for tag, rows in tables:
                print(f"{tag}\tlineage\tyear\tdetected\tevaluable\tmeasured\tcleared")
                for row in _year_table(
                    rows,
                    kw["taxa_cache"],
                    kw["taxid_sidecar"],
                    kw["resolvers"],
                    threshold=d.threshold,
                    min_records_for_year=kw["min_records_for_year"],
                    detected_calls=d.detected_calls,
                ):
                    print(f"{tag}\t" + "\t".join(str(x) for x in row))
    print()
    print(
        "assay\tasm call rows\tstatus WITH\tstatus WITHOUT\tout_of_scope WITH\tout_of_scope WITHOUT\tlineages WITH\tlineages WITHOUT"
    )
    for aid in sorted(set(asm_assays) | set(by_assay)):
        a, b = with_.get(aid), without_.get(aid)
        print(
            f"{aid}\t{by_assay.get(aid, 0)}\t{a.status if a else '-'}\t{b.status if b else '-'}"
            f"\t{a.out_of_scope if a else '-'}\t{b.out_of_scope if b else '-'}"
            f"\t{len(a.lineage_stats or []) if a else '-'}\t{len(b.lineage_stats or []) if b else '-'}"
        )

    moved_asm = _moved(without_, with_, sorted(set(asm_assays) | set(by_assay)))
    moved_all = _moved(without_, with_, sorted(set(with_) | set(without_)))
    print()
    print(f"fields that differ, asm assays\t{len(moved_asm)}")
    print(f"assays with a difference, asm assays\t{len({m[0] for m in moved_asm})}")
    print(f"fields that differ, all assessed assays\t{len(moved_all)}")
    print(f"assays with a difference, all assessed assays\t{len({m[0] for m in moved_all})}")
    status_moves = [m for m in moved_all if m[1] in ("status", "status_pooled")]
    print(f"status fields that differ, all assessed assays\t{len(status_moves)}")
    fields = sorted({m[1] for m in moved_all})
    for f in fields:
        print(f"assays differing in {f}\t{len({m[0] for m in moved_all if m[1] == f})}")
    for aid, field, before, after in moved_all:
        print(f"moved\t{aid}\t{field}\tWITHOUT={before}\tWITH={after}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
