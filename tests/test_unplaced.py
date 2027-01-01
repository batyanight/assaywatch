"""A run stops on a called taxid the taxonomy cache cannot place (#98, spec #94)."""

from __future__ import annotations

import gzip
import json
from pathlib import Path

import pytest

from assaywatch.registry import load_one
from assaywatch.report import assessment_inputs, main
from assaywatch.taxonomy import Taxonomy, Unplaced, UnplacedTaxids, check_placed, load_taxonomy

ROOT = Path(__file__).resolve().parents[1]
ASSAY = ROOT / "tests" / "fixtures" / "registry" / "Encephalitozoon_cuniculi_PTP_Xiao_2001.yaml"

# 11229 genus, 3052342 species, 3139435 no-rank child, 11232 merged into the species.
PARENT = {3052342: 11229, 3139435: 3052342, 11229: 1, 1: 1}
MERGED = {11232: 3052342}


def _tree(deleted=()):
    return Taxonomy(PARENT, MERGED, deleted=deleted)


def _check(called, tree, tmp_path):
    check_placed(called, tree, cache=tmp_path / "cache.json.gz", retrieved=tmp_path / "retrieved")


def test_holds_is_a_parent_link_of_the_canonical_taxid():
    tx = _tree(deleted=[777])
    assert tx.holds(3139435)
    assert tx.holds(11232)  # merged away, its successor is placed
    assert not tx.holds(555)
    assert tx.deleted == frozenset({777})


def test_placed_taxids_pass(tmp_path):
    _check({3139435: 4, 11232: 1}, _tree(), tmp_path)


def test_unplaced_taxids_are_listed_most_call_rows_first_and_the_merge_is_summed(tmp_path):
    tx = _tree()
    with pytest.raises(UnplacedTaxids) as err:
        _check({900: 1, 555: 5, 901: 5, 3139435: 2}, tx, tmp_path)
    assert [(u.taxid, u.call_rows, u.deleted) for u in err.value.unplaced] == [
        (555, 5, False),
        (901, 5, False),
        (900, 1, False),
    ]
    assert err.value.cache == tmp_path / "cache.json.gz"
    assert err.value.retrieved == tmp_path / "retrieved"


def test_a_merged_taxid_and_its_successor_are_one_entry(tmp_path):
    tx = Taxonomy({}, {555: 556})
    with pytest.raises(UnplacedTaxids) as err:
        _check({555: 2, 556: 3}, tx, tmp_path)
    assert [(u.taxid, u.call_rows) for u in err.value.unplaced] == [(556, 5)]


def test_the_message_names_the_taxid_its_rows_and_the_command(tmp_path):
    with pytest.raises(UnplacedTaxids) as err:
        _check({3904487: 5, 3904488: 1}, _tree(), tmp_path)
    text = err.value.message("report")
    assert text.startswith(
        "report: stopped before assessing any status: 2 called taxids are not in the taxonomy cache"
    )
    assert "not yet fetched (2): 3904487 (5 call rows), 3904488 (1)" in text
    assert "NCBI has no record of" not in text
    assert "assaywatch taxonomy-topup --retrieved " + str(tmp_path / "retrieved") in text
    assert "(assaywatch#76)" in text


def test_a_deleted_taxid_is_listed_apart(tmp_path):
    with pytest.raises(UnplacedTaxids) as err:
        _check({555: 3, 777: 9}, _tree(deleted=[777]), tmp_path)
    assert {u.taxid: u.deleted for u in err.value.unplaced} == {555: False, 777: True}
    text = err.value.message("report")
    assert "not yet fetched (1): 555 (3 call rows)" in text
    assert "NCBI has no record of (1): 777 (9 call rows)" in text


def test_more_than_twenty_print_twenty_and_a_count(tmp_path):
    called = {1000 + i: 100 - i for i in range(25)}
    with pytest.raises(UnplacedTaxids) as err:
        _check(called, _tree(), tmp_path)
    text = err.value.message("report")
    assert "not yet fetched (25):" in text
    assert "1019 (81)" in text and "1020" not in text
    assert "... and 5 more" in text


def test_load_taxonomy_reads_the_missing_list(tmp_path):
    path = tmp_path / "tree.json.gz"
    with gzip.open(path, "wt") as fh:
        json.dump({"parent": {"2": 1}, "merged": {}, "missing": [777]}, fh)
    assert load_taxonomy(path).deleted == frozenset({777})


def _run_inputs(tmp_path, cache_parent):
    """A cache, a sidecar giving two records a taxid, and the config naming both."""
    cache = tmp_path / "cache.json.gz"
    with gzip.open(cache, "wt") as fh:
        json.dump({"parent": {str(k): v for k, v in cache_parent.items()}, "merged": {}, "missing": []}, fh)
    retrieved = tmp_path / "retrieved"
    retrieved.mkdir()
    with gzip.open(retrieved / ".meta.taxid.backfill.tsv.gz", "wt") as fh:
        fh.write("accession\ttaxid\nAB1\t3139435\nAB2\t3139435\nAB3\t555\n")
    cfg = {"lineage": {"taxa_cache": str(tmp_path / "taxa.json")}, "drift": {"scope_taxonomy": str(cache)}}
    calls = [{"assay_id": "x", "record_id": f"AB{i}.1", "call": "detect"} for i in (1, 2, 3)]
    assay = load_one(ASSAY)
    return calls, {assay.id: assay}, retrieved, cfg, cache


