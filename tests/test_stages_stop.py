"""Every assessing stage stops on an unplaced taxid the way the report does (#99, spec #94).

Each test runs a stage's real entry point, unstubbed, on the golden fixture with one called
taxid's parent link removed from a copy of the shipped taxonomy cache (`broken_run`): exit 3,
a stop message that names the stage and the taxid, and nothing written.
"""

from __future__ import annotations

import gzip
import importlib.util
import sys
from pathlib import Path

import pytest
from test_unplaced import broken_run

ROOT = Path(__file__).resolve().parents[1]


def _script(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    sys.path.insert(0, str(ROOT / "scripts"))
    spec.loader.exec_module(mod)
    return mod


def _common(run, tmp_path):
    calls, registry, retrieved, config, _victim, _n = run
    return [
        "--registry", str(registry),
        "--retrieved", str(retrieved),
        "--config", str(config),
    ]  # fmt: skip


def _composition(run, tmp_path):
    from assaywatch import composition_build

    out = tmp_path / "out"
    code = composition_build.main(
        [str(run[0]), *_common(run, tmp_path), "--run-date", "2026-11-01", "--out", str(out)]
    )
    return code, out, "composition"


def _sitedrift(run, tmp_path):
    from assaywatch import sitedrift

    out = tmp_path / "out"
    code = sitedrift.main(
        [str(run[0]), *_common(run, tmp_path), "--run-date", "2026-11-01", "--out", str(out)]
    )
    return code, out, "sitedrift"


def _figures(run, tmp_path):
    from assaywatch import figures

    out = tmp_path / "out"
    code = figures.main([str(run[0]), *_common(run, tmp_path), "--run-date", "2026-11-01", "--out", str(out)])
    return code, out, "figures"


def _scope_check(run, tmp_path):
    from assaywatch import scope_check

    out = tmp_path / "out" / "flags.tsv"
    code = scope_check.main(
        ["--calls", str(run[0]), *_common(run, tmp_path), "--email", "x@example.org", "--out", str(out)]
    )
    return code, out, "scope-check"


def _lineage_report(run, tmp_path):
    from assaywatch import lineage_report

    out = tmp_path / "out"
    gz = tmp_path / "calls.tsv.gz"  # this stage reads gzip only
    with gzip.open(gz, "wt") as fh:
        fh.write(run[0].read_text())
    code = lineage_report.main([str(gz), *_common(run, tmp_path), "--out", str(out)])
    return code, out, "lineage-report"


def _retrospective(run, tmp_path):
    mod = _script("retrospective")
    code = mod.main(
        [
            "--calls", str(run[0]),
            *_common(run, tmp_path),
            "--as-of", "2026-11-01",
            "--renames", str(tmp_path / "no-renames.tsv"),
        ]
    )  # fmt: skip
    return code, tmp_path / "out", "retrospective"


def _lineage_override_audit(run, tmp_path):
    mod = _script("lineage_override_audit")
    out = tmp_path / "out" / "overrides.tsv"
    out.parent.mkdir()
    code = mod.main(
        [
            "--calls", str(run[0]),
            *_common(run, tmp_path),
            "--as-of", "2026-11-01",
            "--renames", str(tmp_path / "no-renames.tsv"),
            "--out", str(out),
        ]
    )  # fmt: skip
    return code, out, "lineage_override_audit"


STAGES = [
    _composition,
    _sitedrift,
    _figures,
    _scope_check,
    _lineage_report,
    _retrospective,
    _lineage_override_audit,
]


@pytest.mark.parametrize("stage", STAGES, ids=lambda f: f.__name__.lstrip("_"))
def test_stage_stops_on_a_taxid_the_cache_lacks(stage, tmp_path, capsys):
    run = broken_run(tmp_path)
    capsys.readouterr()
    before = {p for p in tmp_path.rglob("*") if p.is_file()}
    code, _out, name = stage(run, tmp_path)
    err = capsys.readouterr().err
    assert code == 3
    assert f"{name}: stopped before assessing any status" in err
    assert f"{run[4]} ({run[5]} call rows)" in err
    assert "assaywatch taxonomy-topup" in err
    # Nothing new anywhere under tmp_path, whichever path the stage would have written to.
    # The gzip copy `_lineage_report` makes of the calls table is the test's own input.
    written = {p for p in tmp_path.rglob("*") if p.is_file()} - before - {tmp_path / "calls.tsv.gz"}
    assert written == set()
