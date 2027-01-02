"""Build one run's lineage composition from the calls table and the archives.

SPLIT FROM `composition.py` (2026-11-03, ROADMAP composition step 13). The model, the
statistics and the two file formats live there, because every consumer reads them:
`lineage_report`, and later the report and the website. This module is the PRODUCER, and
it is the only part that needs the verdict path -- `report.assessment_inputs`,
`report.load_calls_as_reported` -- so that import stays out of the consumers' closure.

The reason is mechanical and measured: `triggers.import_closure` walks a module's whole
AST, function-local imports included, so a single `from assaywatch.report import ...`
anywhere in `composition.py` put `report.py` into the `lineage_analysis` rule's
signature, and `pytest -m slow` caught it -- every edit to `report.py` would have reread
2.7M rows of calls for a document that does not depend on it. The same seam
`clustermaps.py` sits on, for the same reason.
"""

from __future__ import annotations

import dataclasses
import gzip
import json
import os
import re
import sys
import warnings
import zlib
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any

from assaywatch.accession import strip_version
from assaywatch.composition import (
    DIVERGED,
    AssayComposition,
    Cell,
    CompositionRun,
    Options,
    cells_from,
    describe_clusters,
    label_records,
    lineage_narrative,
    observed_series,
    pool_small_clusters,
    resolve_species,
    same_mix_series,
    species_years,
    split_change,
)
from assaywatch.drift import GraphRecord
from assaywatch.metadata import read_column
from assaywatch.subcluster import OTHER, UNPLACED, available_flank, flanked_region, window_shape
from assaywatch.taxonomy import Taxonomy, UnplacedTaxids

_Placement = tuple[tuple[int, int], list[tuple[int, int]]]


class _Window(str):
    """A stretch of one record cut around its amplicon, carrying the placement made on the
    WHOLE record, in this stretch's coordinates.

    `pair_spans` weighs a pair's chance E-value by the length and composition of the record
    it is given, so placing on the cut stretch could accept other amplicons. `_archive`
    therefore places once, on the whole record, and `_place_window` hands that placement
    back. The text is still a `str`, so `build_assay` and its signature are unchanged."""

    placement: _Placement


def _place_window(
    seq: str, assay: Any, cfg: Mapping[str, Any], search: Mapping[str, Any]
) -> tuple[tuple[int, int], list[tuple[int, int]]] | None:
    """Where one record's amplicon sits and which stretches are oligo sites, or None when
    this record can carry no product.

    A `_Window` returns the placement it carries (made on the whole record, see `_Window`).
    Any other string is placed here, RECOMPUTED from the sequence, not read from the run's
    tables (2026-11-03, a change to the interface the plan approved). Three things were
    tried: `calls.read_calls` drops the
    amplicon and site columns on purpose, because carrying every column of a 2.7M-row
    table as dicts took 3.6 GB; the per-assay screens under `results/screened/` do hold
    them, but they are a cache keyed by archive and their `assay_id` column goes stale --
    on 2026-11-03 every screen on this machine still carried the ids renamed away on
    2026-11-02, so matching on it found nothing at all. `match.pair_spans` and
    `match.find_sites` need neither, and cost 0.2 ms per record (100 Chlamydia records,
    measured), which is 12 seconds for the largest archive in the registry.

    The search runs at `clustermaps.search_params`, the widest any chemistry may use, so
    composition and the Mode C resolver look for sites identically. Of the candidate
    amplicons the one nearest the assay's own `amplicon_bp` is cut around -- the screen's
    winning pair is not recorded here -- and EVERY candidate site of every oligo is
    masked, which errs toward masking too much: a window must not be defined by sequence
    the assay measures.
    """
    if isinstance(seq, _Window):
        return seq.placement
    from assaywatch.match import find_sites, pair_spans

    pairs = [(assay.oligos.forward.matching_seq, assay.oligos.reverse.matching_seq)]
    spans = pair_spans(seq, pairs, cfg, **search)
    if not spans:
        return None
    want = assay.amplicon_bp
    span = min(spans, key=lambda s: (abs((s[1] - s[0]) - want) if want else 0, s[0]))
    oligos = [assay.oligos.forward, assay.oligos.reverse, assay.oligos.probe]
    sites = [
        (site.start, site.end)
        for oligo in oligos
        if oligo is not None
        for site in find_sites(oligo.matching_seq, seq, int(search["max_mm"]))
    ]
    return span, sites


