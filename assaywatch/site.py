"""The website's data layer: one run's numbers, extracted once, as plain JSON.

    python -m assaywatch.site extract results/2026-10-31/calls.tsv.gz --out website/data
    python -m assaywatch.site render --data website/data --out website

WHY THIS IS TWO PHASES. Extraction reads a 3.4M-row calls table and runs the drift
and site-drift assessments over it, which costs minutes; rendering is string
formatting and costs seconds. Splitting them means the presentation can be
iterated on without re-reading the table, and -- more importantly -- the rendered
site is a pure function of a committed JSON file, so what the pages claim can be
diffed, tested and regenerated without the archives, which are 9 GB and not
distributed.

WHERE THE NUMBERS COME FROM. `report.build` and `sitedrift.build`, the same two
calls `figures.py` makes, rather than by parsing `report.md`. An earlier prototype
of this site (2026-10-17, `assaywatch-viz`) parsed the rendered markdown with a
regex; that is a second implementation of the same arithmetic and free to
disagree with the first. Everything here is read off the `AssayDrift` and
`AssaySites` objects the report itself renders from.

WHAT IS DELIBERATELY WITHHELD. An assay whose registry entry carries a blocking
`needs_review` flag (`report.held_out_reasons`: `not_screenable`, `do_not_use`
and the rest of `review.OPEN`; `literature_mined` never reaches the site, which
shows the curated registry only) gets no status here, exactly as it gets none in
the report. The reasons are shown instead. Printing a status with a caveat beside
it would be the status wearing a disclaimer, and the report decided against that;
a site that did otherwise would be the most-read surface in the project
contradicting the report on the assays most likely to be wrong.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]

#: Bumped when a field changes meaning. `render` refuses data it does not know.
SCHEMA = 1


@dataclass
class RoundPoint:
    """One round of a nested protocol, as it performs ALONE.

    Round 1 is the gate: nothing downstream runs where the outer pair misses,
    so a protocol page lists every round's own share beside the protocol's.
    Measured on the PROTOCOL's records, scope and recent window, not the
    round's own: `evaluable` therefore equals the protocol's recent evaluable.
    No status, because a round's status describes its own target, which may
    be wider (Messmer's genus round 1 under a species protocol).
    `share` is None when the round had nothing evaluable in the window.
    """

    assay_id: str
    round: str
    detected: int
    evaluable: int
    share: float | None


@dataclass
class YearPoint:
    """One deposit year for one assay. `share` is None when nothing was evaluable."""

    year: int
    detected: int
    evaluable: int
    share: float | None
    recent: bool  # inside the recent window this run used


@dataclass
class PositionPoint:
    """One oligo position that at least one record mismatches."""

    oligo: str  # forward | reverse | probe
    pos_3prime: int  # 1 = the terminal base
    base: str  # the oligo base as the screen used it
    n_mismatch: int
    detected_with: int
    evaluable_with: int
    detected_without: int
    evaluable_without: int
    substitutions: list[list[Any]]  # [[oligo_base, record_base, n], ...] commonest first
    in_3prime_zone: bool


@dataclass
class LineagePoint:
    lineage: str
    taxid: int | None
    evaluable: int
    detected: int
    share: float
    ci: list[float]


@dataclass
class AssayPage:
    """Everything one assay's dashboard shows."""

    assay_id: str
    name: str
    status: str  # "" when withheld
    withheld_reasons: list[list[str]]  # [[flag, note], ...]; non-empty means no status
    taxon: str
    taxid: int | None
    gene: str
    chemistry: str
    doi: str
    reference: str
    design_year: int | None
    amplicon_bp: int | None
    entry_status: str  # active | draft | deprecated
    review_flags: list[str]
    scope_taxids: list[int]
    exclusivity_taxids: list[int]
    query: str
    title_requires: list[str]
    oligos: dict[str, str]  # role -> sequence, 5'->3'
    # The verdict's arithmetic, all of it, so a reader can recompute by hand.
    recent_detected: int = 0
    recent_evaluable: int = 0
    recent_ci: list[float] = field(default_factory=lambda: [0.0, 1.0])
    baseline_detected: int = 0
    baseline_evaluable: int = 0
    baseline_ci: list[float] = field(default_factory=lambda: [0.0, 1.0])
    change_ci: list[float] = field(default_factory=lambda: [-1.0, 1.0])
    window_months: int = 0
    recent_from: str = ""
    threshold: float = 0.9
    #: `drift.min_records_for_drift`: below this many evaluable records a year
    #: series carries no trend worth drawing. None on an extract made before
    #: this field existed, and the renderer then draws the chart as it used to.
    min_records: int | None = None
    #: `citation.claim`: what the paper says it detects; "" until the paper is reread.
    claim: str = ""
    #: `citation.description`: what the assay is, in plain words; "" where none is written.
    description: str = ""
    #: `source.page_note`: the curator's note, shown near the status; "" where none is written.
    page_note: str = ""
    note: str = ""
    trend: str = ""
    years: list[YearPoint] = field(default_factory=list)
    positions: list[PositionPoint] = field(default_factory=list)
    lineages: list[LineagePoint] = field(default_factory=list)
    #: The rounds behind a nested protocol, each with its own standalone figures.
    #: Empty on an assay page, which has no rounds.
    rounds: list[RoundPoint] = field(default_factory=list)
    #: Where the product length varies there is no single `amplicon_bp`: the
    #: entry declares this measured [low, high] instead, and usually
    #: `species_sizes`, one {taxid, bp: [lo, hi], n_records, note} per band.
    amplicon_bp_range: list[int] = field(default_factory=list)
    species_sizes: list[dict[str, Any]] = field(default_factory=list)
    # How much of what was screened reached the statistics at all. The site says
    # this per assay because the project's first known limitation is that the
    # denominator is drift-correlated: 65.7% of rows never reach it.
    screened_rows: int = 0
    no_amplicon_rows: int = 0
    exclusions: list[list[Any]] = field(default_factory=list)
    out_of_scope: int = 0
    #: The calls table's `reason` for `fail` rows, commonest first, one count per record:
    #: failures with no position on the mismatch chart. Empty on a withheld page, a
    #: protocol page and an older extract.
    failure_reasons: list[tuple[str, int]] = field(default_factory=list)


#: `fail` reasons naming a failure the per-base mismatch chart CANNOT draw: the record has
#: no site for an oligo, rather than mismatches under one. An allow-list on purpose, and not
#: "the reason is non-empty" (fixed 2026-11-10, review finding 1). Under
#: `scoring.engine: serial` every ordinary penalty failure carries `score.combine`'s
#: "<roles> blocked", which is precisely what the chart DOES draw, so keying off emptiness
#: printed the opposite of the truth on every page the moment the engine was flipped. A
#: reason may carry a "; <detail>" tail (`score.py`), so only the head is matched.
NO_POSITION_REASONS: frozenset[str] = frozenset({"no probe site inside amplicon"})
NO_POSITION_SUFFIXES: tuple[str, ...] = ("undetermined record bases under the oligos",)


def has_no_position(reason: str) -> bool:
    """Does this `fail` reason name a failure with no position for the mismatch chart?"""
    head = reason.split(";", 1)[0].strip()
    return head in NO_POSITION_REASONS or head.endswith(NO_POSITION_SUFFIXES)


def failure_reasons(
    calls_path: Path, assay_ids: set[str], *, min_records: int, shown: int
) -> dict[str, list[tuple[str, int]]]:
    """{assay: [(reason, records), ...]}: why its `fail` rows failed, where the row says.

    Only the reasons in `NO_POSITION_REASONS`/`NO_POSITION_SUFFIXES` count: a `fail` whose
    reason is blank, or is the serial engine's "<roles> blocked", is a penalty failure the
    mismatch chart draws, and must not be reported as one it cannot. On the 2026-11-01 run
    under `engine: budget` there is one such string, 'no probe site inside amplicon', with
    no number in it, so the string itself is the kind; 11,127 rows on 30 assays.

    Counted through `key_calls_by_accession`, because the table repeats rows (G2R WA_F's
    5,235 are 3,123 records) and a fail on an old version or a RefSeq copy isn't a record
    that fails now. That rule needs an assay's other rows too, so filtering to `fail` first
    would miscount. TWO PASSES, because `site.extract` already peaks near 5 GB: the first
    finds the few assays with a reason at all, and only those are held in the second.

    Counts everything screened, before the scope filter, so this can exceed the page's
    denominator; the page says so.
    """
    import csv

    from assaywatch.calls import _open, key_calls_by_accession
    from assaywatch.refseq_twins import beside

    def rows() -> Any:
        # newline="" because `reason` is the one column documented as able to hold a line
        # break (`collect.py`), and universal-newline translation mangles a quoted field
        # that does (review finding 2). The guards below are `calls.read_calls`'s, for the
        # same reason it has them: concatenated screens produce short rows, and `reason` is
        # the LAST column `Call.as_row` emits, so it is the first one a truncated row loses.
        # An unguarded index here aborts the whole extract, not just this block (finding 3).
        with _open(calls_path, newline="") as fh:
            reader = csv.reader(fh, delimiter="\t")
            header = next(reader, None) or []
            if not all(c in header for c in ("assay_id", "record_id", "call", "reason")):
                return
            cols = [header.index(c) for c in ("assay_id", "record_id", "call", "reason")]
            width = max(cols) + 1
            for line in reader:
                if len(line) >= width:
                    yield [" ".join(line[i].split()) for i in cols]

    with_reason = {
        a for a, _, call, why in rows() if call == "fail" and has_no_position(why) and a in assay_ids
    }
    if not with_reason:
        return {}
    kept = [
        {"assay_id": a, "record_id": r, "call": call, "reason": why}
        for a, r, call, why in rows()
        if a in with_reason
    ]
    counts: dict[str, Counter[str]] = defaultdict(Counter)
    for row in key_calls_by_accession(kept, beside(calls_path)):
        if row["call"] == "fail" and has_no_position(row["reason"]):
            counts[row["assay_id"]][row["reason"]] += 1
    out = {}
    for assay_id, reasons in counts.items():
        top = [(why, n) for why, n in reasons.most_common(shown) if n >= min_records]
        if top:
            out[assay_id] = top
    return out


def _pos_in_zone(pos: int, zone: int) -> bool:
    return pos <= zone


def extract(
    calls_path: Path,
    registry_dir: Path,
    retrieved: Path,
    cfg: dict[str, Any],
    run_date: str | None = None,
) -> dict[str, Any]:
    """Everything the site needs from one run, as JSON-ready dicts.

    Runs both assessments, as `figures.build` does and for the same reason: the
    rendered documents are a view of these numbers and parsing them back would be
    a second implementation free to disagree.
    """
    from assaywatch import report as report_mod
    from assaywatch import sitedrift as sitedrift_mod
    from assaywatch.drift import STATUS_ORDER
    from assaywatch.validate import iter_files, load_assay

    run_date = run_date or calls_path.parent.name
    assays = {a.id: a for a in (load_assay(p) for p in iter_files(registry_dir))}
    min_records = int((cfg.get("drift") or {}).get("min_records_for_drift", 15))

    _, _, drifts, (nest_drifts, nest_registry, rounds_alone) = report_mod.build(
        calls_path, registry_dir, retrieved, cfg, run_date=run_date
    )
    # Every status, not sitedrift's default three: a stable assay's mismatch map is
    # exactly what tells a reader WHY it is stable, and the site has room the
    # markdown report does not.
    _, _, sites = sitedrift_mod.build(
        calls_path,
        registry_dir,
        retrieved,
        cfg,
        statuses=STATUS_ORDER,
        run_date=run_date,
        include_withheld=True,  # the page draws the map, and still gives no status
    )
    by_site = {s.assay_id: s for s in sites}

    zone = int((cfg.get("scoring") or {}).get("primer_3prime_window", 5))
    pages = [
        _page(assays[aid], d, by_site.get(aid), zone, min_records)
        for aid, d in sorted(drifts.items())
        if aid in assays
    ]
    # Not for a withheld assay: its page has no chart or verdict for this to sit beside.
    site_cfg = cfg.get("site") or {}
    reasons = failure_reasons(
        calls_path,
        {p.assay_id for p in pages if not p.withheld_reasons},
        min_records=int(site_cfg.get("failure_reasons_min_records", 10)),
        shown=int(site_cfg.get("failure_reasons_shown", 3)),
    )
    for p in pages:
        p.failure_reasons = reasons.get(p.assay_id, [])
    # The nested protocols, in the same page shape so the renderer needs no second
    # one, but under their own key: merging them into `assays` would inflate every
    # count the site states about the registry, and a protocol is not an assay.
    # They carry no site-drift map of their own, since a mismatch belongs to the
    # round whose oligo carries it.
    from assaywatch.nested import paths as _paths

    route = {p.nest_id: p.rounds for p in _paths(assays)}
    nest_pages = []
    for aid, d in sorted(nest_drifts.items()):
        if aid not in nest_registry:
            continue
        page = _page(nest_registry[aid], d, None, zone, min_records)
        # Each round ALONE, measured on the protocol's own records with its
        # scope and window: a shared genus round 1 under a species protocol
        # would otherwise report the genus. The gap to the protocol's share is
        # then the gating and nothing else.
        from assaywatch.nested import round_alone_id

        page.rounds = []
        for r in route.get(aid, ()):
            if r not in assays:
                continue
            d_r = rounds_alone.get(round_alone_id(aid, r))
            k = d_r.recent_detected if d_r else 0
            n = d_r.recent_evaluable if d_r else 0
            page.rounds.append(
                RoundPoint(
                    assay_id=r,
                    round=str(getattr(assays[r].source, "nested_round", "") or ""),
                    detected=k,
                    evaluable=n,
                    share=k / n if n else None,
                )
            )
        nest_pages.append(page)
    return {
        "schema": SCHEMA,
        "run_date": run_date,
        "threshold": float((cfg.get("drift") or {}).get("detect_fraction_threshold", 0.9)),
        "assays": [asdict(p) for p in pages],
        "nests": [asdict(p) for p in nest_pages],
    }


def _page(assay: Any, d: Any, sites: Any, zone: int, min_records: int | None = None) -> AssayPage:
    from assaywatch.report import held_out_reasons

    withheld = [[f, n] for f, n in held_out_reasons(assay)]
    recent_year = d.recent_year if d.recent_year is not None else 0
    years = [
        YearPoint(
            year=y,
            detected=ys.detected,
            evaluable=ys.evaluable,
            share=ys.fraction,
            recent=bool(recent_year and y >= recent_year),
        )
        for y, ys in sorted(d.years.items())
    ]
    positions = [
        PositionPoint(
            oligo=p.oligo,
            pos_3prime=p.pos_3prime,
            base=p.base,
            n_mismatch=p.n_mismatch,
            detected_with=p.detected_with,
            evaluable_with=p.evaluable_with,
            detected_without=p.detected_without,
            evaluable_without=p.evaluable_without,
            substitutions=[list(s) for s in p.substitutions],
            in_3prime_zone=_pos_in_zone(p.pos_3prime, zone),
        )
        for p in (sites.positions if sites else [])
    ]
    lineages = [
        LineagePoint(
            lineage=ls.lineage_name,
            taxid=ls.taxid,
            evaluable=ls.n_evaluable,
            detected=ls.n_detected,
            share=ls.share,
            ci=[ls.ci_lower, ls.ci_upper],
        )
        for ls in (d.lineage_stats or [])
    ]
    oligos = {}
    for role in ("forward", "reverse", "probe"):
        o = getattr(assay.oligos, role, None)
        if o is not None:
            oligos[role] = o.seq

    return AssayPage(
        assay_id=assay.id,
        name=assay.name,
        status="" if withheld else d.status,
        withheld_reasons=withheld,
        claim=assay.citation.claim or "",
        description=assay.citation.description or "",
        page_note=(assay.source.page_note if assay.source else None) or "",
        taxon=assay.target.taxon_name or "",
        taxid=assay.target.taxid,
        gene=assay.target.gene or "",
        chemistry=assay.chemistry.value,
        doi=assay.citation.doi or "",
        reference=assay.citation.reference or "",
        design_year=assay.citation.design_year,
        amplicon_bp=assay.amplicon_bp,
        amplicon_bp_range=list(assay.amplicon_bp_range or []),
        species_sizes=[
            {"taxid": b.taxid, "bp": list(b.bp), "n_records": b.n_records, "note": b.note or ""}
            for b in (assay.species_sizes or [])
        ],
        entry_status=assay.status.value,
        review_flags=[r.flag.value for r in (assay.needs_review or [])],
        scope_taxids=list(assay.target.scope_taxids or []),
        exclusivity_taxids=list(assay.target.exclusivity_taxids or []),
        query=assay.target.query or "",
        title_requires=list(assay.target.title_requires or []),
        oligos=oligos,
        recent_detected=d.recent_detected,
        recent_evaluable=d.recent_evaluable,
        recent_ci=list(d.recent_ci),
        baseline_detected=d.baseline_detected,
        baseline_evaluable=d.baseline_evaluable,
        baseline_ci=list(d.baseline_ci),
        change_ci=list(d.change_ci),
        window_months=d.window_months,
        recent_from=str(d.recent_from),
        threshold=d.threshold,
        min_records=min_records,
        note=d.note,
        trend=_trend_text(d),
        years=years,
        positions=positions,
        lineages=lineages,
        screened_rows=d.screened_rows,
        no_amplicon_rows=d.no_amplicon_rows,
        exclusions=[[k, v] for k, v in sorted(d.exclusions.items(), key=lambda kv: -kv[1])],
        out_of_scope=d.out_of_scope,
    )


def _p(p: float) -> str:
    """A p-value that never prints as `p=0`, which is a rounding artefact and not
    a result: the test underflows long before the probability is zero."""
    return "p < 1e-300" if p <= 0 else f"p = {p:.3g}"


def _trend_text(d: Any) -> str:
    """The Cochran-Armitage trend as one phrase, or "" when there is none.

    Both trends are reported where they exist, and the site says so when they
    disagree, because by-record is an upper bound on the evidence and
    by-footprint is nearer a lower bound (`drift.AssayDrift.trend_by_footprint`).
    """
    t, f = d.trend, d.trend_by_footprint
    if t is None and f is None:
        return ""
    bits = []
    if t is not None:
        bits.append(f"by record {t.direction} ({_p(t.p)}, {t.n_years} years)")
    if f is not None:
        bits.append(f"by footprint {f.direction} ({_p(f.p)})")
    if t is not None and f is not None and t.direction != f.direction:
        bits.append("**the two disagree on direction**")
    return "; ".join(bits)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("extract", help="read one run into website/data/run.json")
    e.add_argument("calls", type=Path)
    e.add_argument("--registry", type=Path, default=ROOT / "registry")
    e.add_argument("--retrieved", type=Path, default=ROOT / "data" / "retrieved")
    e.add_argument("--config", type=Path, default=None)
    e.add_argument("--run-date", default=None)
    e.add_argument("--out", type=Path, required=True)
    e.add_argument(
        "--composition",
        type=Path,
        help="composition.json from the composition stage; writes the panel's own compact file",
    )
    args = ap.parse_args(argv)

    from assaywatch.score import load_config

    cfg = load_config(args.config)
    data = extract(args.calls, args.registry, args.retrieved, cfg, run_date=args.run_date)
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / "run.json"
    path.write_text(json.dumps(data, indent=1, sort_keys=False) + "\n")
    n = len(data["assays"])
    withheld = sum(1 for a in data["assays"] if a["withheld_reasons"])
    print(f"{path}: {n} assays from {data['run_date']}, {withheld} with a status withheld", file=sys.stderr)
    # The composition panel's own file, beside run.json and deliberately NOT inside it:
    # run.json is 2.5 MB and committed every week (decided 2026-11-02). Absent, the site
    # renders exactly what it did.
    if args.composition is None and (args.out / "composition.json").exists():
        print(
            f"WARNING: {args.out / 'composition.json'} was not refreshed; without --composition "
            "it stays on its old run, and site_render refuses a mismatch",
            file=sys.stderr,
        )
    if args.composition is not None and args.composition.exists():
        from assaywatch.composition import read_summary, write_site_data

        comp = write_site_data(
            read_summary(args.composition),
            args.out,
            max_bytes=int((cfg.get("composition") or {}).get("site_max_bytes", 1_500_000)),
        )
        print(f"{comp}: {comp.stat().st_size:,} bytes", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
