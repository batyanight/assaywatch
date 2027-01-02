"""`composition_build.build` end to end, on a two-clade archive built here.

ROADMAP "Lineage composition over time" step 12. The fixture is generated rather than
committed: the sequences are random under a fixed seed, so the archive, the calls table
and the deposit years are all written from one description and there is nothing to keep
in step with by hand. Step 5's note put this fixture in `make_fixtures.py`; it lives
beside its only test instead, because `make_fixtures.py` writes the committed
`tests/fixtures/*.fasta` that `test_score.py` reads, and this needs neither.

The shape: ONE assay, two sequence clades about 10% apart in their flanks, with the
lineage MIX swinging between an early and a late deposit year while detection inside each
clade stays put -- the case the whole stage exists to tell apart (step 7).
"""

from __future__ import annotations

import contextlib
import gzip
import json
import random
from datetime import date
from pathlib import Path

import pytest
import yaml

from assaywatch import registry
from assaywatch.composition import DIVERGED, TSV_COLUMNS, UNPLACED, read_summary, write
from assaywatch.composition_build import _archive as _real_archive
from assaywatch.composition_build import build
from assaywatch.groups import group_slug
from assaywatch.iupac import reverse_complement
from assaywatch.subcluster import OTHER

ROOT = Path(__file__).resolve().parents[1]
ASSAY = "Encephalitozoon_cuniculi_PTP_Xiao_2001"
CFG = yaml.safe_load((ROOT / "config.yaml").read_text())


def _mutate(seq: str, n: int, rng: random.Random) -> str:
    out = list(seq)
    for _ in range(n):
        i = rng.randrange(len(out))
        out[i] = rng.choice([b for b in "ACGT" if b != out[i]])
    return "".join(out)


def _fixture(tmp_path: Path, *, flank_len: int = 300, ragged: bool = False) -> tuple[Path, Path, Path]:
    """Write a registry, an archive and a calls table. Returns their three paths.

    `flank_len` is the flank each side of the amplicon. `ragged` cuts the left flank of
    every 5th record to 100 bp (the record ends near the amplicon) and puts a run of
    `stop_n_run` N into the right flank of every 7th (an assembly spacer), so the
    windows are not all alike."""
    rng = random.Random(5)
    assay = registry.load_one(ROOT / "tests" / "fixtures" / "registry" / f"{ASSAY}.yaml")
    fwd = assay.oligos.forward.matching_seq
    rev = reverse_complement(assay.oligos.reverse.matching_seq)
    reg = tmp_path / "registry"
    reg.mkdir()
    (reg / f"{ASSAY}.yaml").write_text(
        (ROOT / "tests" / "fixtures" / "registry" / f"{ASSAY}.yaml").read_text()
    )

    #: Two clades: one flank root each, 10% apart, and members 0.3% from their root.
    base = "".join(rng.choice("ACGT") for _ in range(2 * flank_len))
    roots = [_mutate(base, 60, rng), _mutate(base, 60, rng)]
    #: year -> how many records of clade 0 and clade 1. The mix swings; detection does not.
    plan = {2018: (24, 2), 2025: (3, 23)}
    group = tmp_path / "retrieved" / str(assay.target.taxid) / group_slug(assay.target.query)
    group.mkdir(parents=True)
    calls = [
        (
            "assay_id",
            "record_id",
            "call",
            "amplicon_start",
            "amplicon_end",
            "fwd_site",
            "rev_site",
            "exclusion",
        )
    ]
    meta = []
    fasta = []
    n = 0
    for year, counts in plan.items():
        for clade, count in enumerate(counts):
            for _ in range(count):
                acc = f"AB{n:05d}"
                n += 1
                flank = _mutate(roots[clade], 2, rng)
                interior = "".join(rng.choice("ACGT") for _ in range(120))
                left, right = flank[:flank_len], flank[flank_len:]
                if ragged and n % 5 == 0:
                    left = left[-100:]
                if ragged and n % 7 == 0:
                    right = right[:400] + "N" * CFG["composition"]["stop_n_run"] + right[400:]
                seq = left + fwd + interior + rev + right
                start = len(left)
                end = start + len(fwd) + len(interior) + len(rev)
                # clade 0 detects, clade 1 fails: within-clade detection never changes
                call = "detect" if clade == 0 else "fail"
                calls.append(
                    (
                        ASSAY,
                        f"{acc}.1",
                        call,
                        str(start),
                        str(end),
                        f"{start}-{start + len(fwd)}+",
                        f"{end - len(rev)}-{end}-",
                        "",
                    )
                )
                meta.append(
                    (
                        str(n),
                        acc,
                        f"{year}-05-01",
                        f"{year}-05-01",
                        str(len(seq)),
                        f"Fixture organism isolate {acc} clade{clade} PTP gene",
                    )
                )
                fasta.append((f"{acc}.1", seq))
    # one diverged record, which has no site to cluster on, and one with no sequence
    for acc, call, excl in (("ZZ00001", "fail", "diverged"), ("ZZ00002", "detect", "")):
        calls.append((ASSAY, f"{acc}.1", call, "0", "0", "", "", excl))
        meta.append(("9", acc, "2025-05-01", "2025-05-01", "400", "Fixture oddity isolate"))
    with gzip.open(group / "2026-01-01.fasta.gz", "wt") as fh:
        for rid, seq in fasta:
            fh.write(f">{rid}\n{seq}\n")
    # An empty taxid column: no record has a taxid, and the guard (#30) is satisfied without a sidecar.
    with gzip.open(group / "2026-01-01.meta.tsv.gz", "wt") as fh:
        fh.write("uid\taccession\tcreated\tupdated\tlength\ttitle\ttaxid\n")
        for row in meta:
            fh.write("\t".join(row) + "\t\n")
    calls_path = tmp_path / "2026-01-01" / "calls.tsv"
    calls_path.parent.mkdir()
    calls_path.write_text("\n".join("\t".join(r) for r in calls) + "\n")
    return calls_path, reg, tmp_path / "retrieved"