def relabel(cells: Sequence[Cell], keep: set[int]) -> list[Cell]:
    """Pool every cluster outside `keep` into `OTHER`, keeping years and counts."""
    totals: dict[tuple[int, int], list[int]] = defaultdict(lambda: [0, 0, 0])
    for c in cells:
        cell = totals[(c.year, c.cluster if c.cluster in keep else OTHER)]
        cell[0] += c.records
        cell[1] += c.detected
        cell[2] += c.recent
    return [Cell(y, k, n, d, rec) for (y, k), (n, d, rec) in sorted(totals.items())]


def build_assay(
    assay: Any,
    records: Sequence[GraphRecord],
    cfg: Mapping[str, Any],
    coverage: Mapping[str, Mapping[int, int]] | None,
    sequences: Mapping[str, str],
    titles: Mapping[str, str],
    taxonomy: Taxonomy | None,
    opts: Options,
    *,
    collected: Mapping[str, int] | None = None,
    reference_of: Callable[[str], str | None] | None = None,
) -> AssayComposition:
    """One assay's composition, from the very records its graph is built from.

    The window is placed per record by `_place_window`, which says why it recomputes;
    `sequences` and `titles` come from the archive, keyed by unversioned accession. A
    record whose sequence is missing, or which can carry no product, is still COUNTED --
    it is in the graph -- and lands in `unplaced`: leaving it out would break the
    invariant that each year's cells sum to that year's evaluable records, and that
    invariant is the point (finding 4).
    """
    from assaywatch.clustermaps import search_params

    search = search_params(cfg)
    spans = []
    for r in records:
        if not r.evaluable or r.diverged:
            continue
        seq = sequences.get(strip_version(r.record_id))
        placed = _place_window(seq, assay, cfg, search) if seq is not None else None
        if placed is not None:
            spans.append((r, seq, *placed))

    shape = window_shape(
        [
            available_flank(seq, amp, stop_n_run=opts.stop_n_run, limit=2 * opts.flank_bp)
            for _, seq, amp, _ in spans
        ],
        flank_bp=opts.flank_bp,
        quantile=opts.shape_quantile,
    )
    regions = [
        flanked_region(
            r.record_id,
            seq,
            amp,
            sites,
            left_bp=shape[0],
            right_bp=shape[1],
            mask_buffer_bp=opts.mask_buffer_bp,
            stop_n_run=opts.stop_n_run,
        )
        for r, seq, amp, sites in spans
    ]
    labels, cut = label_records(regions, [r.year for r, *_ in spans], opts)

    # Pool once, over every year, then apply that one decision to each period, so a
    # cluster cannot be drawn in the panel and pooled away in the split beside it.
    cells = cells_from(records, labels)
    drawn = pool_small_clusters(cells, show=opts.show_clusters)
    keep = {c.cluster for c in drawn}
    recent = relabel(cells_from([r for r in records if r.recent], labels), keep)
    baseline = relabel(cells_from([r for r in records if not r.recent], labels), keep)

    titles_by_record = {r.record_id: titles.get(strip_version(r.record_id), "") for r in records}
    species = {
        rid: resolve_species(r.taxid, titles_by_record[rid], taxonomy)
        for r in records
        if (rid := r.record_id)
    }
    placed_labels = {
        r.record_id: (DIVERGED if r.diverged else labels.get(r.record_id, UNPLACED))
        for r in records
        if r.evaluable
    }
    clusters = describe_clusters(
        drawn,
        {rid: (lab if lab in keep else OTHER) for rid, lab in placed_labels.items()},
        species,
        titles_by_record,
        {r.record_id: r.year for r in records},
        assay.citation.design_year,
        opts,
    )
    evaluable = sum(1 for r in records if r.evaluable)
    unplaced = sum(c.records for c in drawn if c.cluster == UNPLACED)
    diverged = sum(c.records for c in drawn if c.cluster == DIVERGED)
    notes = []
    if not labels and evaluable:
        notes.append("too few windows to cluster: every record is unplaced")
    if unplaced:
        notes.append(f"{unplaced} of {evaluable} records unplaced ({unplaced / evaluable:.0%})")
    if diverged:
        notes.append(f"{diverged} of {evaluable} diverged, with no site to cluster on")
    comp = AssayComposition(
        assay_id=assay.id,
        cut=cut,
        left_bp=shape[0],
        right_bp=shape[1],
        clusters=clusters,
        cells=tuple(drawn),
        observed=observed_series(drawn),
        same_mix=same_mix_series(drawn, min_covered=opts.same_mix_min_covered),
        split=split_change(baseline, recent, n_boot=opts.n_boot, seed=opts.boot_seed),
        coverage={k: dict(v) for k, v in (coverage or {}).items()},
        species=tuple(
            species_years(
                [(r.taxid, r.year, titles_by_record[r.record_id]) for r in records if r.evaluable],
                taxonomy if taxonomy is not None else Taxonomy({}, {}),
                design_year=assay.citation.design_year,
            )
        ),
        note="; ".join(notes),
    )
    spikes = lineage_narrative(
        comp,
        records,
        titles=titles_by_record,
        collected=collected or {},
        reference_of=reference_of or (lambda _: None),
        opts=opts,
    )
    return dataclasses.replace(comp, spikes=tuple(spikes))


