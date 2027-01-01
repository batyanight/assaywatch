"""`scripts/build_taxonomy_cache.py`: the cache it writes must place a merged taxid.

No network: `ncbi.eutils` is replaced by a transport that answers from the fixtures in
`tests/fixtures/ncbi` (real E-utilities answers, 11232 merged into 3052342).
"""

import gzip
import importlib.util
import json
from pathlib import Path

from assaywatch import ncbi
from assaywatch.taxonomy import load_taxonomy

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures" / "ncbi"
TAXONOMY_XML = (FIX / "taxonomy.xml").read_text()
DOCSUM_XML = (FIX / "taxonomy-docsum.xml").read_text()

_spec = importlib.util.spec_from_file_location(
    "build_taxonomy_cache", ROOT / "scripts" / "build_taxonomy_cache.py"
)
builder = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(builder)


def _build(tmp_path: Path, monkeypatch, taxids: list[int]) -> Path:
    retrieved = tmp_path / "retrieved"
    retrieved.mkdir()
    with gzip.open(retrieved / ".meta.taxid.backfill.tsv.gz", "wt") as fh:
        fh.write("taxid\n" + "".join(f"{t}\n" for t in taxids))
    (tmp_path / "registry").mkdir()

    def transport(endpoint: str, params: dict) -> str:
        return DOCSUM_XML if params.get("rettype") == "docsum" else TAXONOMY_XML

    monkeypatch.setattr(ncbi, "eutils", lambda email, key, *a, **kw: transport)
    out = tmp_path / "taxonomy-cache.json.gz"
    argv = ["--retrieved", str(retrieved), "--registry", str(tmp_path / "registry"), "--out", str(out)]
    assert builder.main([*argv, "--email", "me@example.org"]) == 0
    return out


def test_a_requested_merged_taxid_is_recorded_as_a_merge_with_a_parent_link(tmp_path, monkeypatch):
    out = _build(tmp_path, monkeypatch, [11232])
    tree = load_taxonomy(out)
    assert tree.canonical(11232) == 3052342
    assert 3052342 in tree.parent
    assert json.loads(gzip.open(out, "rt").read())["merged"] == {"11232": 3052342}


def test_a_taxid_that_is_its_own_current_id_gets_no_merge(tmp_path, monkeypatch):
    out = _build(tmp_path, monkeypatch, [6035])
    assert json.loads(gzip.open(out, "rt").read())["merged"] == {}
