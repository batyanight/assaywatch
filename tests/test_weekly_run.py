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
TIER_ARGS = (
    "registry_dir=local/tier results_dir=results-tier retrieved_dir=data/retrieved-tier tier=unreviewed"
)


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


def test_the_tier_pass_has_its_own_retrieval_directory():
    text = (ROOT / "scripts" / "weekly_run.sh").read_text()
    assert "retrieved_dir=data/retrieved-tier" in text
    ignored = (ROOT / ".gitignore").read_text().splitlines()
    assert "data/retrieved-tier/" in ignored and "results-tier/" in ignored


def test_the_missing_tier_directory_refusal_is_logged(tmp_path):
    (tmp_path / "scripts").mkdir()
    shutil.copy(ROOT / "scripts" / "weekly_run.sh", tmp_path / "scripts" / "weekly_run.sh")
    stub = tmp_path / "conda"
    stub.write_text("#!/bin/bash\nexit 0\n")
    stub.chmod(0o755)
    subprocess.run(
        ["bash", str(tmp_path / "scripts" / "weekly_run.sh"), "--tier"],
        capture_output=True,
        text=True,
        env={**os.environ, "CONDA_EXE": str(stub)},
        cwd=tmp_path,
    )
    logs = list((tmp_path / "results" / "weekly-logs").glob("*.log"))
    assert logs and "local/tier" in logs[0].read_text()


def _live(tmp_path: Path, fail_on: str | None):
    """A live run, in a scratch git tree, with a stub conda that fails on a matching call."""
    (tmp_path / "scripts").mkdir()
    shutil.copy(ROOT / "scripts" / "weekly_run.sh", tmp_path / "scripts" / "weekly_run.sh")
    (tmp_path / ".secrets").mkdir()
    (tmp_path / ".secrets" / "email").write_text("t@example.org\n")
    (tmp_path / "local" / "tier").mkdir(parents=True)
    log = tmp_path / "calls.log"
    stub = tmp_path / "conda"
    cond = f'case "$*" in *"{fail_on}"*) exit 7;; esac\n' if fail_on else ""
    stub.write_text(f'#!/bin/bash\necho "$*" >> {log}\n{cond}')
    stub.chmod(0o755)
    caf = tmp_path / "bin"
    caf.mkdir()
    (caf / "caffeinate").write_text('#!/bin/bash\nshift\nexec "$@"\n')
    (caf / "caffeinate").chmod(0o755)
    env = {**os.environ, "CONDA_EXE": str(stub), "PATH": f"{caf}{os.pathsep}{os.environ['PATH']}"}
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    done = subprocess.run(
        ["bash", str(tmp_path / "scripts" / "weekly_run.sh"), "--live", "--tier", "--allow-dirty"],
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
    )
    return done, log.read_text().splitlines()


def test_a_live_run_prints_the_registry_diff_before_the_tier_pass(tmp_path):
    done, calls = _live(tmp_path, None)
    assert done.returncode == 0, done.stderr
    kinds = ["diff" if "report_diff" in c else "tier" if TIER_ARGS in c else "other" for c in calls]
    assert kinds.index("diff") < kinds.index("tier")


def test_a_failed_tier_pass_is_reported_after_the_registry_output_and_exits_nonzero(tmp_path):
    done, calls = _live(tmp_path, "tier=unreviewed")
    assert done.returncode != 0
    out = done.stdout + done.stderr
    assert "registry pass OK; tier pass FAILED (exit 7)" in out
    assert any("report_diff" in c for c in calls)