_FIELD = re.compile(r"^  (TITLE|JOURNAL)\s+(.*)$")


def first_reference(flatfile: str) -> str | None:
    """A GenBank flatfile's first REFERENCE that names a study, as "title. journal", or None.

    A "Direct Submission" names no study: its JOURNAL line is the submitter's postal
    address, which this page has no business printing. So it reads as absent, as does a
    record with no REFERENCE at all.

    EVERY REFERENCE BLOCK IS READ, not just the first (fixed 2026-11-10, review finding 7).
    Stopping at the second block made a record whose REFERENCE 1 is a Direct Submission and
    whose REFERENCE 2 is the real paper read as naming nothing, and the spike sentence then
    dropped its "from <study>" clause in exactly the case the clause exists for -- a batch
    deposited by one group alongside its publication.
    """

    def named(fields: dict[str, list[str]]) -> str | None:
        title = " ".join(fields.get("TITLE", []))
        journal = " ".join(fields.get("JOURNAL", []))
        if not title or title.lower() == "direct submission":
            return None
        return f"{title}. {journal}" if journal else title

    fields: dict[str, list[str]] = {}
    current = None
    inside = False
    for line in flatfile.splitlines():
        if line.startswith("REFERENCE"):
            if inside and (got := named(fields)):
                return got
            fields, current, inside = {}, None, True
        elif inside and line[:1].strip():
            break
        elif inside:
            m = _FIELD.match(line)
            if m:
                current = m.group(1)
                fields[current] = [m.group(2).strip()]
            elif line.startswith(" " * 12) and current:
                fields[current].append(line.strip())
            else:
                current = None
    return named(fields)


def reference_lookup(
    transport: Callable[[str, dict[str, Any]], str] | None, cache: Path, *, max_failures: int
) -> Callable[[str], str | None]:
    """`reference_of` for `lineage_narrative`: one record's first REFERENCE, cached.

    Gzipped JSON like `.year-counts.json.gz`, accession -> text, with "" for a record read
    and found to name no study: that is an answer. A failure is not, so it stays uncached
    and reads as absent, and after `max_failures` in a row this stops asking, as
    `retrieve.AskLimit` does for the counts. `transport=None` is offline: the cache only.
    One base is asked for, since the references come with any slice and a whole assembly's
    flatfile is megabytes.

    The returned callable carries `.misses`, the accessions it was asked for and could not
    answer. Offline that is every cache miss, and it is the whole point: a frozen run reads
    the cache only (maintainer's decision, 2026-11-10), so the one risk of that choice is a
    spike silently losing its study clause. `.misses` turns it into something step 14 can
    read and act on.
    """
    from assaywatch.retrieve import AskLimit

    store: dict[str, str] = {}
    if cache.exists():
        try:
            with gzip.open(cache, "rt") as fh:
                store = {str(k): str(v) for k, v in json.load(fh).items()}
        except (OSError, EOFError, zlib.error, ValueError):
            store = {}  # A corrupt cache is a cold cache.
    limit = AskLimit(max_failures)

    misses: set[str] = set()

    def look(accession: str) -> str | None:
        if accession in store:
            return store[accession] or None
        if transport is None or limit.tripped:
            misses.add(accession)
            return None
        try:
            text = transport(
                "efetch",
                {
                    "db": "nuccore",
                    "id": accession,
                    "rettype": "gb",
                    "retmode": "text",
                    "seq_start": 1,
                    "seq_stop": 1,
                },
            )
        except Exception as exc:  # noqa: BLE001 - any transport failure is "could not ask"
            limit.failed(exc)
            return None
        limit.consecutive = 0
        store[accession] = first_reference(text) or ""
        cache.parent.mkdir(parents=True, exist_ok=True)
        # Whole or not at all: a process killed mid-write must not leave a truncated cache.
        partial = cache.with_name(cache.name + f".{os.getpid()}.tmp")
        with gzip.open(partial, "wt") as fh:
            json.dump(store, fh, sort_keys=True)
        os.replace(partial, cache)
        return store[accession] or None

    look.misses = misses  # type: ignore[attr-defined]
    return look


