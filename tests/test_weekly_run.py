"""scripts/weekly_run.sh --tier: the same pipeline a second time, on the unreviewed set.

The script is copied into a scratch tree and run with a stub conda that records its
arguments, so no pipeline runs and nothing is written under the repo's results/.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TIER_ARGS = "registry_dir=local/tier results_dir=results-tier tier=unreviewed"


def _run(tmp_path: Path, *args: str) -> tuple[subprocess.CompletedProcess, list[str]]:
    (tmp_path / "scripts").mkdir()
    shutil.copy(ROOT / "scripts" / "weekly_run.sh", tmp_path / "scripts" / "weekly_run.sh")
    (tmp_path / "local" / "tier").mkdir(parents=True)
    log = tmp_path / "calls.log"
    stub = tmp_path / "conda"
    stub.write_text(f'#!/bin/bash\necho "$*" >> {log}\n')
    stub.chmod(0o755)
    env = {**os.environ, "CONDA_EXE": str(stub)}
    done = subprocess.run(
        ["bash", str(tmp_path / "scripts" / "weekly_run.sh"), *args],
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
    )
    return done, log.read_text().splitlines() if log.exists() else []


def test_the_dry_run_without_tier_plans_one_run(tmp_path):
    done, calls = _run(tmp_path)
    assert done.returncode == 0, done.stderr
    assert len(calls) == 1 and "snakemake -n" in calls[0]
    assert TIER_ARGS not in calls[0]


def test_the_dry_run_with_tier_plans_the_second_run_after_the_first(tmp_path):
    done, calls = _run(tmp_path, "--tier")
    assert done.returncode == 0, done.stderr
    assert len(calls) == 2
    assert "snakemake -n" in calls[0] and TIER_ARGS not in calls[0]
    assert "snakemake -n" in calls[1] and TIER_ARGS in calls[1]


def test_a_missing_tier_directory_stops_the_second_run_with_a_message(tmp_path):
    (tmp_path / "scripts").mkdir()
    shutil.copy(ROOT / "scripts" / "weekly_run.sh", tmp_path / "scripts" / "weekly_run.sh")
    stub = tmp_path / "conda"
    stub.write_text("#!/bin/bash\nexit 0\n")
    stub.chmod(0o755)
    done = subprocess.run(
        ["bash", str(tmp_path / "scripts" / "weekly_run.sh"), "--tier"],
        capture_output=True,
        text=True,
        env={**os.environ, "CONDA_EXE": str(stub)},
        cwd=tmp_path,
    )
    assert done.returncode != 0
    assert "local/tier" in done.stderr