@pytest.fixture
def run(tmp_path):
    calls_path, reg, retrieved = _fixture(tmp_path)
    return build(
        calls_path,
        reg,
        retrieved,
        CFG,
        run_date="2026-01-01",
        today=date(2026, 1, 1),
    )


def test_the_two_clades_come_back_as_two_lineages(run):
    a = run.assays[ASSAY]
    real = [c for c in a.clusters if c.id >= 0]
    assert len(real) == 2, [(c.id, c.name, c.n_records) for c in a.clusters]
    assert {c.n_records for c in real} == {27, 25}
    assert a.cut == 0.05
    assert a.left_bp > 0 and a.right_bp > 0


def test_every_record_the_graph_counts_is_in_a_cell(run):
    """The invariant of finding 4, end to end: each year's cells sum to that year's
    evaluable and detected records, with nothing silently dropped."""

    a = run.assays[ASSAY]
    by_year: dict[int, list] = {}
    for cell in a.cells:
        by_year.setdefault(cell.year, []).append(cell)
    assert set(by_year) == {2018, 2025}
    # 26 records in 2018 (24 detect + 2 fail), 28 in 2025 (3 + 23 + diverged + no-sequence)
    assert sum(c.records for c in by_year[2018]) == 26
    assert sum(c.detected for c in by_year[2018]) == 24
    assert sum(c.records for c in by_year[2025]) == 28
    assert sum(c.detected for c in by_year[2025]) == 4


def test_a_record_with_no_window_is_counted_and_said_so(run):
    a = run.assays[ASSAY]
    labels = {c.cluster for c in a.cells}
    assert DIVERGED in labels and UNPLACED in labels
    assert "diverged" in a.note and "unplaced" in a.note
    assert {c.name for c in a.clusters if c.id == DIVERGED} == {"diverged (no site)"}


def test_the_mix_moved_the_graph_and_the_panel_says_which(run):
    """Detection inside each clade is fixed, so the observed share falls only because the
    mix swung. The same-mix line holds and the split puts it all in the mix part."""
    a = run.assays[ASSAY]
    assert a.observed[2018] > 0.9 and a.observed[2025] < 0.2
    assert abs(a.same_mix[2018] - a.same_mix[2025]) < 0.1
    assert a.split is not None
    assert a.split.change < -0.7
    assert abs(a.split.mix) > abs(a.split.within) * 5