def _cut_window(seq: str, placed: _Placement, margin: int, buffer_bp: int) -> str:
    """`seq` cut `margin` either side of the amplicon, with `placed` moved into the cut's
    coordinates. Sites that cannot touch the cut, buffer included, are dropped."""
    (start, end), sites = placed
    lo, hi = max(0, start - margin), min(len(seq), end + margin)
    window = _Window(seq[lo:hi])
    window.placement = (
        (start - lo, end - lo),
        [(a - lo, b - lo) for a, b in sites if b - lo + buffer_bp > 0 and a - lo - buffer_bp < hi - lo],
    )
    return window


def _archive(
    retrieved: Path,
    assay: Any,
    wanted: set[str],
    *,
    cfg: Mapping[str, Any] | None = None,
    opts: Options | None = None,
    place: set[str] | None = None,
) -> tuple[dict[str, str], dict[str, str]]:
    """The sequences and titles of one assay's retrieval group, keyed by unversioned
    accession, for the records in `wanted`. A window archive holds only the stretches
    around the sites, which is what the mask removes, so it is skipped with a warning --
    the same rule `clustermaps` applies, for the same reason.

    With `cfg` and `opts`, each record is placed here, while it is in hand, and only
    `2 * flank_bp` either side of its amplicon is kept (`_Window`): `build_assay` reads no
    further (`available_flank` is limited to `2 * flank_bp`, `flanked_region` to the
    shape, at most that). Whole, the 19 largest assays held 2.9 to 3.5 GB of sequence at
    once (#116). A record that carries no product is not kept; `build_assay` counts a
    missing sequence as unplaced, the same as a record with no product.

    `place` narrows which of `wanted` are placed and kept (default all of them): `build_assay`
    places only evaluable, undiverged rows, and placing the rest on whole records is the
    cost #116 is about. Titles still come from every record in `wanted`. `cfg` and `opts`
    go together or not at all."""
    if (cfg is None) != (opts is None):
        raise ValueError("_archive: give both cfg and opts, or neither")
    from assaywatch.clustermaps import search_params
    from assaywatch.fasta import read_fasta
    from assaywatch.groups import group_slug

    seqs: dict[str, str] = {}
    titles: dict[str, str] = {}
    if assay.target.taxid is None:
        return seqs, titles
    search = search_params(cfg) if cfg is not None else None
    seen: set[str] = set()
    taxon = retrieved / str(assay.target.taxid)
    # `asm` is the genomes `assemblies.taxa` adds, cut to the loci with `windows.buffer_bp`
    # of flank. They are real records in the graph, and without them Yersinia yst read
    # "every record is unplaced" on 35 of its 37. Short windows go by containment.
    groups = [g for g in (taxon / group_slug(assay.target.query), taxon / "asm") if g.is_dir()]
    fastas = [f for g in groups for f in sorted(g.glob("*.fasta.gz"))]
    metas = [m for g in groups for m in sorted(g.glob("*.meta.tsv.gz"))]
    for fasta in fastas:
        if (fasta.parent / (fasta.name.removesuffix(".fasta.gz") + ".windows.tsv.gz")).exists():
            warnings.warn(
                f"{fasta} is a window archive; a composition window needs whole records, skipped",
                stacklevel=2,
            )
            continue
        for rid, seq in read_fasta(fasta):
            base = strip_version(rid)
            if base not in wanted or base in seen:
                continue
            seen.add(base)
            seq = seq.upper()
            if search is None:
                seqs[base] = seq
                continue
            if place is not None and base not in place:
                continue
            placed = _place_window(seq, assay, cfg, search)
            if placed is None:
                continue
            seqs[base] = _cut_window(seq, placed, 2 * opts.flank_bp, opts.mask_buffer_bp)
    titles = read_column(retrieved, "title", wanted, files=metas)
    return seqs, titles