def test_assessment_inputs_stops_before_assessing(tmp_path):
    calls, assays, retrieved, cfg, cache = _run_inputs(tmp_path, {3139435: 3052342, 3052342: 1, 1: 1})
    with pytest.raises(UnplacedTaxids) as err:
        assessment_inputs(calls, assays, retrieved, cfg)
    assert [(u.taxid, u.call_rows) for u in err.value.unplaced] == [(555, 1)]
    assert err.value.cache == cache


def test_assessment_inputs_passes_when_every_called_taxid_is_placed(tmp_path):
    calls, assays, retrieved, cfg, _ = _run_inputs(tmp_path, {3139435: 3052342, 3052342: 1, 555: 1, 1: 1})
    assert assessment_inputs(calls, assays, retrieved, cfg)["taxonomy"].holds(555)


def test_the_report_exits_3_and_prints_the_message(tmp_path, capsys, monkeypatch):
    import assaywatch.report as report

    def stop(*_a, **_k):
        raise UnplacedTaxids(
            (Unplaced(555, 1, False),),
            cache=tmp_path / "c",
            topup=tmp_path / "t",
            retrieved=tmp_path / "r",
        )

    monkeypatch.setattr(report, "build", stop)
    calls = tmp_path / "calls.tsv"
    calls.write_text("assay_id\trecord_id\tcall\n")
    code = main([str(calls), "--out", str(tmp_path / "out")])
    assert code == 3
    assert "555 (1 call rows)" in capsys.readouterr().err


def test_unknown_attribute_and_warning_are_gone():
    assert not hasattr(_tree(), "unknown")
    src = (ROOT / "assaywatch" / "report.py").read_text()
    assert "matched exactly" not in src


# --- end to end (fix round on #105) ----------------------------------------------------------


def broken_run(tmp_path, victim=None):
    """The golden fixture calls and archives, the real config, and a copy of the shipped cache
    lacking one called taxid's parent link (`victim`, else the first that has one).

    Returns (calls, registry, retrieved, config, victim, call rows of the victim). Shared with
    tests/test_stages_stop.py, which runs every other assessing stage on it (#99).
    """
    import sys

    import yaml

    sys.path.insert(0, str(ROOT / "tests"))
    from test_report_golden import FIXTURES, _inputs

    calls_path, retrieved = _inputs(tmp_path)

    # Give every archive record its group's taxid (the fixture leaves the column empty).
    for meta in sorted(retrieved.rglob("*.meta.tsv.gz")):
        taxid = meta.parent.name
        with gzip.open(meta, "rt") as fh:
            lines = fh.read().splitlines()
        with gzip.open(meta, "wt") as fh:
            fh.write(lines[0] + "\n")
            fh.writelines(f"{ln.rstrip(chr(9))}\t{taxid}\n" for ln in lines[1:])

    # Call rows per taxid, counted from the files alone: accession -> taxid from the archives,
    # then one count per calls row.
    acc_taxid: dict[str, str] = {}
    for meta in sorted(retrieved.rglob("*.meta.tsv.gz")):
        with gzip.open(meta, "rt") as fh:
            next(fh)
            for ln in fh:
                cells = ln.rstrip("\n").split("\t")
                acc_taxid[cells[1]] = cells[-1]
    rows_per_taxid: dict[str, int] = {}
    for ln in calls_path.read_text().splitlines()[1:]:
        acc = ln.split("\t")[1].split(".")[0]
        rows_per_taxid[acc_taxid[acc]] = rows_per_taxid.get(acc_taxid[acc], 0) + 1

    cache = tmp_path / "cache.json.gz"
    with gzip.open(ROOT / "docs" / "taxonomy-cache.json.gz", "rt") as fh:
        data = json.load(fh)
    victim = victim or next(
        t for t in sorted(rows_per_taxid) if t in data["parent"] and t not in data["merged"]
    )
    del data["parent"][victim]
    with gzip.open(cache, "wt") as fh:
        json.dump(data, fh)

    cfg = yaml.safe_load((ROOT / "config.yaml").read_text())
    cfg["drift"]["scope_taxonomy"] = str(cache)
    assert cfg["lineage"]["taxa_cache"]
    config = tmp_path / "config.yaml"
    config.write_text(yaml.safe_dump(cfg))
    return calls_path, FIXTURES / "registry", retrieved, config, victim, rows_per_taxid[victim]


def test_the_report_command_stops_on_a_taxid_the_cache_lacks(tmp_path, capsys):
    """Done-when 1, unstubbed."""
    calls_path, registry, retrieved, config, victim, n_rows = broken_run(tmp_path)
    out = tmp_path / "out"
    code = main(
        [
            str(calls_path),
            "--registry", str(registry),
            "--retrieved", str(retrieved),
            "--out", str(out),
            "--config", str(config),
            "--run-date", "2026-11-01",
        ]
    )  # fmt: skip
    err = capsys.readouterr().err
    assert code == 3
    assert f"{victim} ({n_rows} call rows)" in err
    assert "assaywatch taxonomy-topup" in err
    assert not (out / "report.md").exists()