def test_the_clusters_are_named_from_the_titles_and_carry_their_tokens(run):
    """Both clades are "Fixture organism" in their titles, so the two clusters share a
    modal species and are numbered; what separates them is in the titles' other words,
    which is exactly what the tooltip's tokens are for."""
    a = run.assays[ASSAY]
    named = {c.name for c in a.clusters if c.id >= 0}
    # abbreviated, since "Fixture organism" has the shape of a binomial, and numbered
    # because both clusters share it
    assert named == {"F. organism 1", "F. organism 2"}, named
    tokens = {c.id: set(c.title_tokens) for c in a.clusters if c.id >= 0}
    assert {t for ts in tokens.values() for t in ts} >= {"clade0", "clade1"}
    # and each cluster gets the token of its OWN clade, not the other's
    assert all(len(ts & {"clade0", "clade1"}) == 1 for ts in tokens.values()), tokens


def test_the_tsv_has_the_schema_the_plan_named_and_one_row_per_cell(run, tmp_path):
    tsv, _ = write(run, tmp_path / "out")
    lines = tsv.read_text().splitlines()
    assert lines[0].split("\t") == list(TSV_COLUMNS)
    assert len(lines) - 1 == sum(len(a.cells) for a in run.assays.values())
    rows = [dict(zip(TSV_COLUMNS, line.split("\t"), strict=True)) for line in lines[1:]]
    assert {r["assay_id"] for r in rows} == {ASSAY}
    assert all(r["cut"] == "0.05" for r in rows)
    assert sum(int(r["records"]) for r in rows) == 54
    other = [r for r in rows if int(r["cluster_id"]) in (DIVERGED, UNPLACED, OTHER)]
    assert all(r["cluster_name"] in ("diverged (no site)", "unplaced", "other") for r in other)


def test_the_json_round_trips_as_the_same_objects(run, tmp_path):
    _, js = write(run, tmp_path / "out")
    again = read_summary(js)
    assert again == run
    assert json.loads(js.read_text())["run_date"] == "2026-01-01"


def test_a_stratum_that_is_not_a_species_is_never_new_since_design(run):
    """ "diverged", "unplaced" and "other" say what the clustering could not do. A "new
    since design" badge on one would read as a finding about the taxon."""
    a = run.assays[ASSAY]
    assert all(not c.new_since_design for c in a.clusters if c.id < 0)


def test_build_says_which_assay_it_is_on(tmp_path, capsys):
    """A build takes many minutes over the registry, and one that prints nothing cannot
    be told from one that has hung (ROADMAP composition, step 18)."""
    calls_path, reg, retrieved = _fixture(tmp_path)
    build(calls_path, reg, retrieved, CFG, run_date="2026-01-01", today=date(2026, 1, 1))
    assert f"composition 1/1 {ASSAY}" in capsys.readouterr().err


def test_the_calls_table_is_released_before_the_per_assay_loop(tmp_path, monkeypatch):
    """The table is the stage's largest object (3.17 GB peak on the 2026-11-01 run) and
    nothing after `graph_records` reads it, so the loop must not hold it."""
    import weakref

    from assaywatch import composition_build, report

    class Rows(list):  # a plain list cannot be weakly referenced
        pass

    held = []
    real_load = report.load_calls_as_reported

    def load(*args, **kwargs):
        rows = Rows(real_load(*args, **kwargs))
        held.append(weakref.ref(rows))
        return rows

    alive_in_loop = []
    real_build_assay = composition_build.build_assay

    def build_assay(*args, **kwargs):
        alive_in_loop.append(held[0]() is not None)
        return real_build_assay(*args, **kwargs)

    # The in-process path. With the split on, the table is never in this process at all
    # (`test_the_parent_never_loads_the_calls_table`).
    monkeypatch.setattr(composition_build, "_PRELOOP_IN_CHILD", False)
    monkeypatch.setattr(report, "load_calls_as_reported", load)
    monkeypatch.setattr(composition_build, "build_assay", build_assay)
    calls_path, reg, retrieved = _fixture(tmp_path)
    build(calls_path, reg, retrieved, CFG, run_date="2026-01-01", today=date(2026, 1, 1))
    assert alive_in_loop == [False]


