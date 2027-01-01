#!/usr/bin/env python3
"""What would AssayWatch have said on a past date? Tier-2 validation's measuring stick.

    python scripts/retrospective.py --as-of 2014-01-01 --assay Batrachochytrium_dendrobatidis_ITS1_5_8S_Boyle_2004
    python scripts/retrospective.py --cases docs/validation-cases.tsv

Every threshold in config.yaml was set by eye, so the statuses mean "worth
looking at" rather than anything measured. The way to calibrate them is to ask
whether the tool agrees with assays whose real-world performance the literature
later reported — using only the sequence records that existed before that
report, so the tool is not told the answer.

An "as of" run is the ordinary report pipeline with two restrictions: records
deposited on or after the cutoff are dropped, and the recent window is measured
backwards from the cutoff instead of from today. Nothing else changes, so a
retrospective verdict is directly comparable with a current one.

With --cases it reads a TSV of expected verdicts and prints a confusion matrix:

    assay_id  as_of  expect  source
    Batrachochytrium_..._Boyle_2004  2014-01-01  works  10.xxxx/yyy (Table 2)

`expect` is `works` (the literature found it detecting its target), `fails`
(false negatives or a redesign were reported) or `partial` (it covers some of
the diversity and not the rest). Statuses map on as: stable/watch -> works,
declining -> fails, low coverage -> partial, and insufficient data / no recent
data -> undecided, counted separately because an assay the tool declines to
judge is not the same as one it judges correctly — that distinction is what
calibrates min_records_for_drift.

A `partial` result against a `works` expectation is reported as `weaker`, not
as a disagreement: a pan-family assay detecting 71% of a genus is consistent
with a paper that used it successfully on the isolates it had.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import Any, TypeVar

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from assaywatch import refseq_twins  # noqa: E402
from assaywatch.accession import strip_version  # noqa: E402
from assaywatch.clustermaps import cluster_assays, cluster_maps  # noqa: E402
from assaywatch.drift import assess, reduced_not_detected_ids  # noqa: E402
from assaywatch.lineage import (  # noqa: E402
    load_taxa_cache,
    name_lineages_from_taxonomy,
    sublineage_resolvers,
    title_assays,
)
from assaywatch.metadata import read_patent_accessions, read_titles  # noqa: E402
from assaywatch.report import (  # noqa: E402
    apply_anchor_fdr,
    called_taxids,
    key_calls_by_accession,
    read_calls,
    read_dates,
)
from assaywatch.score import load_config  # noqa: E402
from assaywatch.taxonomy import Taxonomy, UnplacedTaxids, check_placed, taxonomy_from_config  # noqa: E402

# `low coverage` is its own outcome, not a failure: it says the assay is below
# threshold with no measurable fall, i.e. it never covered all of this diversity.
# That is compatible with a paper reporting successful use on the samples it had,
# so scoring it as "fails" turned four honest `works` cases into disagreements.
WORKS = {"stable", "watch"}
FAILS = {"declining"}
PARTIAL = {"low coverage"}
# Statuses the tool declines to judge. Anything not named above is undecided too, so a new
# status added to drift.py reads as "declined" until someone decides what it means, rather
# than being scored as one of the three outcomes by accident.
UNDECIDED = {"insufficient data", "no recent data", "no data"}

_V = TypeVar("_V")


def precision_lines(rows: list[tuple[str, str, str, str]], intervals: str = "jeffreys") -> list[str]:
    """What the confusion matrix means for someone reading a flag. Rows are
    (expect, mechanism, status, verdict), one per case.

    The summary line above reports only cell counts, and every statement of this
    tool's performance until 2026-10-23 was sensitivity: "flags 5 of 11
    documented failures". Nobody had computed the other direction, which is the
    one a lab acting on a `declining` row needs: of the assays the tool calls
    declining, how many had actually failed? On the frozen 2026-10-22 table the
    answer was 2 of 9.

    Three further facts the headline hid are printed with it, because each changes
    how the headline reads:

    - which status earned each `fails` agreement. `classify` credits `low
      coverage` for a coverage-mechanism failure, defensibly, but then a "catch"
      may not be the drift flag at all (3 of the 5 were not);
    - how many `fails` cases are drift-mechanism at all (1 of 11), i.e. how much
      ground truth the drift flag actually has;
    - an interval on each proportion, because with ~7 independent failure events
      a one-case change is inside the noise and the number should look like it.

    THE ESTIMATOR IS NAMED IN EVERY LINE, and that is not pedantry: the shipped
    2026-10-22 report said "Intervals are Wilson 95%" over numbers half of which
    were Wald, which is how a zero-width interval reached a verdict. So a Wilson
    line says `CI` and a Jeffreys line says `CrI`, because one is a confidence
    interval about a procedure and the other a credible interval about the
    quantity, and at these counts a reader is entitled to know which.

    Jeffreys is the default where it can be had, because this matrix is the one
    place in the project whose counts are single digits
    (`docs/bayesian-scoring-plan.md` C3), and `docs/journal/2026-10-23-baseline.md`
    already quotes Jeffreys figures for it. It needs scipy, which is the
    `[lineage]` extra, so Wilson remains the fallback: this summary must not be
    the thing that makes scipy mandatory.
    """
    from assaywatch.interval import wilson_interval

    estimator = intervals
    if estimator == "jeffreys":
        try:
            from assaywatch.interval import jeffreys_interval

            jeffreys_interval(1, 2)  # does scipy actually import here
        except SystemExit:
            estimator = "wilson"

    def frac(k: int, n: int) -> str:
        if not n:
            return f"{k}/{n}"
        if estimator == "jeffreys":
            from assaywatch.interval import jeffreys_interval

            lo, hi = jeffreys_interval(k, n)
            return f"{k}/{n} = {k / n:.0%} (95% CrI {lo:.0%}-{hi:.0%})"
        lo, hi = wilson_interval(k, n)
        return f"{k}/{n} = {k / n:.0%} (95% CI {lo:.0%}-{hi:.0%})"

    out = ["", f"precision (intervals: {estimator}):"]
    dec = [r for r in rows if r[2] == "declining"]
    out.append(
        f"  declining calls that were documented failures (PPV): {frac(sum(r[0] == 'fails' for r in dec), len(dec))}"
    )
    # The base rate: of the cases with a documented outcome (`fails` or `works`; `partial`
    # is not a failure or a success), the share that were real failures. A `fails` case the
    # tool declined to judge still counts, because the base rate describes the cases, not the
    # tool. Precision is read against it: a flag right no more often than the base rate
    # carries no information. `clears` needs the interval's lower bound strictly above it.
    n_fails = sum(r[0] == "fails" for r in rows)
    n_documented = n_fails + sum(r[0] == "works" for r in rows)
    if n_documented:
        base = f"{n_fails} of {n_documented} = {n_fails / n_documented:.0%}"
    else:
        base = "0 of 0"
    if dec and n_documented:
        if estimator == "jeffreys":
            from assaywatch.interval import jeffreys_interval

            lower = jeffreys_interval(sum(r[0] == "fails" for r in dec), len(dec))[0]
        else:
            lower = wilson_interval(sum(r[0] == "fails" for r in dec), len(dec))[0]
        clears = lower > n_fails / n_documented
    else:
        clears = False
    verdict = f"the precision interval above {'clears' if clears else 'does not clear'} it"
    if not dec:
        verdict = "there are no declining calls, so it does not clear it"
    out.append(f"  base rate (documented cases that were failures): {base}; {verdict}")
    out.append(
        "    the base rate is itself estimated from the same rows and has its own uncertainty, "
        "which this comparison ignores"
    )
    fails = [r for r in rows if r[0] == "fails"]
    caught = [r for r in fails if r[3] == "agrees"]
    by_status = Counter(r[2] for r in caught)
    out.append(f"  documented failures caught: {frac(len(caught), len(fails))}")
    # BOTH denominators, because `undecided` is missing data and not a miss. The
    # tool declining to judge a case is a different event from judging it wrong,
    # and 3 of the 11 `fails` rows are declined; reporting only the first ratio
    # charges the tool for silence, reporting only the second hides how often it
    # is silent. docs/journal/2026-10-23-baseline.md prints both; this script printed one.
    decided = [r for r in fails if r[3] != "undecided"]
    if decided and len(decided) != len(fails):
        out.append(f"    among the cases it judged at all: {frac(len(caught), len(decided))}")
        out.append(f"    declined to judge: {len(fails) - len(decided)} of {len(fails)} `fails` cases")
    if caught:
        out.append("    credited to: " + ", ".join(f"{s} {n}" for s, n in by_status.most_common()))
        out.append(
            f"    caught by the drift flag itself (declining): {frac(by_status.get('declining', 0), len(fails))}"
        )
    mech = Counter((r[1] or "unrecorded") for r in fails)
    out.append("  failure cases by mechanism: " + ", ".join(f"{m} {n}" for m, n in sorted(mech.items())))
    # `partial` cases COUNT AS CATCHES AND ARE SCORED SEPARATELY. Decided 2026-10-27;
    # it was the third of the three decisions PR #3 asked for and the only one never
    # settled (docs/journal/2026-10-22-lineage-plan-salvage.md section 3). A `partial`
    # case is a paper reporting the assay covers some of its target's diversity and
    # not the rest; the tool naming that gap is a catch of a different KIND from
    # flagging a documented failure, so it gets its own line and never joins the
    # `fails` numerator above. Pooling them would let a coverage statement inflate the
    # drift headline, which is the paper's main figure.
    partials = [r for r in rows if r[0] == "partial"]
    if partials:
        named = [r for r in partials if r[3] == "agrees"]
        out.append(
            f"  partial gaps named (scored separately, never pooled with fails): {frac(len(named), len(partials))}"
        )
        if named:
            by_status_p = Counter(r[2] for r in named)
            out.append("    credited to: " + ", ".join(f"{s} {n}" for s, n in by_status_p.most_common()))
        weaker = sum(1 for r in partials if r[3] == "weaker")
        if weaker:
            out.append(f"    read as working (weaker, not a contradiction): {weaker} of {len(partials)}")
    works = [r for r in rows if r[0] == "works"]
    alarms = sum(1 for r in works if r[2] == "declining")
    out.append(f"  working assays called declining (false alarms): {frac(alarms, len(works))}")
    return out


#: Evaluable records a named lineage needs before its own share is worth scoring. Read from
#: `drift.min_records_for_coverage` where a config is given; this is the fallback for a
#: hand-built cfg in a test, and the same number drift.py uses to decide a lineage is
#: assessable at all.
SCOPE_MIN_RECORDS = 10


def scope_verdict(
    a,
    taxid: int,
    threshold: float,
    expect: str,
    min_records: int = SCOPE_MIN_RECORDS,
    taxonomy: Taxonomy | None = None,
) -> tuple[str | None, str]:
    """What the tool says about ONE named lineage of an assay, or None to use the pooled status.

    Why this exists (2026-10-30, `docs/journal/2026-10-30-design-grilled.md` Q7). A paper
    that reports a pan-family nest amplifying a divergent virus from a handful of positives
    is reporting on the lineage it tested. The pooled status is about every deposit for the
    family. Scoring the first against the second put four pan-family assays among held-out
    set 2's five false alarms. A case row may therefore name `scope_taxid`, and this answers
    the question that paper actually answered.

    Returns `(got, basis)`. `got` is `works`, `fails`, `undecided`, or None when the scope
    cannot be honoured, in which case `basis` says why and the caller uses the pooled
    verdict. There is no `partial` here: partial means "some of the diversity and not the
    rest", which is a statement about an assay across lineages and cannot be made about one.
    For the same reason a `partial` expectation ignores its scope.

    THE TEST IS THE SAME BINOMIAL `worst_lineage_verdict` USES AND WITHOUT ITS CORRECTION.
    That function asks "is ANY lineage of this assay failing", so it controls the family-wise
    error across every lineage it looked at. Here the lineage was named in advance, from the
    paper, before any share was computed. There is no family of tests, so
    no multiple-testing correction applies -- only the one test that was asked for.

    A SCOPE ABOVE THE RANK RECORDS ARE FILED AT IS SUMMED OVER ITS CLADE (2026-11-10), when
    `taxonomy` is given. GenBank files records at species or below, so a paper that reports
    testing a genus or a subfamily -- "gammaherpesviruses of two species", "all three were
    Mastadenovirus" -- names a taxid no lineage carries, and exact matching skipped every such
    row: 9 of the 14 drafted `scope_taxid` reads, measured on the 2026-11-01 calls. The clade's
    lineages are summed and tested as one, which is the population the paper's claim is about.
    An exact lineage still wins, because it is the narrower answer; a clade with no descendant
    among the lineages is still not honoured, rather than scored on an empty sum; and with no
    `taxonomy` the old exact-match behaviour stands unchanged. `assaywatch.taxonomy` is the
    same machinery `scope_taxids` uses, and its own docstring is why this is a fix rather than
    a loosening: "exact matching is the bug this module exists to fix".
    """
    if expect == "partial":
        return None, "scope ignored: a `partial` expectation is about several lineages, not one"
    stats = getattr(a, "lineage_stats", None)
    if not stats:
        return None, "no per-lineage statistics for this assay (no taxids, or the lineage extra is absent)"
    match = next((s for s in stats if s.taxid == taxid), None)
    if match is not None:
        where, n_detected, n_evaluable = f"lineage {taxid}", match.n_detected, match.n_evaluable
    else:
        # No lineage is filed at this taxid. Sum the ones filed beneath it, if we can tell.
        under = (
            [x for x in stats if x.taxid is not None and taxid in taxonomy.ancestors(x.taxid)]
            if taxonomy is not None
            else []
        )
        if not under:
            return None, f"no per-lineage statistics for taxid {taxid} among {len(stats)} lineages"
        where = f"clade {taxid} ({len(under)} lineages: {', '.join(str(x.taxid) for x in under)})"
        n_detected = sum(x.n_detected for x in under)
        n_evaluable = sum(x.n_evaluable for x in under)
    if n_evaluable < min_records:
        return (
            "undecided",
            f"{where}: {n_evaluable} evaluable records, fewer than {min_records}",
        )
    try:
        from scipy.stats import binom
    except ImportError:
        return None, "the per-lineage test needs scipy (the `lineage` extra); pooled verdict used"
    p = float(binom.cdf(n_detected, n_evaluable, threshold))
    below = p < 0.05
    basis = (
        f"{where}: {n_detected} of {n_evaluable} detected "
        f"({n_detected / n_evaluable:.1%}), binomial p = {p:.3g} against the {threshold:.0%} threshold"
    )
    return ("fails" if below else "works"), basis


def classify(status: str, expect: str, mechanism: str | None = None) -> tuple[str, str]:
    """(what the tool said, how that compares with the paper) for one case.

    `got` is `works`, `fails`, `partial` or `undecided`. The verdict is `undecided` when the
    tool declined to judge (that is not a disagreement, and counting it separately is what
    calibrates `min_records_for_drift`), `agrees` when it matches, `weaker` for a `works` /
    `partial` mismatch in EITHER direction (incomplete coverage is not a contradiction), and
    `DISAGREES` otherwise.

    `mechanism` is the case's: for a `fails` whose source documents a coverage gap
    (lineages the primers never matched), `low coverage` is the tool reporting that same gap
    and agrees. A drift-type `fails`, or one with no mechanism recorded, still needs `declining`.
    """
    got = (
        "works"
        if status in WORKS
        else "fails"
        if status in FAILS
        else "partial"
        if status in PARTIAL
        else "undecided"
    )
    if got == "undecided":
        return got, "undecided"
    if got == expect:
        return got, "agrees"
    if expect == "fails" and mechanism == "coverage" and got == "partial":
        return got, "agrees"
    if {got, expect} == {"works", "partial"}:
        return got, "weaker"
    return got, "DISAGREES"


@dataclass
class Evidence:
    """Everything a retrospective verdict reads, loaded once.

    The calls table is millions of rows and the metadata is every
    `*.meta.tsv.gz` under data/retrieved, and neither depends on the case being
    asked about. `--cases` used to reload and re-deduplicate both for each of the
    46 validation cases, so the dominant cost of a calibration run was parsing
    the same files 46 times. Held here instead, with the calls already
    deduplicated to the newest version of each accession and grouped by assay,
    so a case touches only its own assay's rows.
    """

    dates: dict[str, str]
    by_assay: dict[str, list[dict[str, Any]]]
    taxids: dict[str, int] | None = None
    taxa_cache: dict[int, str] | None = None
    resolvers: dict[str, list] | None = None  # sub-lineage chains, lineage.sublineage
    titles: dict[str, str] | None = None  # for the assays whose chain parses titles
    taxonomy: Taxonomy | None = None  # scope_taxids ancestry, drift.scope_taxonomy
    patent: set[str] | None = None  # patent-division accessions, drift.exclude_patent_records
    #: {assay_id: chemistry}, for drift.reduced_not_detected_for. Needs --registry;
    #: None means the switch cannot be applied, which is the same as it being empty
    #: under the shipped config.
    chemistry: dict[str, str] | None = None


#: A run directory's date, for `newest_run`. Anywhere in the name, not just the front.
_RUN_DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")


def newest_run(results: Path) -> Path:
    """The most recent run's calls table under `results/`, by DATE and not by name.

    `sorted(...)[-1]` was the rule until 2026-10-26, and it is wrong in a way
    that reads as right: `results/baseline-2026-10-22/` sorts AFTER
    `results/2026-10-25/`, because `b` > `2`. So a bare `--cases` run scored the
    frozen October baseline while saying "the newest run", and every candidate
    priced without an explicit `--calls` would have been measured against a
    table four days stale and under different scoring rules.

    Ranks by the date in the directory name, preferring the bare `YYYY-MM-DD`
    form over a suffixed one so `2026-10-25` beats `2026-10-25-experiment` and
    `baseline-2026-10-22`. A directory with no date in its name sorts last; it
    is still reachable with `--calls`.
    """
    runs = list(results.glob("*/calls.tsv.gz"))
    if not runs:
        raise SystemExit(f"no calls.tsv.gz under {results}/; run the pipeline first")

    def key(p: Path) -> tuple:
        name = p.parent.name
        m = _RUN_DATE.search(name)
        dated = (int(m[1]), int(m[2]), int(m[3])) if m else (0, 0, 0)
        return (dated, m is not None and name == m[0], name)

    return max(runs, key=key)


def load_evidence(
    calls_path: Path,
    retrieved: Path,
    cfg: dict | None = None,
    query_taxids: dict[str, int] | None = None,
    registry: Path | None = None,
) -> Evidence:
    """Read and deduplicate the calls table and the deposit dates, once.

    Deduplication is keyed on (assay, accession), so doing it before grouping by
    assay gives the same rows a per-assay pass would.

    When lineage config is present, also loads the taxid backfill sidecar and
    the taxa cache so per-lineage analysis runs during retrospective verdicts.
    """
    by_assay: dict[str, list[dict[str, Any]]] = defaultdict(list)
    rows = key_calls_by_accession(read_calls(calls_path), refseq_twins.beside(calls_path))
    apply_anchor_fdr(rows, cfg or {})  # the report-time relabel report.build applies; off unless configured
    for r in rows:
        by_assay[r["assay_id"]].append(r)

    taxids: dict[str, int] | None = None
    taxa_cache: dict[int, str] | None = None
    if cfg:
        lcfg = cfg.get("lineage", {})
        taxa_cache_path = lcfg.get("taxa_cache")
        if taxa_cache_path:
            taxa_cache = load_taxa_cache(taxa_cache_path)
            taxids = {}
            sidecar_path = retrieved / ".meta.taxid.backfill.tsv.gz"
            if sidecar_path.exists():
                with gzip.open(sidecar_path, "rt") as f:
                    next(f, None)  # skip header
                    for line in f:
                        acc, _, tx = line.rstrip("\n").partition("\t")
                        if tx.isdigit():
                            taxids[strip_version(acc)] = int(tx)
            # Also read taxids from archive metadata (new-style with taxid column)
            for meta_path in sorted(retrieved.rglob("*.meta.tsv.gz")):
                with gzip.open(meta_path, "rt") as f:
                    hdr = (f.readline() or "").rstrip("\n").split("\t")
                    if "taxid" not in hdr or "accession" not in hdr:
                        continue
                    ai, ti = hdr.index("accession"), hdr.index("taxid")
                    for line in f:
                        parts = line.rstrip("\n").split("\t")
                        if len(parts) > max(ai, ti) and parts[ti].isdigit():
                            taxids[strip_version(parts[ai])] = int(parts[ti])
            if not taxids:
                taxids = None

    resolvers = titles = None
    if taxids is not None and cfg.get("lineage", {}).get("sublineage"):
        lcfg = cfg["lineage"]
        # The cluster resolver's maps come from the archives (clustermaps.py) and need
        # the registry for the assays' primers; without a registry the resolver defers.
        maps: dict[str, dict[str, str]] = {}
        if registry is not None and cluster_assays(lcfg):
            from assaywatch import registry as registry_mod

            assay_objs = {a.id: a for a in (registry_mod.load_one(p) for p in registry_mod.files(registry))}
            maps, _ = cluster_maps(
                lcfg, assay_objs, [r for rs in by_assay.values() for r in rs], retrieved, cfg
            )
        resolvers = sublineage_resolvers(lcfg, query_taxids or {}, cluster_maps=maps)
        wanted = title_assays(lcfg)
        titles = read_titles(retrieved, {r["record_id"] for a in wanted for r in by_assay.get(a, [])})

    taxonomy = taxonomy_from_config(cfg, retrieved) if cfg else None
    if taxonomy is not None and taxids is not None:
        # Every status rests on the tree placing every called taxid (#94), as in the report.
        check_placed(
            called_taxids((r for rs in by_assay.values() for r in rs), taxids),
            taxonomy,
            cache=Path(cfg["drift"]["scope_taxonomy"]),
            retrieved=retrieved,
        )
    if taxa_cache is not None:
        taxa_cache = name_lineages_from_taxonomy(taxa_cache, taxonomy)
    patent = None
    if cfg and (cfg.get("drift") or {}).get("exclude_patent_records"):
        patent = read_patent_accessions(retrieved, {r["record_id"] for rs in by_assay.values() for r in rs})
    chemistry = None
    if registry is not None:
        from assaywatch import registry as registry_mod

        chemistry = {a.id: str(a.chemistry) for a in map(registry_mod.load_one, registry_mod.files(registry))}
    return Evidence(
        read_dates(retrieved),
        dict(by_assay),
        taxids,
        taxa_cache,
        resolvers,
        titles,
        taxonomy,
        patent,
        chemistry,
    )


def status_from_evidence(
    evidence: Evidence,
    cfg: dict,
    as_of: date,
    assays: set[str] | None = None,
    scope_map: dict[str, set[int]] | None = None,
    exclude_map: dict[str, set[int]] | None = None,
):
    """{assay_id: AssayDrift} as the report would have computed it on `as_of`."""
    cutoff = as_of.isoformat()
    wanted = (
        evidence.by_assay
        if assays is None
        else {a: evidence.by_assay[a] for a in assays if a in evidence.by_assay}
    )
    rows = [r for rs in wanted.values() for r in rs if evidence.dates.get(r["record_id"], "9999") < cutoff]
    return assess(
        rows,
        evidence.dates,
        cfg,
        today=as_of,
        taxids=evidence.taxids,
        taxa_cache=evidence.taxa_cache,
        scope_map=scope_map,
        exclude_map=exclude_map,
        resolvers=evidence.resolvers,
        titles=evidence.titles,
        taxonomy=evidence.taxonomy,
        patent=evidence.patent,
        # Empty under the shipped config; needs --registry to be applicable at all.
        reduced_not_detected=reduced_not_detected_ids(evidence.chemistry or {}, cfg),
    ), len(rows)


def status_as_of(
    calls_path: Path,
    retrieved: Path,
    cfg: dict,
    as_of: date,
    assays: set[str] | None = None,
    scope_map: dict[str, set[int]] | None = None,
    exclude_map: dict[str, set[int]] | None = None,
    query_taxids: dict[str, int] | None = None,
    registry: Path | None = None,
):
    """{assay_id: AssayDrift} as the report would have computed it on `as_of`.

    Loads the evidence each call, so it is right for one question. Anything
    asking several should call `load_evidence` once and `status_from_evidence`
    per question, which is what `--cases` does.

    It applies no rename map: rows under a pre-rename id do not meet the registry's
    chemistry, scope or exclusivity entries for the id they were renamed to, nor the
    config's `lineage.sublineage` entry for it. `main` bridges those itself before scoring.
    """
    return status_from_evidence(
        load_evidence(calls_path, retrieved, cfg, query_taxids, registry),
        cfg,
        as_of,
        assays,
        scope_map,
        exclude_map,
    )


def _query_taxids(registry: Path) -> dict[str, int]:
    """assay_id -> target.taxid, which a `subtaxid` resolver defers at."""
    from assaywatch import registry as registry_mod

    return {a.id: a.target.taxid for a in map(registry_mod.load_one, registry_mod.files(registry))}


def _build_scope_map(registry: Path) -> tuple[dict[str, set[int]] | None, dict[str, set[int]] | None]:
    """(scope map, exclusion map) from registry YAMLs, the same two report.py builds.

    The second is `target.exclusivity_taxids`: taxa a paper claims its assay does NOT
    amplify, out of the denominator whether or not the entry declares `scope_taxids`.
    Tier-2 has to apply the same rule as the report or a retrospective verdict is
    computed on a different denominator from the one that ships.
    """
    from assaywatch import registry as registry_mod

    scope_map: dict[str, set[int]] | None = None
    exclude_map: dict[str, set[int]] | None = None
    for path in registry_mod.files(registry):
        a = registry_mod.load_one(path)
        if a.target.scope_taxids:
            if scope_map is None:
                scope_map = {}
            scope_map[a.id] = set(a.target.scope_taxids)
        if a.target.exclusivity_taxids:
            if exclude_map is None:
                exclude_map = {}
            exclude_map[a.id] = set(a.target.exclusivity_taxids)
    return scope_map, exclude_map


def rename_map(path: Path) -> tuple[dict[str, str], set[str]]:
    """({old id: new id} for RENAME, {old id} for REMOVE) from local/rename-mapping.tsv."""
    renamed: dict[str, str] = {}
    removed: set[str] = set()
    if not path.exists():
        return renamed, removed
    with path.open() as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            if row["action"] == "RENAME" and row["new_id"]:
                renamed[row["old_id"]] = row["new_id"]
            elif row["action"] == "REMOVE":
                removed.add(row["old_id"])
    return renamed, removed


def id_aliases(renamed: dict[str, str]) -> dict[str, set[str]]:
    """Every assay id mapped to the ids that may stand for the same assay.

    Both directions on purpose. A case in docs/validation-cases.tsv may name
    either the old id or the new one, and a calls table may hold either
    depending on whether it predates the rename, so neither side can be assumed
    canonical.
    """
    out: dict[str, set[str]] = {}
    for old, new in renamed.items():
        for k in (old, new):
            out.setdefault(k, set()).update({old, new})
    return out


def _bridge_renamed(
    keyed: dict[str, _V] | None, renamed: dict[str, str], current: set[str]
) -> dict[str, _V] | None:
    """`keyed` with each pre-rename id also given the entry of the id it was renamed to.

    The maps built from the registry (chemistry, scope, exclusivity, query taxid) are keyed
    by current ids. A calls table from before a rename holds its rows under the old id,
    so without this a lookup by row id misses: on the 2026-10-31 calls the rule that a
    `reduced` probe call is not a detection was skipped for an assay whose case had been
    bridged to its old-id rows, and its `reduced` calls counted as detections.

    Forward only, old id to new, following a chain of renames to the first id that is a
    current registry id. An old id that is itself a current id (`current`, the registry's
    ids) keeps whatever the registry says about it, including nothing: a scope or
    exclusivity map has no key for an assay that declares none, and that absence is the
    assay's own entry, not a gap to fill. With no rename rows `keyed` is returned as is.
    """
    if not keyed or not renamed:
        return keyed
    out = dict(keyed)
    for old in renamed:
        if old in current:
            continue
        seen, new = {old}, renamed[old]
        while new not in current and new in renamed and new not in seen:
            seen.add(new)
            new = renamed[new]
        if new in keyed:
            out[old] = keyed[new]
    return out


def _bridge_sublineage(cfg: dict, renamed: dict[str, str], current: set[str]) -> dict:
    """`cfg` with each pre-rename id also given the `lineage.sublineage` entry of the id it was renamed to.

    The sublineage resolvers, and the choice of assays whose records' titles are read, come
    from the ids under `lineage.sublineage`. A current config keys an entry by the new id, so
    without this the rows a calls table from before the rename holds under the old id get no
    chain and are grouped by taxid, with no message.

    The same walk and guard as `_bridge_renamed`: an old id that is a current id gets
    nothing. An entry the config already holds under the old id is kept, which is how
    a run's own effective config, keyed by the ids that run used, reads as it did.

    The copy under the old id leaves `cluster` out of its chain. A cluster map is built
    from the rows under the entry's own id and that id's registry entry, so for the old id
    it would be empty, a resolver with an empty map defers on every record, and building it
    would warn that the old id has no registry taxid. Dropping it resolves the same way with
    no warning. A chain of `cluster` alone is not copied, because an emptied chain means
    `subtaxid` to `build_resolvers`; old-id rows of such an assay keep taxid grouping.
    With nothing to add, `cfg` is returned as is.
    """
    lcfg = cfg.get("lineage") or {}
    entries = lcfg.get("sublineage") or {}
    copies = {}
    for aid, e in entries.items():
        chain = (e or {}).get("chain") or []
        if "cluster" not in chain:
            copies[aid] = e
        elif any(step != "cluster" for step in chain):
            kept = {k: v for k, v in e.items() if k != "cluster"}
            copies[aid] = {**kept, "chain": [step for step in chain if step != "cluster"]}
    bridged = _bridge_renamed(copies, renamed, current) or {}
    added = {k: v for k, v in bridged.items() if k not in entries}
    if not added:
        return cfg
    return {**cfg, "lineage": {**lcfg, "sublineage": {**entries, **added}}}


def _pending_ids(registry: Path) -> set[str]:
    """The ids of the pending entries, in the `pending/` folder beside `registry`; empty if none.

    Each entry's own `id` is read with a plain YAML load, falling back to the file name
    when the file has no `id` or does not parse. It is not read through `registry.load_one`,
    because an entry in `pending/` is not yet fit to be live and a schema fault in one
    must not stop a retrospective run.
    """
    import yaml

    from assaywatch import registry as registry_mod

    folder = registry.parent / "pending"
    if not folder.is_dir():
        return set()
    ids = set()
    for path in registry_mod.files(folder):
        try:
            entry = yaml.safe_load(path.read_text()) or {}
        except yaml.YAMLError:
            entry = {}
        ids.add(str(entry.get("id") or path.stem) if isinstance(entry, dict) else path.stem)
    return ids


def resolve_assay_id(
    assay_id: str, present: set[str], aliases: dict[str, set[str]], removed: set[str]
) -> tuple[str | None, str | None]:
    """(the id this assay's rows are under in the calls table, why that differs).

    A case whose id matches nothing used to read `no data` and be counted as
    "the tool declined to judge", which is indistinguishable from an assay that
    genuinely has no records. On the 2026-10-17 calls that silently swallowed 13
    of the 49 cases, 4 of them `fails` cases, because the assay-ID renames had
    landed in the registry and in docs/validation-cases.tsv but not in that
    archive. Every tier-2 figure measured on it was wrong as a result.
    """
    if assay_id in present:
        return assay_id, None
    for alt in sorted(aliases.get(assay_id, set()) - {assay_id}):
        if alt in present:
            return alt, f"renamed; rows are under {alt}"
    if assay_id in removed or any(a in removed for a in aliases.get(assay_id, set())):
        return None, "removed from the registry"
    return None, "absent from the calls table"


def main(argv: list[str] | None = None) -> int:
    """Run the script; a called taxid the taxonomy cannot place stops it with exit 3, as the
    report does (#94)."""
    try:
        return _main(argv)
    except UnplacedTaxids as stop:
        print(stop.message("retrospective"), file=sys.stderr, end="")
        return 3


def _main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--calls", type=Path, default=None, help="calls.tsv.gz (default: the newest run)")
    ap.add_argument("--retrieved", type=Path, default=ROOT / "data" / "retrieved")
    ap.add_argument("--registry", type=Path, default=ROOT / "registry", help="registry dir for scope_taxids")
    ap.add_argument("--config", type=Path, default=None)
    ap.add_argument("--as-of", type=date.fromisoformat, default=None)
    ap.add_argument("--assay", action="append", help="limit to these assay ids; repeatable")
    ap.add_argument("--cases", type=Path, default=None, help="TSV of expected verdicts")
    ap.add_argument(
        "--intervals",
        choices=("jeffreys", "wilson"),
        default="jeffreys",
        help="estimator for the precision intervals; jeffreys needs scipy and falls back to wilson",
    )
    ap.add_argument(
        "--renames",
        type=Path,
        default=ROOT / "local" / "rename-mapping.tsv",
        help="assay-ID rename mapping, so a case and the registry's rules still reach a calls table from before a rename",
    )
    args = ap.parse_args(argv)

    calls = args.calls or newest_run(ROOT / "results")
    if args.calls is None:
        print(f"scoring {calls.parent.name}/{calls.name}", file=sys.stderr)
    cfg = load_config(args.config)
    registry = args.registry if args.registry.is_dir() else None
    scope_map, exclude_map = _build_scope_map(registry) if registry else (None, None)
    query_taxids = _query_taxids(registry) if registry else None
    # A calls table from before a rename holds rows under the old id, and every map built
    # from the registry (these three, and the chemistry map `load_evidence` builds) is keyed
    # by the current one. Bridged here, where the rename map is known, so the rules those
    # maps carry reach the old-id rows. `current` is every registry id: `_query_taxids` keys
    # each entry, whether or not it declares a taxid.
    renamed, removed = rename_map(args.renames)
    current = set(query_taxids or {})
    scope_map = _bridge_renamed(scope_map, renamed, current)
    exclude_map = _bridge_renamed(exclude_map, renamed, current)
    query_taxids = _bridge_renamed(query_taxids, renamed, current)
    # The config's sublineage entries are keyed by assay id too. Bridged for `load_evidence`,
    # which builds the resolver chains from them and reads titles for the assays whose chain
    # names `title`.
    evidence_cfg = _bridge_sublineage(cfg, renamed, current)

    def evidence_for_calls() -> Evidence:
        evidence = load_evidence(calls, args.retrieved, evidence_cfg, query_taxids, registry)
        return replace(evidence, chemistry=_bridge_renamed(evidence.chemistry, renamed, current))

    if not args.cases:
        if not args.as_of:
            ap.error("give --as-of, or --cases")
        drifts, n = status_from_evidence(
            evidence_for_calls(),  # one question, so one load
            cfg,
            args.as_of,
            set(args.assay) if args.assay else None,
            scope_map=scope_map,
            exclude_map=exclude_map,
        )
        print(f"{calls}, as of {args.as_of} ({n} records deposited before then)\n")
        for aid, a in sorted(drifts.items()):
            frac = "-" if a.recent_fraction is None else f"{a.recent_fraction:.1%}"
            print(f"{a.status:<18} {frac:>7} of {a.recent_evaluable:<6} recent  {aid}")
            print(f"{'':18} {a.note}")
        return 0

    # Comment lines carry each case's provenance; strip them before the header is read.
    body = [ln for ln in args.cases.read_text().splitlines() if ln.strip() and not ln.startswith("#")]
    cases = list(csv.DictReader(body, delimiter="\t"))
    evidence = evidence_for_calls()  # once, not once per case

    # Resolve every case id BEFORE scoring any of them, and refuse to report a
    # confusion matrix that silently omits cases. An id matching nothing is a
    # bookkeeping fault, not evidence about an assay, so it must not reach the
    # tally as `undecided`. The one exception is a pending entry: it is never
    # screened, so a table made after it moved to `pending/` has no rows for it, and that
    # is expected rather than a fault. Like a removed case it is printed, listed in the
    # summary line, and left out of the precision figures.
    present = set(evidence.by_assay)
    aliases = id_aliases(renamed)
    resolved: dict[int, tuple[str | None, str | None]] = {}
    absent: list[str] = []
    pending: set[str] | None = None  # read only when some case is absent
    for i, c in enumerate(cases):
        rid, why = resolve_assay_id(c["assay_id"], present, aliases, removed)
        if rid is None and why == "absent from the calls table" and pending is None:
            pending = _pending_ids(args.registry)
        if rid is None and why == "absent from the calls table" and c["assay_id"] in (pending or set()):
            why = "pending"
        resolved[i] = (rid, why)
        if rid is None and why == "absent from the calls table":
            absent.append(c["assay_id"])
    if absent:
        raise SystemExit(
            f"{len(absent)} validation case(s) name an assay with no rows in {calls} and no "
            "rename that reaches one:\n  "
            + "\n  ".join(sorted(set(absent)))
            + "\nFix the id in the cases file, add it to local/rename-mapping.tsv, or screen "
            "the assay. Scoring these as `no data` would hide them inside the undecided count."
        )
    bridged = {
        c["assay_id"]: resolved[i][0] for i, c in enumerate(cases) if resolved[i][1] and resolved[i][0]
    }
    if bridged:
        print(
            f"{len(bridged)} case(s) matched through local/rename-mapping.tsv, so {calls} predates a rename:",
            file=sys.stderr,
        )
        for aid, rid in sorted(bridged.items()):
            print(f"  {aid} -> {rid}", file=sys.stderr)
    held = sorted({c["assay_id"] for i, c in enumerate(cases) if resolved[i][1] == "pending"})
    if held:
        print(
            f"{len(held)} case(s) name a pending entry with no rows in {calls}, left out of the precision figures:",
            file=sys.stderr,
        )
        for aid in held:
            print(f"  {aid}", file=sys.stderr)

    tally: Counter = Counter()
    scored: list[tuple[str, str, str, str]] = []
    # Rows scored on a named lineage rather than the pooled status, and the reason a scope
    # that was given could not be honoured. Printed after the matrix: a reader must be able
    # to see which rows were asked a different question.
    scoped: list[str] = []
    scope_skipped: list[str] = []
    scope_min = int((cfg.get("drift") or {}).get("min_records_for_coverage", SCOPE_MIN_RECORDS))
    print(f"{'assay':<52} {'as of':<11} {'expect':<7} {'status':<18} verdict")
    for i, c in enumerate(cases):
        as_of = date.fromisoformat(c["as_of"])
        rid, why = resolved[i]
        if rid is None:  # removed, or pending with no rows: not judgeable, and not `undecided`
            outcome = "pending" if why == "pending" else "removed"
            tally[(c["expect"], outcome)] += 1
            print(f"{c['assay_id'][:52]:<52} {c['as_of']:<11} {c['expect']:<7} {'-':<18} {outcome}")
            continue
        drifts, _ = status_from_evidence(
            evidence, cfg, as_of, {rid}, scope_map=scope_map, exclude_map=exclude_map
        )
        a = drifts.get(rid)
        status = a.status if a else "no data"
        shown = status
        scope = (c.get("scope_taxid") or "").strip()
        got_scoped = None
        if scope and a is not None:
            got_scoped, basis = scope_verdict(
                a, int(scope), a.threshold, c["expect"], scope_min, taxonomy=evidence.taxonomy
            )
            (scoped if got_scoped else scope_skipped).append(f"  {c['assay_id']} @ {c['as_of']}: {basis}")
        if got_scoped == "undecided":
            verdict = "undecided"
            shown = f"{status} [lineage n/a]"
        elif got_scoped:
            # The named lineage answers the paper's question, so it is what is classified.
            # `classify` reads a STATUS, so the lineage answer is given to it as the status
            # the tool would carry for that lineage alone.
            lineage_status = "declining" if got_scoped == "fails" else "stable"
            _, verdict = classify(lineage_status, c["expect"], c.get("mechanism") or None)
            shown = f"{status} [lineage {got_scoped}]"
        else:
            _, verdict = classify(status, c["expect"], c.get("mechanism") or None)
        tally[(c["expect"], verdict)] += 1
        scored.append((c["expect"], c.get("mechanism") or "", status, verdict))
        print(f"{c['assay_id'][:52]:<52} {c['as_of']:<11} {c['expect']:<7} {shown:<18} {verdict}")
    print("\nsummary:", ", ".join(f"{e}/{v}: {n}" for (e, v), n in sorted(tally.items())))
    if scoped:
        print(f"\n{len(scoped)} row(s) scored on a NAMED LINEAGE rather than the pooled status:")
        print("\n".join(scoped))
    if scope_skipped:
        print(f"\n{len(scope_skipped)} row(s) name a scope that could not be honoured (pooled status used):")
        print("\n".join(scope_skipped))
    print("\n".join(precision_lines(scored, args.intervals)))
    undecided = sum(n for (_, v), n in tally.items() if v == "undecided")
    if undecided:
        print(f"{undecided} case(s) the tool declined to judge (insufficient data): that is what calibrating")
        print("min_records_for_drift against recent_window_months is for.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
