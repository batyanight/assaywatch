"""`assaywatch validate --tier`: the tier run validates literature-mined entries.

The Snakefile's `validate` rule used to call `assaywatch validate <dir>` with no tier, so
every literature_mined entry in local/tier was refused before the tier run started (#44).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from test_import_tier import GOOD, PROBED, Crossref, tsv

from assaywatch import cli, import_tier, validate

ROOT = Path(__file__).resolve().parents[1]


def _tier_dir(tmp_path: Path) -> Path:
    out = tmp_path / "tier"
    import_tier.import_tier(tsv(tmp_path, GOOD, PROBED), out, email="x@example.org", get=Crossref())
    return out


@pytest.mark.parametrize("extra", [[], ["--tier", "registry"]])
def test_mined_entries_are_refused_by_default_and_on_the_registry_tier(tmp_path, capsys, extra):
    assert validate.main([str(_tier_dir(tmp_path)), *extra]) != 0
    assert "literature_mined" in capsys.readouterr().out


def test_mined_entries_pass_on_the_unreviewed_tier(tmp_path, capsys):
    assert validate.main([str(_tier_dir(tmp_path)), "--tier", "unreviewed"]) == 0
    assert "2 valid, 0 problems" in capsys.readouterr().out


def test_the_unreviewed_tier_still_applies_the_doi_rule(tmp_path, capsys):
    out = _tier_dir(tmp_path)
    f = sorted(out.glob("*.yaml"))[0]
    text = f.read_text()
    assert "doi_verified: true" in text
    f.write_text(text.replace("doi_verified: true", "doi_verified: false"))
    assert validate.main([str(out), "--tier", "unreviewed"]) != 0
    assert "doi_verified" in capsys.readouterr().out


def test_pending_is_unchanged_by_the_tier_option(tmp_path):
    assert validate.main([str(_tier_dir(tmp_path)), "--pending"]) == 0


def test_an_unknown_tier_exits_non_zero(tmp_path):
    with pytest.raises(SystemExit) as e:
        validate.main([str(_tier_dir(tmp_path)), "--tier", "bogus"])
    assert e.value.code not in (0, None)


def test_the_cli_passes_tier_through(tmp_path):
    out = _tier_dir(tmp_path)
    assert cli.main(["validate", str(out), "--tier", "unreviewed", "--quiet"]) == 0
    assert cli.main(["validate", str(out), "--quiet"]) != 0


# --------------------------------------------------------------------------
# Real Snakemake
# --------------------------------------------------------------------------


def _pipeline(tmp_path: Path, tier_dir: Path) -> Path:
    """A copy of the pipeline that points at `tier_dir`, as the tier run does."""
    pytest.importorskip("snakemake")
    t = tmp_path / "pipeline"
    t.mkdir()
    for name in ("Snakefile", "config.yaml"):
        shutil.copy(ROOT / name, t / name)
    shutil.copytree(ROOT / "assaywatch", t / "assaywatch", ignore=shutil.ignore_patterns("__pycache__"))
    (t / "docs").mkdir()
    shutil.copy(ROOT / "docs" / "taxonomy-cache.json.gz", t / "docs")
    shutil.copytree(tier_dir, t / "tier")
    return t


def _snakemake(tree: Path, *args: str) -> subprocess.CompletedProcess:
    env = {
        **os.environ,
        "PYTHONPATH": str(tree),
        "PATH": f"{Path(sys.executable).parent}{os.pathsep}{os.environ.get('PATH', '')}",
    }
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "snakemake",
            "--cores",
            "1",
            *args,
            "--config",
            "email=t@example.org",
            "run_date=2026-01-02",
            "registry_dir=tier",
            "tier=unreviewed",
        ],
        cwd=tree,
        capture_output=True,
        text=True,
        env=env,
        timeout=600,
    )


@pytest.mark.slow
def test_the_validate_rule_passes_the_run_tier(tmp_path):
    tree = _pipeline(tmp_path, _tier_dir(tmp_path))
    r = _snakemake(tree, "-n", "-p", "results/2026-01-02/.registry-valid")
    assert r.returncode == 0, r.stdout[-1500:] + r.stderr[-1500:]
    assert re.search(r"assaywatch validate tier --tier unreviewed", r.stdout), r.stdout[-1500:]


@pytest.mark.slow
def test_the_validate_rule_really_runs_on_a_mined_tier(tmp_path):
    """Not a dry run: the rule executes against two mined entries, offline."""
    tree = _pipeline(tmp_path, _tier_dir(tmp_path))
    r = _snakemake(tree, "results/2026-01-02/.registry-valid")
    assert r.returncode == 0, r.stdout[-1500:] + r.stderr[-1500:]
    assert (tree / "results" / "2026-01-02" / ".registry-valid").exists()