def test_an_assay_s_assembly_records_are_read_from_its_asm_group(tmp_path):
    """Yersinia yst read 'every record is unplaced': 35 of 37 records are GCA_ windows."""
    import gzip
    from types import SimpleNamespace

    from assaywatch.composition_build import _archive
    from assaywatch.groups import group_slug

    assay = SimpleNamespace(target=SimpleNamespace(taxid=630, query="q"))
    for name, acc, seq in (("asm", "GCA_1.1", "ACGT"), (group_slug("q"), "AB1.1", "TTTT")):
        d = tmp_path / "630" / name
        d.mkdir(parents=True)
        with gzip.open(d / "x.fasta.gz", "wt") as fh:
            fh.write(f">{acc} loci=1\n{seq}\n")
        with gzip.open(d / "x.meta.tsv.gz", "wt") as fh:
            fh.write(f"uid\taccession\ttitle\n1\t{acc}\tTitle of {acc}\n")
    seqs, titles = _archive(tmp_path, assay, {"GCA_1", "AB1"})
    assert seqs == {"GCA_1": "ACGT", "AB1": "TTTT"}
    assert titles == {"GCA_1": "Title of GCA_1.1", "AB1": "Title of AB1.1"}


# ---- A record's first REFERENCE, through the transport (ROADMAP step 10) ----

FLATFILE = """LOCUS       PP000100     300 bp    DNA     linear   VRL 01-JAN-2026
REFERENCE   1  (bases 1 to 300)
  AUTHORS   Someone,A.
  TITLE     Genomes of testus virus
            from zebras
  JOURNAL   J Things 1 (2), 3-4 (2026)
REFERENCE   2  (bases 1 to 300)
  AUTHORS   Someone,A.
  TITLE     Direct Submission
  JOURNAL   Submitted (01-JAN-2026) Street 1, City
FEATURES             Location/Qualifiers
"""


def test_the_first_reference_is_title_and_journal_and_a_direct_submission_names_no_study():
    from assaywatch.composition_build import first_reference

    assert first_reference(FLATFILE) == "Genomes of testus virus from zebras. J Things 1 (2), 3-4 (2026)"
    only_direct = FLATFILE[: FLATFILE.index("REFERENCE   1")] + FLATFILE[FLATFILE.index("REFERENCE   2") :]
    assert first_reference(only_direct) is None
    assert first_reference("LOCUS nothing\n") is None


def test_a_reference_is_fetched_once_cached_and_a_failure_is_absent_not_cached(tmp_path):
    from assaywatch.composition_build import reference_lookup

    calls = []

    def transport(endpoint, params):
        calls.append(params["id"])
        if params["id"] == "BAD1":
            raise OSError("offline")
        return FLATFILE

    cache = tmp_path / ".references.json.gz"
    look = reference_lookup(transport, cache, max_failures=5)
    assert (
        look("PP000100")
        == look("PP000100")
        == "Genomes of testus virus from zebras. J Things 1 (2), 3-4 (2026)"
    )
    assert calls == ["PP000100"]
    assert look("BAD1") is None
    offline = reference_lookup(None, cache, max_failures=5)
    assert offline("PP000100").startswith("Genomes of testus")
    assert offline("BAD1") is None


def test_repeated_failures_stop_asking(tmp_path):
    from assaywatch.composition_build import reference_lookup

    calls = []

    def transport(endpoint, params):
        calls.append(params["id"])
        raise OSError("offline")

    look = reference_lookup(transport, tmp_path / "c.json.gz", max_failures=2)
    assert [look(a) for a in ("A1", "A2", "A3")] == [None, None, None]
    assert calls == ["A1", "A2"]


