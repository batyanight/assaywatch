"""The pipeline runs the taxonomy top-up after retrieve and the report gives its count (#101, spec #94)."""

from __future__ import annotations

import gzip
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from assaywatch.report import main as report_main

ROOT = Path(__file__).resolve().parents[1]
SNAKEFILE = (ROOT / "Snakefile").read_text()
RECORD = "taxonomy-topup.json"
ASSESSING = ("site_drift", "figures", "composition", "report", "lineage_analysis")
_NEXT = r"^(?:checkpoint|rule|localrules|def|wildcard_constraints)\b"


def _block(rule: str) -> str:
    m = re.search(rf"^(?:checkpoint|rule) {rule}:\n(.*?)(?={_NEXT}|\Z)", SNAKEFILE, re.M | re.S)
    assert m, f"no rule {rule}"
    return m.group(1)


# -- the rule ---------------------------------------------------------------------------------


def test_the_rule_is_local_and_writes_the_run_record():
    assert re.search(r"^localrules:.*\btaxonomy_topup\b", SNAKEFILE, re.M)
    block = _block("taxonomy_topup")
    assert f'RESULTS / RUN_DATE / "{RECORD}"' in block
    assert "--record {output" in block and "assaywatch taxonomy-topup" in block
    assert 'config["drift"]["scope_taxonomy"]' in block
    assert 'RETRIEVED / "runs"' in block, "it runs after retrieve, whose output is that run record"


@pytest.mark.parametrize("rule", ASSESSING)
def test_every_assessing_rule_takes_the_run_record_as_an_input(rule):
    block = _block(rule)
    assert f'RESULTS / RUN_DATE / "{RECORD}"' in block.split("output:")[0], rule


@pytest.mark.parametrize("rule", ["site_drift", "lineage_analysis"])
def test_the_two_rules_that_lacked_the_cache_now_declare_it(rule):
    assert 'config["drift"]["scope_taxonomy"]' in _block(rule).split("output:")[0]


# -- the report line --------------------------------------------------------------------------


def _record(path: Path, **over) -> None:
    doc = {
        "run_date": "2026-11-01",
        "cache": {"path": "docs/taxonomy-cache.json.gz", "sha1": "a" * 40, "built": "2026-12-31"},
        "topup": {"path": "data/retrieved/.taxonomy.topup.json.gz", "sha1": "b" * 40, "taxids_held": 41},
        "asked": 47,
        "placed": 44,
        "merged": {"11232": 3052342},
        "deleted": [999, 998, 997],
    }
    doc.update(over)
    path.write_text(json.dumps(doc))


def _report(tmp_path: Path, record: dict | None):
    sys.path.insert(0, str(ROOT / "tests"))
    from test_report_golden import FIXTURES, _inputs

    calls, retrieved = _inputs(tmp_path)
    if record is not None:
        _record(calls.parent / RECORD, **record)
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text())
    backfill = tmp_path / "backfill.tsv.gz"
    with gzip.open(backfill, "wt") as fh:
        fh.write("accession\ttaxid\nZZ99999\t9\n")
    cfg["lineage"]["taxid_backfill"] = str(backfill)
    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text(yaml.safe_dump(cfg))
    out = tmp_path / "out"
    code = report_main(
        [
            str(calls),
            "--registry", str(FIXTURES / "registry"),
            "--retrieved", str(retrieved),
            "--out", str(out),
            "--config", str(cfg_path),
            "--run-date", "2026-11-01",
        ]
    )  # fmt: skip
    return code, out


def test_the_report_gives_the_count_from_the_run_record(tmp_path):
    code, out = _report(tmp_path, {})
    assert code == 0
    line = (
        "Taxonomy top-up: 44 of 47 taxids the tracked cache lacked were placed by the top-up; "
        "NCBI has no record of 3."
    )
    assert (out / "report.md").read_text().count(line) == 1
    assert (out / "report.html").read_text().count(f"<p class='muted'>{line}</p>") == 1


def test_the_count_is_the_record_s_and_follows_it(tmp_path):
    code, out = _report(tmp_path, {"asked": 9, "placed": 9, "deleted": []})
    assert code == 0
    assert (
        "Taxonomy top-up: 9 of 9 taxids the tracked cache lacked were placed by the top-up."
        in (out / "report.md").read_text()
    )


def test_a_run_with_no_record_has_no_line(tmp_path):
    code, out = _report(tmp_path, None)
    assert code == 0
    assert "Taxonomy top-up" not in (out / "report.md").read_text()
    assert "Taxonomy top-up" not in (out / "report.html").read_text()


# -- the weekly log ---------------------------------------------------------------------------


def _weekly(tmp_path: Path, planted: bool):
    (tmp_path / "scripts").mkdir()
    for name in ("weekly_run.sh", "topup_line.py"):
        shutil.copy(ROOT / "scripts" / name, tmp_path / "scripts" / name)
    (tmp_path / ".secrets").mkdir()
    (tmp_path / ".secrets" / "email").write_text("t@example.org\n")
    if planted:
        (tmp_path / "results" / "2026-11-01").mkdir(parents=True)
        _record(tmp_path / "results" / "2026-11-01" / RECORD)
    # A conda that runs python calls for real and ignores the rest (no pipeline runs).
    stub = tmp_path / "conda"
    stub.write_text(
        '#!/bin/bash\nshift 4\nif [[ "$1" == python ]]; then shift; exec '
        + sys.executable
        + ' "$@"; fi\nexit 0\n'
    )
    stub.chmod(0o755)
    caf = tmp_path / "bin"
    caf.mkdir()
    (caf / "caffeinate").write_text('#!/bin/bash\nshift\nexec "$@"\n')
    (caf / "caffeinate").chmod(0o755)
    env = {**os.environ, "CONDA_EXE": str(stub), "PATH": f"{caf}{os.pathsep}{os.environ['PATH']}"}
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    return subprocess.run(
        ["bash", str(tmp_path / "scripts" / "weekly_run.sh"), "--live", "--allow-dirty"],
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
    )


def test_the_weekly_log_prints_the_top_up_s_taxid_count(tmp_path):
    done = _weekly(tmp_path, planted=True)
    assert done.returncode == 0, done.stderr
    line = (
        "taxonomy top-up (results/2026-11-01): asked 47, placed 44, merged 1, "
        "NCBI has no record of 3; the top-up holds 41 taxids"
    )
    assert line in done.stdout
    assert line in next((tmp_path / "results" / "weekly-logs").glob("*.log")).read_text()


def test_the_weekly_log_says_when_there_is_no_record(tmp_path):
    done = _weekly(tmp_path, planted=False)
    assert done.returncode == 0, done.stderr
    assert "taxonomy top-up: no run record under results" in done.stdout
