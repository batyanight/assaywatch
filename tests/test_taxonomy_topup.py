"""`assaywatch taxonomy-topup` places the called taxids the tracked cache lacks (#100, spec #94).

No network: the transport is a stub that answers from the real E-utilities replies in
`tests/fixtures/ncbi` (6035 and 3052342 with 11232 merged into it), filtered to the ids asked
for, the way NCBI answers. No key is read and no email goes anywhere.
"""

from __future__ import annotations

import gzip
import json
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from test_unplaced import broken_run

from assaywatch import cli, ncbi, taxonomy_topup
from assaywatch.report import main as report_main
from assaywatch.taxonomy import TOPUP_NAME, Taxonomy, load_taxonomy, taxonomy_from_config

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures" / "ncbi"
TAXONOMY_XML = (FIX / "taxonomy.xml").read_text()
DOCSUM_XML = (FIX / "taxonomy-docsum.xml").read_text()
EMPTY_DOCSUM = '<?xml version="1.0"?><DocumentSummarySet status="OK"></DocumentSummarySet>'


def _asked(params: dict) -> set[int]:
    return {int(t) for t in params["id"].split(",")}


class Fixture:
    """A transport serving the fixture replies for the ids asked, and remembering every request."""

    def __init__(self) -> None:
        self.requests: list[dict] = []

    def __call__(self, endpoint: str, params: dict) -> str:
        self.requests.append(params)
        ids = _asked(params)
        if params.get("rettype") == "docsum":
            root = ET.fromstring(DOCSUM_XML)
            for doc in list(root.findall("DocumentSummary")):
                if int(doc.findtext("TaxId")) not in ids:
                    root.remove(doc)
            return ET.tostring(root, encoding="unicode")
        root = ET.fromstring(TAXONOMY_XML)
        for taxon in list(root.findall("Taxon")):
            own = {int(taxon.findtext("TaxId"))} | {int(a.text) for a in taxon.findall("AkaTaxIds/TaxId")}
            if own.isdisjoint(ids):
                root.remove(taxon)
        return ET.tostring(root, encoding="unicode")


def _cache(tmp_path: Path, parent: dict[int, int], **extra) -> Path:
    path = tmp_path / "cache.json.gz"
    doc = {"parent": {str(k): v for k, v in parent.items()}, "merged": {}, "missing": [], **extra}
    with gzip.open(path, "wt") as fh:
        json.dump(doc, fh)
    return path


def _tree(parent: dict[int, int]) -> Taxonomy:
    return Taxonomy(parent, {})


# --- top_up ----------------------------------------------------------------------------------


def test_a_requested_id_answered_under_a_new_current_id_is_recorded_as_a_merge():
    doc, result = taxonomy_topup.top_up([11232], _tree({}), Fixture())
    assert doc["merged"] == {"11232": 3052342}
    assert "3052342" in doc["parent"]  # the current id is placed
    assert (result.asked, result.placed, result.merged, result.deleted) == (1, 1, {11232: 3052342}, ())
    tree = Taxonomy(
        {int(k): v for k, v in doc["parent"].items()}, {int(k): v for k, v in doc["merged"].items()}
    )
    assert tree.holds(11232) and tree.canonical(11232) == 3052342


def test_a_taxid_ncbi_has_no_record_of_lands_in_missing_and_stays_named(tmp_path):
    doc, result = taxonomy_topup.top_up([6035, 99999999], _tree({}), Fixture())
    assert doc["missing"] == [99999999]
    assert result.deleted == (99999999,) and result.placed == 1 and result.asked == 2
    path = tmp_path / "t.json.gz"
    with gzip.open(path, "wt") as fh:
        json.dump(doc, fh)
    tree = load_taxonomy(_cache(tmp_path, {1: 1}), path)
    from assaywatch.taxonomy import UnplacedTaxids, check_placed

    with pytest.raises(UnplacedTaxids) as err:
        check_placed({99999999: 4}, tree, cache=tmp_path / "c", retrieved=tmp_path)
    assert [(u.taxid, u.deleted) for u in err.value.unplaced] == [(99999999, True)]
    assert "NCBI has no record of (1): 99999999 (4 call rows)" in err.value.message("report")