def test_a_direct_submission_does_not_hide_the_study_in_the_next_reference():
    """Review finding 7, 2026-11-10. `first_reference` stopped at the second REFERENCE
    block, so a record whose REFERENCE 1 is a Direct Submission and whose REFERENCE 2 is
    the real paper read as naming no study, and the spike sentence dropped its
    "from <study>" clause in exactly the case it exists for."""
    from assaywatch.composition_build import first_reference

    flat = (
        "REFERENCE   1  (bases 1 to 1200)\n"
        "  AUTHORS   Someone,A.\n"
        "  TITLE     Direct Submission\n"
        "  JOURNAL   Submitted (01-JAN-2022) Dept, 1 Road, Town\n"
        "REFERENCE   2  (bases 1 to 1200)\n"
        "  AUTHORS   Someone,A. and Other,B.\n"
        "  TITLE     Monkeypox virus genomes from a 2022 outbreak\n"
        "  JOURNAL   J Virol 96 (3), 1-9 (2022)\n"
        "FEATURES             Location/Qualifiers\n"
    )
    assert first_reference(flat) == "Monkeypox virus genomes from a 2022 outbreak. J Virol 96 (3), 1-9 (2022)"
    only_submission = flat.split("REFERENCE   2")[0] + "FEATURES             Location/Qualifiers\n"
    assert first_reference(only_submission) is None
    assert first_reference("LOCUS  AB123\nFEATURES\n") is None


def test_the_reference_lookup_reports_what_it_could_not_answer_offline():
    """Maintainer's decision, 2026-11-10: a frozen run reads the reference cache and makes
    no network call. The one risk of that is a spike quietly losing its study clause, so an
    offline lookup records every accession it was asked for and could not answer, and the
    CLI writes them to `references-missing.txt` for step 14 to read."""
    from assaywatch.composition_build import reference_lookup

    look = reference_lookup(None, Path("does-not-exist.json.gz"), max_failures=5)
    assert look("PP000001.1") is None
    assert look("PP000002.1") is None
    assert look("PP000001.1") is None  # asked twice, named once
    assert look.misses == {"PP000001.1", "PP000002.1"}


def test_the_composition_cli_defaults_to_the_cache_and_refuses_a_fetch_with_no_email():
    """`--email` alone used to turn the fetch on, so the frozen run would have made this
    stage's first network calls while it ran. Fetching is its own flag now."""
    import contextlib
    import io
    from pathlib import Path as P

    from assaywatch import composition_build

    # Asking to fetch without an address is refused, not silently downgraded.
    with contextlib.redirect_stderr(io.StringIO()) as err, pytest.raises(SystemExit):
        composition_build.main(["calls.tsv.gz", "--out", "out", "--references", "fetch"])
    assert "--email" in err.getvalue()

    # And the default really is the cache: with --email but no --references, no transport
    # is built, which is what `reference_lookup` is handed.
    seen = {}

    def spy(transport, cache, *, max_failures):
        seen["transport"] = transport
        return lambda _acc: None

    # The run dies on the missing calls file, which is AFTER the transport decision this
    # test is about; naming the exception keeps that deliberate rather than blind.
    with contextlib.redirect_stderr(io.StringIO()), pytest.raises((OSError, SystemExit)):
        with _patched(composition_build, "reference_lookup", spy):
            composition_build.main(["missing-calls.tsv.gz", "--out", "out", "--email", "you@example.org"])
    assert seen.get("transport", "unset") is None
    assert P  # the import is used by the fixture helpers above


# ---- Which record ids are asked for a collection year (#116) ----


def _asm_cfg(*taxa: int) -> dict:
    return {"assemblies": {"taxa": list(taxa)}}


def test_draws_from_asm_is_true_only_for_a_taxid_listed_under_assemblies_taxa():
    from types import SimpleNamespace

    from assaywatch.retrieve import draws_from_asm

    on = SimpleNamespace(target=SimpleNamespace(taxid=630))
    off = SimpleNamespace(target=SimpleNamespace(taxid=99))
    none = SimpleNamespace(target=SimpleNamespace(taxid=None))
    assert draws_from_asm(on, _asm_cfg(630))
    assert not draws_from_asm(off, _asm_cfg(630))
    assert not draws_from_asm(none, _asm_cfg(630))
    assert not draws_from_asm(on, {})
    assert not draws_from_asm(on, {"assemblies": {"taxa": None}})


def test_with_a_null_sidecar_only_asm_assays_records_are_asked_for():
    from types import SimpleNamespace

    from assaywatch.composition_build import _dated_record_ids

    assays = {
        "a": SimpleNamespace(target=SimpleNamespace(taxid=630)),
        "b": SimpleNamespace(target=SimpleNamespace(taxid=99)),
    }
    records = {
        "a": [SimpleNamespace(record_id="GCA_1.1")],
        "b": [SimpleNamespace(record_id="AB1.1")],
        "gone": [SimpleNamespace(record_id="ZZ9.1")],  # not in the registry
    }
    cfg = _asm_cfg(630)
    assert _dated_record_ids(records, assays, cfg, sidecar=None) == {"GCA_1.1"}
    assert _dated_record_ids(records, assays, cfg, sidecar=Path("s.tsv")) == {"GCA_1.1", "AB1.1", "ZZ9.1"}


