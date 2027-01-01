"""`scripts/cache_rebuild_effect.py`: what does a taxonomy cache rebuild change on a run's calls (#92)?

Two small caches that differ by one taxid, on the registry fixture `Encephalitozoon_cuniculi_PTP_Xiao_2001`
given a scope. Every accession and taxid here is made up.
"""

from __future__ import annotations

import gzip
import importlib.util
import json
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "registry" / "Encephalitozoon_cuniculi_PTP_Xiao_2001.yaml"


def _module():
    spec = importlib.util.spec_from_file_location(
        "cache_rebuild_effect", ROOT / "scripts" / "cache_rebuild_effect.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _cache(path: Path, parent: dict[int, int], rank: dict[int, str]) -> Path:
    with gzip.open(path, "wt") as fh:
        json.dump({"parent": parent, "merged": {}, "rank": rank, "name": {}}, fh)
    return path


@pytest.fixture
def run(tmp_path):
    """A one-assay run: scope is species 100, four calls carry strain 101 under it, one carries 100."""
    registry = tmp_path / "registry"
    registry.mkdir()
    doc = yaml.safe_load(FIXTURE.read_text())
    doc["target"]["scope_taxids"] = [100]
    (registry / FIXTURE.name).write_text(yaml.safe_dump(doc))

    retrieved = tmp_path / "retrieved"
    (retrieved / "100" / "all").mkdir(parents=True)
    accs = [f"AB00000{i}.1" for i in range(5)]
    with gzip.open(retrieved / "100" / "all" / "2026-11-01.meta.tsv.gz", "wt") as fh:
        fh.write("accession\tcreated\tupdated\ttaxid\n")
        for a in accs:
            fh.write(f"{a}\t2026-10-01\t2026-10-01\t{100 if a.startswith('AB000004') else 101}\n")

    calls = tmp_path / "2026-11-10" / "calls.tsv.gz"
    calls.parent.mkdir()
    with gzip.open(calls, "wt") as fh:
        fh.write("assay_id\trecord_id\tcall\n")
        for a in accs:
            fh.write(f"{doc['id']}\t{a}\tdetect\n")

    taxa = tmp_path / "taxa-cache.json"
    taxa.write_text(json.dumps({"taxa": {}}))
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text())
    cfg["lineage"]["taxa_cache"] = str(taxa)
    config = tmp_path / "config.yaml"
    config.write_text(yaml.safe_dump(cfg))

    before = _cache(tmp_path / "before.json.gz", {100: 1}, {100: "species"})
    after = _cache(tmp_path / "after.json.gz", {100: 1, 101: 100}, {100: "species", 101: "strain"})
    return {
        "argv": [
            "--before", str(before), "--after", str(after), "--calls", str(calls),
            "--registry", str(registry), "--retrieved", str(retrieved), "--config", str(config),
            "--today", "2026-11-10",
        ],
        "assay": doc["id"],
        "tmp": tmp_path,
    }  # fmt: skip


def _sections(out: str) -> dict[str, list[list[str]]]:
    """{section name: its tab-separated rows}; a section name is a line with no tab."""
    got: dict[str, list[list[str]]] = {}
    name = None
    for line in out.splitlines():
        if not line.strip():
            continue
        if "\t" not in line:
            name = line.strip()
            got[name] = []
        elif name:
            got[name].append(line.split("\t"))
    return got


def test_two_caches_that_differ_by_one_taxid(run, capsys):
    assert _module().main(run["argv"]) == 0
    sec = _sections(capsys.readouterr().out)
    assert list(sec) == ["missing taxids", "status", "scope and lineage", "species"]
    assert sec["missing taxids"] == [["before", "1", "after", "0"]]
    assert sec["species"] == [["101", "-", "100"]]
    assert [r[0] for r in sec["scope and lineage"]] == [run["assay"]]
    assert sec["scope and lineage"][0][1:3] == ["4", "0"]


def test_it_writes_nothing(run):
    before = sorted(run["tmp"].rglob("*"))
    _module().main(run["argv"])
    assert sorted(run["tmp"].rglob("*")) == before


def test_a_missing_input_exits_2(run, capsys):
    argv = list(run["argv"])
    argv[argv.index("--after") + 1] = str(run["tmp"] / "nope.json.gz")
    assert _module().main(argv) == 2
    assert "nope.json.gz" in capsys.readouterr().err