def prefetch_references(
    calls_path: Path,
    registry: Path,
    retrieved: Path,
    cfg: Mapping[str, Any],
    *,
    reference_of: Callable[[str], str | None],
    run_date: str | None = None,
) -> int:
    """Warm the REFERENCE cache for every spike batch, without clustering. Returns the count.

    Why this exists (maintainer's decision, 2026-11-10). A frozen run reads the cache and
    makes no network call, so the cache has to be warmed first -- and warming it by running
    the whole stage would cost a second four-hour clustering pass for a display field.
    Nothing about a spike needs a cluster: the years come from per-year record counts and
    the batch from consecutive accessions, both of which are in `graph_records`. So this
    shares `build`'s preamble, gives every record one label so the cells are per-year
    totals, and stops there.

    `spikes_shown` is raised, because this is asking "which batches could a run want a
    reference for", not "which three does a page show": the real run has titles and
    collection dates and may keep a different three.
    """
    from assaywatch.drift import graph_records
    from assaywatch.report import assessment_inputs, load_calls_as_reported, read_dates
    from assaywatch.validate import iter_files, load_assay

    opts = dataclasses.replace(Options.from_config(cfg), spikes_shown=10_000)
    assays = {}
    for path in iter_files(registry):
        a = load_assay(path)
        if a.status.value != "deprecated":
            assays[a.id] = a
    calls = load_calls_as_reported(calls_path, assays, cfg)
    inputs = assessment_inputs(calls, assays, retrieved, cfg)
    dates = read_dates(retrieved)
    run_date = run_date or calls_path.parent.name
    try:
        today = date.fromisoformat(run_date[:10])
    except ValueError:
        today = None
    records = graph_records(calls, dates, cfg, today=today, inputs=inputs)
    del calls, inputs

    asked = 0
    for assay_id, rows in records.items():
        if not rows:
            continue
        comp = AssayComposition(
            assay_id,
            opts.cut,
            0,
            0,
            (),
            tuple(cells_from(rows, {r.record_id: 0 for r in rows})),
            {},
            {},
            None,
            (),
            "",
        )
        for spike in lineage_narrative(
            comp, rows, titles={}, collected={}, reference_of=reference_of, opts=opts
        ):
            asked += bool(spike.batch_first)
    return asked


def _dated_record_ids(
    records: Mapping[str, Sequence[Any]],
    assays: Mapping[str, Any],
    cfg: Mapping[str, Any],
    *,
    sidecar: Path | None,
) -> set[str]:
    """Record ids that could have a collection year: all of them with a sidecar, else only
    those of assays whose records come from an `asm` archive (`retrieve.draws_from_asm`)."""
    from assaywatch.retrieve import draws_from_asm

    ids: set[str] = set()
    for assay_id, rows in records.items():
        if sidecar is None:
            assay = assays.get(assay_id)
            if assay is None or not draws_from_asm(assay, dict(cfg)):
                continue
        ids.update(r.record_id for r in rows)
    return ids


#: Run the stages before the per-assay loop in a child process (#116). False runs them in
#: this process, the same code; the tests use it to compare the two and to patch them.
_PRELOOP_IN_CHILD = True


def _graph_records_and_taxonomy(
    calls_path: Path,
    assays: Mapping[str, Any],
    retrieved: Path,
    cfg: Mapping[str, Any],
    today: date | None,
) -> tuple[dict[str, list[GraphRecord]], Taxonomy | None]:
    """Load the calls table and everything `graph_records` needs, and return only what the
    loop reads: the records by assay and the taxonomy."""
    from assaywatch.drift import graph_records
    from assaywatch.report import assessment_inputs, load_calls_as_reported, read_dates

    calls = load_calls_as_reported(calls_path, assays, cfg)
    inputs = assessment_inputs(calls, assays, retrieved, cfg)
    dates = read_dates(retrieved)
    records = graph_records(calls, dates, cfg, today=today, inputs=inputs)
    return records, inputs["taxonomy"]