def test_top_up_asks_only_for_what_the_tree_cannot_place():
    transport = Fixture()
    doc, result = taxonomy_topup.top_up([6035, 3052342], _tree({3052342: 11229}), transport)
    assert {t for p in transport.requests for t in _asked(p)} == {6035}
    assert result.asked == 1
    assert "3052342" not in doc["parent"]


def test_the_top_up_holds_no_node_the_tree_already_places():
    # 6033 (genus) is on 6035's lineage; the tree holds it with a parent of its own.
    doc, _ = taxonomy_topup.top_up([6035], _tree({6033: 424242}), Fixture())
    assert "6033" not in doc["parent"] and doc["parent"]["6035"] == 6033


# --- load_taxonomy -----------------------------------------------------------------------------


def test_a_node_in_both_the_cache_and_the_top_up_keeps_the_cache_placement(tmp_path):
    cache = _cache(tmp_path, {5: 1, 6: 5}, rank={"5": "genus"}, name={"6": "unclassified six"})
    topup = tmp_path / "topup.json.gz"
    with gzip.open(topup, "wt") as fh:
        json.dump(
            {
                "parent": {"5": 999, "7": 5},
                "rank": {"5": "family", "7": "species"},
                "name": {"6": "other", "7": "seven"},
                "merged": {"8": 7},
                "missing": [9],
            },
            fh,
        )
    tree = load_taxonomy(cache, topup)
    assert tree.parent == {5: 1, 6: 5, 7: 5}  # 5 is still under 1
    assert tree.rank == {5: "genus", 7: "species"}
    assert tree.name == {6: "unclassified six", 7: "seven"}
    assert tree.canonical(8) == 7 and tree.deleted == frozenset({9})


def test_load_taxonomy_without_a_top_up_or_with_a_missing_one_is_the_cache(tmp_path):
    cache = _cache(tmp_path, {5: 1})
    assert load_taxonomy(cache).parent == {5: 1}
    assert load_taxonomy(cache, tmp_path / "absent.json.gz").parent == {5: 1}


def test_a_taxid_the_top_up_places_is_not_deleted(tmp_path):
    cache = _cache(tmp_path, {5: 1}, missing=[7])
    topup = tmp_path / "topup.json.gz"
    with gzip.open(topup, "wt") as fh:
        json.dump({"parent": {"7": 5}, "merged": {}, "missing": []}, fh)
    tree = load_taxonomy(cache, topup)
    assert tree.holds(7)


def test_taxonomy_from_config_reads_the_top_up_in_the_retrieved_directory(tmp_path):
    cache = _cache(tmp_path, {5: 1})
    retrieved = tmp_path / "retrieved"
    retrieved.mkdir()
    cfg = {"drift": {"scope_taxonomy": str(cache)}}
    assert not taxonomy_from_config(cfg, retrieved).holds(7)
    with gzip.open(retrieved / TOPUP_NAME, "wt") as fh:
        json.dump({"parent": {"7": 5}, "merged": {}, "missing": []}, fh)
    assert taxonomy_from_config(cfg, retrieved).holds(7)
    assert not taxonomy_from_config(cfg).holds(7)  # no directory given: the cache alone


# --- the command ---------------------------------------------------------------------------------


def _argv(run, tmp_path, *extra):
    _calls, registry, retrieved, config, _victim, _n = run
    return [
        "taxonomy-topup",
        "--retrieved", str(retrieved),
        "--registry", str(registry),
        "--config", str(config),
        "--email", "me@example.org",
        *extra,
    ]  # fmt: skip


def _report(run, tmp_path):
    calls, registry, retrieved, config, _v, _n = run
    return report_main(
        [
            str(calls),
            "--registry", str(registry),
            "--retrieved", str(retrieved),
            "--out", str(tmp_path / "out"),
            "--config", str(config),
            "--run-date", "2026-11-01",
        ]
    )  # fmt: skip


@pytest.fixture
def stub(monkeypatch):
    transport = Fixture()
    monkeypatch.setattr(ncbi, "api_key", lambda **kw: None)
    monkeypatch.setattr(ncbi, "eutils", lambda email, key, *a, **kw: transport)
    return transport