def test_build_asks_read_collection_years_only_for_asm_record_ids(tmp_path, monkeypatch):
    from assaywatch import metadata

    asked = []
    real = metadata.read_collection_years

    def spy(retrieved, accessions, **kw):
        asked.append(set(accessions))
        return real(retrieved, accessions, **kw)

    monkeypatch.setattr(metadata, "read_collection_years", spy)
    calls_path, reg, retrieved = _fixture(tmp_path)
    cfg = {**CFG, "report": {**(CFG.get("report") or {}), "collection_sidecar": None}, **_asm_cfg(99999999)}
    build(calls_path, reg, retrieved, cfg, run_date="2026-01-01", today=date(2026, 1, 1))
    assert asked == [set()]


@contextlib.contextmanager
def _patched(module, name, value):
    old = getattr(module, name)
    setattr(module, name, value)
    try:
        yield
    finally:
        setattr(module, name, old)


# ---- `_archive` keeps a window of each record, not the whole of it (#116) ----


def _whole_record_archive(retrieved, assay, wanted, **_):
    """The `_archive` before #116: every wanted record whole, as plain strings."""
    return _real_archive(retrieved, assay, wanted)


def _composition_json(tmp_path: Path, name: str, archive=None) -> bytes:
    from assaywatch import composition_build
    from assaywatch.composition import write

    (tmp_path / name).mkdir()
    calls_path, reg, retrieved = _fixture(tmp_path / name, flank_len=2600, ragged=True)
    ctx = _patched(composition_build, "_archive", archive) if archive else contextlib.nullcontext()
    with ctx:
        out = build(calls_path, reg, retrieved, CFG, run_date="2026-01-01", today=date(2026, 1, 1))
    write(out, tmp_path / name / "out")
    return (tmp_path / name / "out" / "composition.json").read_bytes()


def test_composition_json_is_byte_identical_whether_records_are_kept_whole_or_windowed(tmp_path):
    """Records of about 5.5 kb (2.6 kb of flank a side, over the 2 x flank_bp the window
    reads), some ending 100 bp from the amplicon and some with an N run in the right
    flank. `pair_spans` weighs its E-value by the length of the record it is given, so
    placing on a cut record would not do: this pins the placement to the whole record."""
    whole = _composition_json(tmp_path, "whole", _whole_record_archive)
    windowed = _composition_json(tmp_path, "windowed")
    assert json.loads(whole)["assays"]
    assert windowed == whole


def test_the_archive_keeps_the_amplicon_and_two_flanks_a_side_and_its_placement(tmp_path):
    from assaywatch.clustermaps import search_params
    from assaywatch.composition import Options
    from assaywatch.composition_build import _archive, _place_window
    from assaywatch.fasta import read_fasta

    _, _, retrieved = _fixture(tmp_path, flank_len=2600)
    assay = registry.load_one(ROOT / "tests" / "fixtures" / "registry" / f"{ASSAY}.yaml")
    opts = Options.from_config(CFG)
    group = retrieved / str(assay.target.taxid) / group_slug(assay.target.query)
    whole = {rid.split(".")[0]: s.upper() for rid, s in read_fasta(next(group.glob("*.fasta.gz")))}
    seqs, _ = _archive(retrieved, assay, set(whole), cfg=CFG, opts=opts)
    search = search_params(CFG)
    assert seqs
    for acc, kept in seqs.items():
        (s, e), sites = _place_window(kept, assay, CFG, search)
        assert len(kept) <= (e - s) + 4 * opts.flank_bp
        assert len(kept) < len(whole[acc])
        (ws, we), wsites = _place_window(whole[acc], assay, CFG, search)
        assert (e - s) == (we - ws)
        assert kept[s:e] == whole[acc][ws:we]
        off = ws - s
        buf = opts.mask_buffer_bp
        inside = [(a, b) for a, b in wsites if b - off + buf > 0 and a - off - buf < len(kept)]
        assert sorted(sites) == sorted((a - off, b - off) for a, b in inside)


