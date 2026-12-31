"""`scripts/asm_taxid_effect.py`: did the missing `asm` taxids move any assay (#30 item 1)?

The script assesses the same calls twice, once with the taxid map as it stands and once
with every `asm` accession's taxid taken out, and lists what differs. These tests cover
the parts that do not need the real archives: which accessions count as `asm`, how they
are taken out of the map, and how two assessments are compared. Every accession and
taxid here is made up.
"""

from __future__ import annotations

import gzip
import importlib.util
import sys
from pathlib import Path

from assaywatch.drift import AssayDrift
from assaywatch.lineage import LineageStats

ROOT = Path(__file__).resolve().parents[1]


def _module():
    spec = importlib.util.spec_from_file_location(
        "asm_taxid_effect", ROOT / "scripts" / "asm_taxid_effect.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


ate = _module()


def _meta(path: Path, header: str, rows: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt") as fh:
        fh.write(header + "\n")
        for r in rows:
            fh.write(r + "\n")


# --- _asm_accessions ---------------------------------------------------------------


def test_asm_accessions_come_from_asm_archives_only(tmp_path):
    _meta(
        tmp_path / "562/asm/2026-10-01.meta.tsv.gz",
        "uid\taccession\tcreated",
        ["1\tGCA_1.1\tx", "2\tGCA_2.2\tx"],
    )
    _meta(
        tmp_path / "562/asm/2026-11-01.meta.tsv.gz", "uid\taccession\tcreated\ttaxid", ["3\tGCA_3.1\tx\t562"]
    )
    _meta(tmp_path / "562/all/2026-10-01.meta.tsv.gz", "uid\taccession\tcreated", ["4\tAB000001.1\tx"])
    assert ate._asm_accessions(tmp_path) == {"GCA_1", "GCA_2", "GCA_3"}


def test_asm_accessions_skip_a_table_without_an_accession_column(tmp_path):
    _meta(tmp_path / "562/asm/2026-10-01.meta.tsv.gz", "uid\tcreated", ["1\tx"])
    assert ate._asm_accessions(tmp_path) == set()


# --- _without -----------------------------------------------------------------------


def test_without_drops_versioned_and_bare_keys_of_the_named_accessions():
    taxids = {"GCA_1.1": 562, "GCA_1": 562, "GCA_2": 620, "AB000001": 11}
    assert ate._without(taxids, {"GCA_1"}) == {"GCA_2": 620, "AB000001": 11}


def test_without_leaves_the_input_map_unchanged():
    taxids = {"GCA_1": 562}
    ate._without(taxids, {"GCA_1"})
    assert taxids == {"GCA_1": 562}


# --- _summary and _moved ------------------------------------------------------------


def _drift(status="detecting", oos=0, lineages=(), override=False, verdict=None, coverage=None):
    d = AssayDrift(assay_id="a1", threshold=0.9)
    d.status = status
    d.status_pooled = "detecting"
    d.recent_detected, d.recent_evaluable = 9, 10
    d.out_of_scope = oos
    d.lineage_stats = [
        LineageStats("a1", name, tx, n, k, k / n, 0.0, 1.0) for name, tx, n, k in lineages
    ] or None
    d.lineage_override = override
    d.lineage_verdict = verdict
    d.lineage_coverage = coverage
    return d


def test_identical_assessments_move_nothing():
    a = {"a1": _drift(lineages=[("E. coli", 562, 10, 9)])}
    b = {"a1": _drift(lineages=[("E. coli", 562, 10, 9)])}
    assert ate._moved(a, b, ["a1"]) == []


def test_a_status_change_is_listed_with_both_values():
    a = {"a1": _drift(status="detecting")}
    b = {"a1": _drift(status="failing")}
    assert ate._moved(a, b, ["a1"]) == [("a1", "status", "detecting", "failing")]


def test_a_scope_count_change_is_listed():
    a = {"a1": _drift(oos=0)}
    b = {"a1": _drift(oos=4)}
    assert ate._moved(a, b, ["a1"]) == [("a1", "out_of_scope", 0, 4)]


def test_a_lineage_regrouping_is_listed():
    a = {"a1": _drift(lineages=[("unresolved", None, 10, 9)])}
    b = {"a1": _drift(lineages=[("E. coli", 562, 10, 9)])}
    moved = ate._moved(a, b, ["a1"])
    assert [m[:2] for m in moved] == [("a1", "lineages")]


def test_an_assay_missing_from_one_side_is_listed():
    a = {"a1": _drift()}
    assert ate._moved(a, {}, ["a1"]) == [("a1", "present", True, False)]


def test_a_cluster_failure_change_is_listed():
    a, b = _drift(), _drift()
    b.cluster_failures = ("too_few",)
    assert ate._moved({"a1": a}, {"a1": b}, ["a1"]) == [("a1", "cluster_failures", (), ("too_few",))]


def test_a_species_table_change_is_listed():
    a, b = _drift(), _drift()
    a.species_counts = {None: (2, 2)}
    b.species_counts = {562: (2, 2)}
    assert [m[:2] for m in ate._moved({"a1": a}, {"a1": b}, ["a1"])] == [("a1", "species")]


def test_a_clustered_interval_is_compared_rounded():
    a, b = _drift(), _drift()
    a.recent_ci_clustered = (0.1, 0.9)
    b.recent_ci_clustered = (0.1 + 1e-12, 0.9)
    assert ate._moved({"a1": a}, {"a1": b}, ["a1"]) == []
    b.recent_ci_clustered = (0.2, 0.9)
    assert [m[1] for m in ate._moved({"a1": a}, {"a1": b}, ["a1"])] == ["recent_ci_clustered"]


# --- _year_table --------------------------------------------------------------------


def _bc(acc, year, call, taxid=None):
    return {"record_id": acc, "accession": acc, "call": call, "taxid": taxid, "title": None, "year": year}


def test_year_table_marks_measured_and_cleared_years_per_lineage():
    cache = {562: "Escherichia coli"}
    calls = [_bc(f"A{i}", 2020, "detect", 562) for i in range(9)] + [_bc("A9", 2020, "fail", 562)]
    calls += [_bc(f"B{i}", 2021, "detect", 562) for i in range(3)]
    rows = ate._year_table(calls, cache, {}, None, threshold=0.9, min_records_for_year=10)
    by = {(r[0], r[1]): r for r in rows}
    assert by[("Escherichia coli", 2020)][2:] == (9, 10, True, True)
    assert by[("Escherichia coli", 2021)][2:] == (3, 3, False, True)


def test_year_table_counts_only_evaluable_calls():
    calls = [_bc("A1", 2020, "detect"), _bc("A2", 2020, "excluded")]
    rows = ate._year_table(calls, {}, {}, None, threshold=0.9, min_records_for_year=1)
    assert [r[2:4] for r in rows] == [(1, 1)]


def test_at_species_rolls_a_strain_taxid_up_and_leaves_the_input_alone():
    from assaywatch.taxonomy import Taxonomy

    tax = Taxonomy(parent={99: 562, 562: 561}, merged={}, rank={562: "species"})
    calls = [_bc("A1", 2010, "detect", 99), _bc("A2", 2010, "detect", 7)]
    rolled = ate._at_species(calls, tax)
    assert [c["taxid"] for c in rolled] == [562, 7]
    assert calls[0]["taxid"] == 99


# --- _capture_lineage_inputs ------------------------------------------------------------


def test_capture_records_the_named_assay_only_and_restores_the_method():
    original = AssayDrift._lineage_check
    seen: dict = {}
    base = [_bc("A1", 2020, "detect")]
    with ate._capture_lineage_inputs({"a1"}, seen):
        AssayDrift(assay_id="a1", threshold=0.9)._lineage_check([], {}, {}, 5, None, base, 7)
        AssayDrift(assay_id="a2", threshold=0.9)._lineage_check([], {}, {}, 5)
    assert set(seen) == {"a1"}
    assert seen["a1"]["baseline_calls"] is base
    assert seen["a1"]["min_records_for_year"] == 7
    assert AssayDrift._lineage_check is original