def _records_before_the_loop(
    calls_path: Path,
    assays: Mapping[str, Any],
    retrieved: Path,
    cfg: Mapping[str, Any],
    today: date | None,
) -> tuple[dict[str, list[GraphRecord]], Taxonomy | None]:
    """`_graph_records_and_taxonomy`, in a child process.

    WHY A PROCESS (profile on #116, Air, 2027-01-01). The calls table is about 2.8 GB of
    small objects. `del` frees it inside Python's allocator but the memory is not given back
    to the OS: 2.3 GB stayed resident under the whole loop, under the sequences the loop
    reads, and the run peaked at 5.35 GB. Memory of a process that exits does go back. The
    child peaks at the pre-loop stages' own size and the parent holds only the records
    (about 0.5 GB on 2026-11-15) and the taxonomy. `spawn`, not `fork`, so the child starts
    with no copy of the parent and no thread state inherited from it.
    """
    if not _PRELOOP_IN_CHILD:
        return _graph_records_and_taxonomy(calls_path, assays, retrieved, cfg, today)
    import multiprocessing
    from concurrent.futures import ProcessPoolExecutor

    with ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn")) as pool:
        return pool.submit(_graph_records_and_taxonomy, calls_path, assays, retrieved, cfg, today).result()


def build(
    calls_path: Path,
    registry: Path,
    retrieved: Path,
    cfg: dict[str, Any],
    *,
    run_date: str | None = None,
    today: date | None = None,
    coverage: Mapping[str, Any] | None = None,
    reference_of: Callable[[str], str | None] | None = None,
) -> CompositionRun:
    """Every assay's lineage composition for one run.

    Reads the calls table and the assessment inputs through `report`, so the records are
    the ones the graph counts and the scope filter, patent exclusion and `reduced` rule
    are the verdict's own (ROADMAP composition, decision A). `coverage` is the retrieval
    coverage of step 17, carried through untouched until that step fills it.

    Report-only: this returns a document and changes no status.
    """
    from assaywatch.metadata import read_collection_years
    from assaywatch.validate import iter_files, load_assay

    opts = Options.from_config(cfg)
    assays = {}
    for path in iter_files(registry):
        a = load_assay(path)
        if a.status.value != "deprecated":
            assays[a.id] = a
    run_date = run_date or calls_path.parent.name
    if today is None:
        try:
            today = date.fromisoformat(run_date[:10])
        except ValueError:
            today = None
    records, taxonomy = _records_before_the_loop(calls_path, assays, retrieved, cfg, today)
    # Once for the run: this walks every `asm` archive. Null `report.collection_sidecar` is
    # the normal case today, and leaves only the assembly records' own dates. The ids asked
    # for are narrowed to the assays that draw from `asm` (`_dated_record_ids`), because
    # `GraphRecord` carries no retrieval group and a per-record `group` guard selected
    # nothing; the group comes from the registry, once per assay.
    sidecar = (cfg.get("report") or {}).get("collection_sidecar")
    sidecar = Path(sidecar) if sidecar else None
    collected = read_collection_years(
        retrieved,
        _dated_record_ids(records, assays, cfg, sidecar=sidecar),
        sidecar=sidecar,
    )

    out: dict[str, AssayComposition] = {}
    total = len(records)
    for i, assay_id in enumerate(sorted(records), start=1):
        rows = records.pop(assay_id)
        print(f"composition {i}/{total} {assay_id}: {len(rows)} records", file=sys.stderr, flush=True)
        assay = assays.get(assay_id)
        if assay is None:
            continue
        wanted = {strip_version(r.record_id) for r in rows}
        to_place = {strip_version(r.record_id) for r in rows if r.evaluable and not r.diverged}
        seqs, titles = _archive(retrieved, assay, wanted, cfg=cfg, opts=opts, place=to_place)
        out[assay_id] = build_assay(
            assay,
            rows,
            cfg,
            _coverage_for(coverage, assay_id),
            seqs,
            titles,
            taxonomy,
            opts,
            collected=collected,
            reference_of=reference_of,
        )
    return CompositionRun(run_date=run_date, assays=out)


def _coverage_for(coverage: Mapping[str, Any] | None, assay_id: str) -> dict[str, dict[int, int]]:
    """One assay's rows of `retrieve --year-counts`, with years as ints."""
    rows = ((coverage or {}).get("assays") or {}).get(assay_id) or {}
    return {k: {int(y): int(n) for y, n in (v or {}).items()} for k, v in rows.items()}