def test_cut_window_keeps_a_site_the_buffer_reaches_on_either_side_and_drops_the_rest():
    """Sites on both sides of the cut, each one just inside and one just outside the buffer."""
    from assaywatch.composition_build import _cut_window

    seq = "A" * 1000
    # margin 100 around (400, 500) cuts [300, 600); buffer 10 keeps a site that ends after
    # 290 and starts before 610.
    sites = [(10, 20), (280, 290), (285, 295), (299, 309), (599, 609), (610, 620), (720, 730)]
    w = _cut_window(seq, ((400, 500), sites), 100, 10)
    assert w.placement == ((100, 200), [(-15, -5), (-1, 9), (299, 309)])


def test_archive_places_only_the_records_asked_for_and_wants_cfg_with_opts(tmp_path):
    from assaywatch.composition import Options
    from assaywatch.composition_build import _archive
    from assaywatch.fasta import read_fasta

    _, _, retrieved = _fixture(tmp_path, flank_len=300)
    assay = registry.load_one(ROOT / "tests" / "fixtures" / "registry" / f"{ASSAY}.yaml")
    opts = Options.from_config(CFG)
    group = retrieved / str(assay.target.taxid) / group_slug(assay.target.query)
    ids = sorted(rid.split(".")[0] for rid, _ in read_fasta(next(group.glob("*.fasta.gz"))))
    one = {ids[0]}
    seqs, titles = _archive(retrieved, assay, set(ids), cfg=CFG, opts=opts, place=one)
    assert set(seqs) <= one
    assert set(titles) >= set(ids)
    with pytest.raises(ValueError):
        _archive(retrieved, assay, set(ids), cfg=CFG)
    with pytest.raises(ValueError):
        _archive(retrieved, assay, set(ids), opts=opts)


# ---- the pre-loop stages run in a child process (#116) ----


def _composition_json_split(tmp_path: Path, name: str, in_child: bool) -> bytes:
    from assaywatch import composition_build
    from assaywatch.composition import write

    (tmp_path / name).mkdir()
    calls_path, reg, retrieved = _fixture(tmp_path / name, flank_len=2600, ragged=True)
    with _patched(composition_build, "_PRELOOP_IN_CHILD", in_child):
        out = build(calls_path, reg, retrieved, CFG, run_date="2026-01-01", today=date(2026, 1, 1))
    write(out, tmp_path / name / "out")
    return (tmp_path / name / "out" / "composition.json").read_bytes()


def test_composition_json_is_byte_identical_with_the_pre_loop_in_a_child_or_in_process(tmp_path):
    """The child sends the records and the taxonomy back over a pipe; what the loop builds
    from them must not change by a byte."""
    here = _composition_json_split(tmp_path, "here", in_child=False)
    child = _composition_json_split(tmp_path, "child", in_child=True)
    assert json.loads(here)["assays"]
    assert child == here


def test_the_parent_never_loads_the_calls_table(tmp_path, monkeypatch):
    """The calls table's memory is freed inside Python's allocator but not given back to
    the OS (profile on #116), so the parent must never hold it: the load happens in the
    child, whose memory goes back when it exits."""
    from assaywatch import report

    def refuse(*args, **kwargs):
        raise AssertionError("the calls table was loaded in the parent")

    monkeypatch.setattr(report, "load_calls_as_reported", refuse)
    calls_path, reg, retrieved = _fixture(tmp_path)
    out = build(calls_path, reg, retrieved, CFG, run_date="2026-01-01", today=date(2026, 1, 1))
    assert out.assays[ASSAY].clusters


def test_an_unplaced_taxid_stop_survives_the_trip_back_from_the_child():
    """The child raises `UnplacedTaxids`; the parent must get the same stop, fields and all,
    for `main` to print it and exit 3."""
    import pickle

    from assaywatch.taxonomy import Unplaced, UnplacedTaxids

    stop = UnplacedTaxids([Unplaced(5, 7, False)], Path("c"), Path("t"), Path("r"))
    back = pickle.loads(pickle.dumps(stop))
    assert isinstance(back, UnplacedTaxids)
    assert back.message("composition") == stop.message("composition")