def test_report_stops_then_the_top_up_places_the_taxid_and_report_passes(tmp_path, stub, capsys):
    """Done-when 1: each through the real entry point, unstubbed apart from the transport."""
    run = broken_run(tmp_path, victim="6035")
    assert _report(run, tmp_path) == 3
    assert "6035 (" in capsys.readouterr().err

    record = tmp_path / "record.json"
    assert cli.main(_argv(run, tmp_path, "--record", str(record))) == 0
    topup = run[2] / TOPUP_NAME
    assert topup.exists()
    assert {t for p in stub.requests for t in _asked(p)} == {6035}

    assert _report(run, tmp_path) == 0
    assert (tmp_path / "out" / "report.md").exists()

    rec = json.loads(record.read_text())
    assert (rec["asked"], rec["placed"], rec["merged"], rec["deleted"]) == (1, 1, {}, [])
    assert rec["topup"]["taxids_held"] == len(json.loads(gzip.open(topup, "rt").read())["parent"])
    assert rec["topup"]["sha1"] and rec["cache"]["sha1"] and rec["run_date"]


def test_the_top_up_file_records_the_cache_it_was_built_against(tmp_path, stub):
    run = broken_run(tmp_path, victim="6035")
    assert cli.main(_argv(run, tmp_path)) == 0
    data = json.loads(gzip.open(run[2] / TOPUP_NAME, "rt").read())
    import hashlib

    import yaml

    cache = Path(yaml.safe_load(run[3].read_text())["drift"]["scope_taxonomy"])
    assert data["base"] == {"path": str(cache), "sha1": hashlib.sha1(cache.read_bytes()).hexdigest()}
    assert {"description", "built", "parent", "rank", "name", "merged", "missing"} <= set(data)


def test_a_second_run_asks_for_nothing(tmp_path, stub):
    run = broken_run(tmp_path, victim="6035")
    assert cli.main(_argv(run, tmp_path)) == 0
    stub.requests.clear()
    assert cli.main(_argv(run, tmp_path)) == 0
    assert stub.requests == []


def test_dry_run_lists_the_taxids_and_makes_no_request(tmp_path, stub, capsys):
    """Done-when 4."""
    run = broken_run(tmp_path, victim="6035")
    assert cli.main(_argv(run, tmp_path, "--dry-run")) == 0
    out = capsys.readouterr()
    assert "6035" in out.out.split()
    assert stub.requests == []
    assert not (run[2] / TOPUP_NAME).exists()


def test_dry_run_builds_no_transport_at_all(tmp_path, monkeypatch, capsys):
    run = broken_run(tmp_path, victim="6035")

    def boom(*a, **k):
        raise AssertionError("dry run built a transport")

    monkeypatch.setattr(ncbi, "eutils", boom)
    assert cli.main(_argv(run, tmp_path, "--dry-run")) == 0


def test_ncbi_unreachable_exits_1_and_writes_nothing(tmp_path, monkeypatch, capsys):
    run = broken_run(tmp_path, victim="6035")

    def down(endpoint, params):
        raise ncbi.NcbiError("efetch: connection refused")

    monkeypatch.setattr(ncbi, "api_key", lambda **kw: None)
    monkeypatch.setattr(ncbi, "eutils", lambda email, key, *a, **kw: down)
    assert cli.main(_argv(run, tmp_path)) == 1
    assert "connection refused" in capsys.readouterr().err
    assert not (run[2] / TOPUP_NAME).exists()


def test_usage_errors_exit_2(tmp_path):
    with pytest.raises(SystemExit) as err:
        taxonomy_topup.main(["--retrieved", str(tmp_path)])
    assert err.value.code == 2


def test_the_record_s_run_date_is_the_folder_it_is_written_into(tmp_path):
    """The pipeline's effective config has no run_date, and a resumed run is not today's."""
    from datetime import date

    record = tmp_path / "results" / "2026-11-01" / "taxonomy-topup.json"
    assert taxonomy_topup._run_date({}, record) == "2026-11-01"
    assert taxonomy_topup._run_date({"run_date": "2026-10-01"}, record) == "2026-10-01"
    assert taxonomy_topup._run_date({}, tmp_path / "other" / "t.json") == date.today().isoformat()


def test_the_top_up_file_is_gitignored():
    """Done-when 5, for the default retrieved directory and any other one."""
    for where in ("data/retrieved", "data/retrieved-air", "somewhere/else"):
        done = subprocess.run(
            ["git", "-C", str(ROOT), "check-ignore", "-q", f"{where}/{TOPUP_NAME}"], check=False
        )
        assert done.returncode == 0, where