def main(argv: list[str] | None = None) -> int:
    import argparse

    from assaywatch.composition import write
    from assaywatch.score import load_config

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("calls", type=Path, help="Calls table (TSV.GZ) of one run")
    ap.add_argument("--registry", type=Path, default=Path("registry"))
    ap.add_argument("--retrieved", type=Path, default=Path("data/retrieved"))
    ap.add_argument("--config", type=Path, default=None)
    ap.add_argument("--run-date", default=None)
    ap.add_argument("--out", type=Path, required=True, help="where composition.tsv/.json go")
    ap.add_argument(
        "--references",
        choices=("cache", "fetch", "prefetch"),
        default="cache",
        help="cache: read .references.json.gz only, make no network call (the default, and "
        "what a frozen run uses). fetch: ask NCBI for the ones it lacks while building, and "
        "write them back. prefetch: warm the cache and STOP, without clustering, which is "
        "the cheap way to make a later run's `cache` complete. Both need --email.",
    )
    ap.add_argument(
        "--coverage",
        type=Path,
        help="coverage.json from `assaywatch retrieve --year-counts`: the retrieval-coverage series",
    )
    ap.add_argument(
        "--email",
        default=None,
        help="contact for NCBI, to read a spike batch's REFERENCE; without it, the cache only",
    )
    args = ap.parse_args(argv)

    cfg = load_config(args.config)
    coverage = None
    if args.coverage is not None and args.coverage.exists():
        coverage = json.loads(args.coverage.read_text())
    # OFFLINE BY DEFAULT (maintainer's decision, 2026-11-10). `--email` alone used to turn
    # the reference fetch on, which meant the frozen run would have made its stage's first
    # ever network calls while it ran, for a display field. The fetch is now its own flag,
    # so warming the cache is a separate pass that can be retried and inspected, and the run
    # reads what that pass left. `--references fetch` is that pass.
    transport = None
    if args.references in ("fetch", "prefetch"):
        if not args.email:
            ap.error(f"--references {args.references} needs --email, which NCBI requires for E-utilities")
        from assaywatch.credentials import ncbi_api_key
        from assaywatch.retrieve import http_transport

        transport = http_transport(args.email, ncbi_api_key() or None)
    reference_of = reference_lookup(
        transport,
        # BESIDE THE ARCHIVES THIS INVOCATION ACTUALLY READ, not beside the ones
        # `retrieved_dir` names. The two agree in a Snakemake run, which takes both from
        # that key, and they do NOT agree when `--retrieved` points elsewhere -- a worktree
        # warming the cache for the main checkout, say, which wrote it to the worktree and
        # left the run's lookup cold. The cache is keyed by accession and belongs to the
        # archive set, so it follows it.
        args.retrieved / ".references.json.gz",
        max_failures=int((cfg.get("composition") or {}).get("coverage_max_failures", 5)),
    )
    try:
        if args.references == "prefetch":
            asked = prefetch_references(
                args.calls,
                args.registry,
                args.retrieved,
                cfg,
                reference_of=reference_of,
                run_date=args.run_date,
            )
            print(f"{asked} spike batches looked up; cache warmed. Nothing else was built.")
            return 0

        run = build(
            args.calls,
            args.registry,
            args.retrieved,
            cfg,
            run_date=args.run_date,
            coverage=coverage,
            reference_of=reference_of,
        )
    except UnplacedTaxids as stop:
        print(stop.message("composition"), file=sys.stderr, end="")
        return 3
    missed = sorted(getattr(reference_of, "misses", ()) or ())
    if missed:
        where = args.out / "references-missing.txt"
        where.parent.mkdir(parents=True, exist_ok=True)
        where.write_text("\n".join(missed) + "\n")
        print(
            f"{len(missed)} spike batches have no cached REFERENCE, so their sentences omit "
            f"the study: {where}. Warm the cache with `--references fetch --email ...`.",
            file=sys.stderr,
        )
    tsv, js = write(run, args.out)
    placed = sum(1 for a in run.assays.values() if any(c.id >= 0 for c in a.clusters))
    print(
        f"{tsv} and {js}: {len(run.assays)} assays, {placed} with at least one cluster",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
