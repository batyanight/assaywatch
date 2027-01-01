"""The Snakefile's rerun triggers: which files each rule depends on, and that editing them reruns it.

The failure these guard against is silent. A rule that does not notice an edit to
the code it runs leaves yesterday's results in place and the next report looks
fine. It happened twice already (schema.py and validate.py missing from the
screening list; collect_calls losing its trigger when its logic moved into a
module), so the list of files is now derived from the imports rather than kept by
hand, and the wiring is checked here.

Three layers, because each catches something the others cannot:

- `assaywatch.triggers` on a synthetic package: the import walk itself;
- the real package and the Snakefile text: the facts that were once wrong, and that
  every rule that runs a module hashes it;
- real Snakemake, where it is installed: that an edit actually lists the rule for
  rerun. Skipped without it (CI installs only the package), but it is the only
  layer that tests Snakemake's behaviour rather than our reading of it.
"""

from __future__ import annotations

import gzip
import os
import re
import shutil
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

from assaywatch.cli import STAGES
from assaywatch.triggers import direct_imports, import_closure, source_names

ROOT = Path(__file__).resolve().parents[1]
SNAKEFILE = (ROOT / "Snakefile").read_text()
# One date for the whole module, so the planted tree and every Snakemake call agree on it.
# (The Snakefile still reads the clock itself for the run record's name, so a run spanning
# midnight could disagree; these tests take seconds, not hours.)
TODAY = date.today().isoformat()


# --------------------------------------------------------------------------
# The import walk
# --------------------------------------------------------------------------


@pytest.fixture
def package(tmp_path):
    """a -> b -> c -> d, with every import style, plus an unreachable f and a cycle."""
    files = {
        # top-level `from`, parenthesised multi-line names
        "a": "from assaywatch.b import (\n    x,\n    y,\n)\n",
        # an import made inside a function, as report.py does with load_config
        "b": "def main():\n    from assaywatch.c import load\n    import assaywatch.g\n",
        # `from assaywatch import d, e`: d is a module, e is only a name
        "c": "from assaywatch import d, e\n",
        # a cycle back to a
        "d": "from assaywatch.a import z\n",
        "e": "",  # a module, so `from assaywatch import d, e` reaches it
        "f": "from assaywatch.a import z\n",  # imports into the graph, but nothing imports f
        "g": "",
        # third-party and standard-library imports are not ours
        "h": "import csv\nfrom pathlib import Path\nimport yaml\nfrom assaywatch.g import q\n",
        "i": "# from assaywatch.g import mentioned_in_a_comment\nx = 'from assaywatch.g import in_a_string'\n",
    }
    for name, body in files.items():
        (tmp_path / f"{name}.py").write_text(body)
    return tmp_path


def test_the_walk_follows_every_import_style_and_stops_at_cycles(package):
    assert import_closure("a", package) == {"a", "b", "c", "d", "e", "g"}
    assert source_names("a", package) == ["a.py", "b.py", "c.py", "d.py", "e.py", "g.py"]


def test_only_modules_that_exist_in_the_package_count(package):
    assert direct_imports("h", package) == {"g"}  # csv, pathlib and yaml are not assaywatch's
    (package / "g.py").unlink()
    assert direct_imports("h", package) == set()


def test_a_name_imported_from_the_package_that_is_not_a_module_is_ignored(package):
    (package / "e.py").unlink()
    assert "e" not in import_closure("c", package)


def test_a_comment_or_string_mentioning_an_import_is_not_one(package):
    assert direct_imports("i", package) == set()


@pytest.mark.parametrize(
    "source, expected",
    [
        (
            "from assaywatch import (\n    b,\n    c,\n)\n",
            {"b", "c"},
        ),  # what the project's formatter produces
        ("from assaywatch import b as renamed\n", {"b"}),
        ("from assaywatch import b, c as d, e\n", {"b", "c", "e"}),
        ("import assaywatch.b, assaywatch.c\n", {"b", "c"}),
        ("import assaywatch.b as bee\n", {"b"}),
        ("from . import b, c\n", {"b", "c"}),
        ("from .b import thing\n", {"b"}),
        ("from assaywatch.b.sub import thing\n", {"b"}),
        ("def f():\n    if True:\n        from assaywatch.b import x\n", {"b"}),
        ("try:\n    import assaywatch.b\nexcept ImportError:\n    pass\n", {"b"}),
        ("import assaywatch\n", set()),
        ("from assaywatch import *\n", set()),
        ("from other import b\nimport b_not_ours\n", set()),
        ('"""from assaywatch.b import x"""\nx = """\nfrom assaywatch.c import y\n"""\n', set()),
    ],
    ids=[
        "parenthesised",
        "as",
        "comma-and-as",
        "import-comma",
        "import-as",
        "relative-from-dot",
        "relative-module",
        "submodule",
        "nested-in-function",
        "try-block",
        "bare-package",
        "star",
        "someone-elses",
        "docstring-and-multiline-string",
    ],
)
def test_every_form_of_import_the_project_uses_or_its_formatter_produces(tmp_path, source, expected):
    """The first walk matched text and missed the parenthesised form `ruff format` writes
    for any long import, plus `as`, relative imports and the second name in a comma list:
    each a dependency dropped silently, so an edit reran nothing. It reads the syntax tree now."""
    for name in "bcde":
        (tmp_path / f"{name}.py").write_text("")
    (tmp_path / "a.py").write_text(source)
    assert direct_imports("a", tmp_path) == expected


def test_a_module_that_does_not_parse_fails_loudly(tmp_path):
    (tmp_path / "a.py").write_text("def broken(:\n")
    with pytest.raises(SyntaxError):
        direct_imports("a", tmp_path)


def test_a_module_not_reachable_from_the_start_is_not_included(package):
    assert "f" not in import_closure("a", package)
    assert import_closure("f", package) >= {"f", "a", "b", "c", "d", "e", "g"}


def test_walk_reads_nested_imports_in_the_real_package():
    """report.py imports score.py only inside main(), which is the case that
    motivates following indented imports."""
    assert "score" in direct_imports("report")
    assert "score.py" in source_names("report")


# --------------------------------------------------------------------------
# The facts that were wrong, and the wiring
# --------------------------------------------------------------------------


def test_screening_depends_on_the_two_files_the_hand_kept_list_missed():
    names = source_names("screen")
    assert "schema.py" in names and "validate.py" in names
    assert "screen.py" in names and "score.py" in names


def test_the_report_depends_on_the_drift_code():
    assert {"report.py", "drift.py", "degeneracy.py", "schema.py"} <= set(source_names("report"))


def test_collect_depends_on_its_own_module_and_the_signature_convention():
    """And on nothing else — above all not on screen.py.

    `collect` reads the signature a screen stores beside itself, so it shares
    that path convention with the writer. The convention lives in its own
    module (assaywatch/signature.py) precisely so this list stays short:
    importing it from screen.py instead pulled score.py, schema.py and nine
    more into collect's closure, which would re-trigger `collect_calls` on
    every scoring edit. The reverse — screen importing collect — is worse
    still, and would rescreen all 316 archives whenever collect.py changed.
    """
    assert sorted(source_names("collect")) == ["collect.py", "signature.py"]
    assert "screen.py" not in source_names("collect")
    assert "score.py" not in source_names("collect")
    # And the writer carries it too, or the two would be keeping separate conventions.
    assert "signature.py" in source_names("screen")


def rule_blocks(text: str) -> dict[str, str]:
    """{rule name: its text} for every rule and checkpoint in a Snakefile."""
    parts = re.split(r"^(?:rule|checkpoint)[ \t]+(\w+):", text, flags=re.M)
    return {parts[i]: parts[i + 1] for i in range(1, len(parts), 2)}


def test_the_screening_code_list_is_derived_not_hand_kept():
    assert re.search(r'^_CODE = source_names\("screen"\)$', SNAKEFILE, re.M)


@pytest.mark.parametrize(
    "rule, module, uses",
    [
        ("collect_calls", "collect", "_COLLECT_CODE"),
        ("report", "report", '_REPORT_PARAMS["code"]'),
        ("degeneracy_table", "degeneracy", '_DEGENERACY_PARAMS["code"]'),
        ("site_drift", "sitedrift", '_SITEDRIFT_PARAMS["code"]'),
        ("figures", "figures", '_FIGURES_PARAMS["code"]'),
        ("composition", "composition_build", '_COMPOSITION_PARAMS["code"]'),
    ],
)
def test_every_downstream_rule_carries_a_hash_of_its_code_as_a_param(rule, module, uses):
    """These rules run a module, so Snakemake sees none of their code. `params`
    is the only thing that reruns them when the module is edited."""
    block = rule_blocks(SNAKEFILE)[rule]
    assert "params:" in block and uses in block, f"{rule} does not hash {module}"
    assert f'source_names("{module}")' in SNAKEFILE


# `assaywatch <stage>` in a rule's shell string, for the stages the CLI knows.
_STAGE_CALL = r"\bassaywatch (" + "|".join(re.escape(n) for n in STAGES) + r")\b"


def test_every_rule_that_runs_an_assaywatch_module_is_accounted_for():
    """A new rule that calls `assaywatch x` must either hash x or say,
    here, why not. retrieve is exempt on purpose: its params are the groups asked
    for, because refetching on a code edit would hit NCBI for nothing; validate is
    exempt because it only gates the run."""
    exempt = {
        "retrieve": "refetching on a code edit costs NCBI calls",
        "validate": "gates the run; no output",
    }
    hashed = {
        "screen_archive": "screen",
        "report": "report",
        "degeneracy_table": "degeneracy",
        "site_drift": "sitedrift",
        "lineage_analysis": "lineage_report",
        "figures": "figures",
        # The one stage whose name is not its module's: `assaywatch composition` runs
        # `composition_build`, the producer, while `composition` is the model and the file
        # formats that every consumer reads (see composition_build's docstring). The
        # module below comes from `cli.resolve`, so this test asks the CLI rather than
        # assuming the two always coincide.
        "composition": "composition_build",
        # retrieval_coverage runs `assaywatch retrieve` but is NOT the `retrieve` rule and
        # is not exempt with it: it only counts (`--year-counts`, retmax=0), so a code edit
        # costs one cheap esearch per year rather than a refetch, and it hashes
        # source_names("retrieve") like any other downstream rule.
        "retrieval_coverage": "retrieve",
        "refseq_twins": "refseq_twins",
        "taxonomy_topup": "taxonomy_topup",
    }
    from assaywatch.cli import resolve

    for rule, block in rule_blocks(SNAKEFILE).items():
        for stage in re.findall(_STAGE_CALL, block):
            resolved = resolve(stage) or ""
            module = resolved.rsplit(".", 1)[-1] or stage.replace("-", "_")
            assert rule in exempt or hashed.get(rule) == module, (
                f"rule {rule!r} runs assaywatch.{module} but nothing hashes it: add a params hash "
                "(see _package_hash in the Snakefile) or exempt it here with a reason"
            )


# --------------------------------------------------------------------------
# Real Snakemake
# --------------------------------------------------------------------------


def _snakemake(tree: Path, *args: str) -> subprocess.CompletedProcess:
    """Run Snakemake in `tree` with that copy of the package first on the path.

    The rules shell out to `python -m assaywatch...`, so `python` has to be this
    interpreter, and `assaywatch` has to be the tree's copy, not the checkout's.
    """
    today = TODAY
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
            "2",
            "--config",
            "email=t@example.org",
            f"run_date={today}",
            *args,
        ],
        cwd=tree,
        capture_output=True,
        text=True,
        env=env,
        # A stage that hangs should fail this tier, not hold it open for a day.
        timeout=1800,
    )


def _planned(result: subprocess.CompletedProcess) -> set[str]:
    """Rules listed to run in a dry-run, minus the `all` target.

    A dry run that CRASHED lists nothing, which would read as "nothing to do" and pass
    every case that expects an empty set, so it must have succeeded.
    """
    assert result.returncode == 0, result.stdout[-1500:] + result.stderr[-1500:]
    return set(re.findall(r"^(?:local)?(?:rule|checkpoint) (\w+):", result.stdout, flags=re.M)) - {"all"}


@pytest.fixture(scope="module")
def tree(tmp_path_factory):
    """A copy of the pipeline with one real archive planted and a full run done, offline.

    The retrieval checkpoint is satisfied by a planted run record (its output) written
    after `.registry-valid`, exactly what a day's earlier run leaves behind.
    """
    pytest.importorskip("snakemake")
    t = tmp_path_factory.mktemp("pipeline")
    for name in ("Snakefile", "config.yaml"):
        shutil.copy(ROOT / name, t / name)
    shutil.copytree(ROOT / "assaywatch", t / "assaywatch", ignore=shutil.ignore_patterns("__pycache__"))
    # This tree does a REAL run, and `retrieval_coverage` is the one rule in it with no planted
    # output, so unpatched it counted the whole registry on NCBI: three runs of this file sat
    # for 17 hours on 2026-11-03/04. The tree's copy gets a transport that refuses, which is
    # the path `year_counts` takes offline, so the rule still runs and still writes its file.
    with (t / "assaywatch" / "retrieve.py").open("a") as fh:
        fh.write(
            "\n\ndef http_transport(email, api_key, timeout=60):\n"
            "    def refuse(*args, **kwargs):\n"
            '        raise OSError("the trigger tests do not reach NCBI")\n'
            "    return refuse\n"
        )
    shutil.copytree(ROOT / "registry", t / "registry")
    (t / "docs").mkdir()
    shutil.copy(ROOT / "docs" / "taxonomy-cache.json.gz", t / "docs")  # the report's scope tree

    from assaywatch.retrieve import targets_from_registry

    groups = targets_from_registry([t / "registry"], {})
    taxid, group = next(k for k in sorted(groups) if k[1] == "all")
    archive = t / "data" / "retrieved" / str(taxid) / group
    archive.mkdir(parents=True)
    fixtures = (ROOT / "tests" / "fixtures" / "records.fasta").read_bytes()
    with gzip.open(archive / "2026-10-04.fasta.gz", "wb") as fh:
        fh.write(fixtures)
    # The synthetic records have no metadata, so give lineage_analysis the taxid
    # sidecar a real retrieval leaves behind; without it the resolved-share guard
    # (rightly) refuses to write lineage.md and the whole run fails.
    ids = [line[1:].split()[0] for line in fixtures.decode().splitlines() if line.startswith(">")]
    with gzip.open(t / "data" / "retrieved" / ".meta.taxid.backfill.tsv.gz", "wt") as fh:
        fh.write("accession\ttaxid\n" + "".join(f"{i}\t{taxid}\n" for i in ids))

    today = TODAY
    (t / "results" / today).mkdir(parents=True)
    (t / "results" / today / ".registry-valid").touch()
    (t / "data" / "retrieved" / "runs").mkdir(parents=True)
    (t / "data" / "retrieved" / "runs" / f"{today}.json").write_text("{}")

    first = _snakemake(t)
    assert first.returncode == 0, first.stdout[-2000:] + first.stderr[-2000:]
    again = _snakemake(t, "-n")
    assert again.returncode == 0 and not _planned(again), "a finished tree should have nothing to do"
    return t


def _edited(tree: Path, relative: str, new_text):
    """Apply `new_text(old)` to a file and return a function that puts it back."""
    path = tree / relative
    old = path.read_text()
    new = new_text(old)
    assert new != old, f"the edit to {relative} changed nothing, so the test below would prove nothing"
    path.write_text(new)
    return lambda: path.write_text(old)


@pytest.mark.parametrize(
    "relative, edit, expected",
    [
        # logic moved out of a run: block must still rerun it, and what follows it
        (
            "assaywatch/collect.py",
            lambda s: s + "\n# edited\n",
            {
                "collect_calls",
                "refseq_twins",  # follows the calls table, so the map is never older than it
                "report",
                "lineage_analysis",
                "site_drift",
                "figures",
                "composition",
            },
        ),
        # site_drift selects assays by drift status, so it imports drift.py and report.py
        # figures imports drift.py and report.py (shared colours/constants, its own
        # drift + site assessment), so editing either re-renders the figures too.
        # lineage_analysis joined drift.py's set on 2026-10-27: lineage_report.py reads
        # drift.reduced_not_detected_ids so lineage.md counts a detection per chemistry
        # the way the verdict does, which makes drift.py a real input of that rule.
        (
            "assaywatch/drift.py",
            lambda s: s + "\n# edited\n",
            {"report", "site_drift", "figures", "lineage_analysis", "composition"},
        ),
        # report.py joined lineage_analysis's set again on 2026-11-03, and through a
        # different mechanism than before: lineage.md's cluster section reads
        # composition.json, and the composition stage imports report.py for
        # `assessment_inputs` and `load_calls_as_reported` -- the sharing decision A asked
        # for, so that the panel under a graph is built from the records the graph counts.
        # So this is a DATA dependency now, not the stray import the module split removed:
        # a change to report.py can change composition.json, which can change lineage.md.
        (
            "assaywatch/report.py",
            lambda s: s + "\n# edited\n",
            {"report", "site_drift", "figures", "composition", "lineage_analysis"},
        ),
        # schema.py and validate.py once rescreened nothing
        (
            "assaywatch/schema.py",
            lambda s: s + "\n# edited\n",
            {
                "retrieval_coverage",  # `retrieve` loads the registry through this module
                "taxonomy_topup",  # it reads the registry's target taxids through `registry`
                "screen_archive",
                "degeneracy_table",
                "collect_calls",
                "refseq_twins",
                "report",
                "lineage_analysis",
                "site_drift",
                "figures",
                "composition",
            },
        ),
        (
            "assaywatch/validate.py",
            lambda s: s + "\n# edited\n",
            {
                "retrieval_coverage",  # `retrieve` loads the registry through this module
                "screen_archive",
                "degeneracy_table",
                "collect_calls",
                "refseq_twins",
                "report",
                "lineage_analysis",
                "site_drift",
                "figures",
                "composition",
            },
        ),
        # a module no rule runs or imports reruns nothing
        ("assaywatch/site_svg.py", lambda s: s + "\n# edited\n", set()),
        # a drift setting reaches the report and nothing upstream of it
        (
            "config.yaml",
            lambda s: s.replace("min_records_for_coverage: 10", "min_records_for_coverage: 11"),
            # composition hashes the drift block too: it reads the records the graph is
            # built from, and the window and the scope filter decide which those are.
            {"report", "site_drift", "figures", "composition", "lineage_analysis"},
        ),
        # the per-lineage check can override a verdict, so the report reads it too
        (
            "config.yaml",
            lambda s: s.replace("min_records_per_lineage: 30", "min_records_per_lineage: 31"),
            {"report", "site_drift", "lineage_analysis", "figures"},
        ),
        # a degeneracy tier is read by the screens too, so it reaches everything downstream of them
        (
            "config.yaml",
            lambda s: s.replace("[128, moderate]", "[100, moderate]"),
            {
                "screen_archive",
                "degeneracy_table",
                "collect_calls",
                "refseq_twins",
                "report",
                "lineage_analysis",
                "site_drift",
                "figures",
                "composition",
            },
        ),
    ],
    ids=[
        "collect.py",
        "drift.py",
        "report.py",
        "schema.py",
        "validate.py",
        "unrelated module",
        "drift config",
        "lineage config",
        "degeneracy config",
    ],
)
@pytest.mark.slow
def test_an_edit_reruns_exactly_the_rules_that_depend_on_it(tree, relative, edit, expected):
    restore = _edited(tree, relative, edit)
    try:
        assert _planned(_snakemake(tree, "-n")) == expected
    finally:
        restore()
    assert not _planned(_snakemake(tree, "-n")), "restoring the file should leave nothing to do"


@pytest.mark.slow
def test_editing_an_assay_nothing_screens_still_refreshes_the_degeneracy_table_and_report(tree):
    """degeneracy.tsv and the report read every assay, and neither names the
    registry as an input. Before they hashed it, only an added or removed file
    (which changes the directory's mtime) reran them."""
    from assaywatch.retrieve import targets_from_registry

    groups = targets_from_registry([tree / "registry"], {})
    planted = next((tree / "data" / "retrieved").glob("[0-9]*"))  # the one group with an archive
    screened = groups[(int(planted.name), next(planted.iterdir()).name)]["assays"]
    outside = next(p for p in sorted((tree / "registry").glob("*.yaml")) if p.stem not in screened)
    restore = _edited(tree, f"registry/{outside.name}", lambda s: s + "\n# edited\n")
    try:
        assert _planned(_snakemake(tree, "-n")) == {
            "degeneracy_table",
            "report",
            "site_drift",
            "lineage_analysis",
            "figures",
            # composition reads every assay too -- its window shape, its oligos and its
            # design year all come from the entry -- and names no registry input either.
            "composition",
            # an entry's query decides what is counted, and this rule hashes the registry.
            "retrieval_coverage",
        }
    finally:
        restore()


def test_the_retrieve_rule_hashes_the_settings_a_genome_is_cut_with():
    """Changing one of them has to rerun retrieval or `asm` archives stay cut at the old
    settings. (Not testable under Snakemake offline: the planted run record gives the rule
    no recorded params to differ from, and running it needs NCBI.)"""
    block = rule_blocks(SNAKEFILE)["retrieve"]
    assert "cut=" in block and "cut_parameters(config)" in block, block
    assert "from assaywatch.assemblies import cut_parameters" in SNAKEFILE


@pytest.mark.slow
def test_the_snakefile_refuses_to_run_without_a_contact_address(tree):
    """No `--config email=` and no address on disk: refuse, do not invent one.

    `EMAIL = config.get("email")` alone interpolated the literal string "None"
    into the retrieve command, and `retrieve.py`'s `--email` is `required=True`
    so argparse accepted it — NCBI was told the caller's contact was "None". The
    address exists so NCBI can warn a caller before blocking the IP, and a
    blocked IP affects everyone at the institution, so inventing one is worse
    than failing. This asserts at parse time, which is where it must happen: a
    run that cannot identify itself should not reach the first request.
    """
    pytest.importorskip("snakemake")
    env = {
        **os.environ,
        "PYTHONPATH": str(tree),
        "PATH": f"{Path(sys.executable).parent}{os.pathsep}{os.environ.get('PATH', '')}",
    }
    # The fallback reads $ASSAYWATCH_EMAIL then <root>/.secrets/email; `tree` is
    # a fresh copy with no .secrets, so clearing the variable leaves neither.
    env.pop("ASSAYWATCH_EMAIL", None)
    r = subprocess.run(
        [sys.executable, "-m", "snakemake", "-n"],
        cwd=tree,
        capture_output=True,
        text=True,
        env=env,
    )
    assert r.returncode != 0
    out = r.stdout + r.stderr
    assert "No contact address" in out
    # And it must not have reached the point of building a command with "None".
    assert "--email None" not in out


@pytest.mark.slow
def test_the_snakefile_accepts_an_address_from_the_environment(tree):
    """The documented fallback has to work, or the check above just blocks every run."""
    pytest.importorskip("snakemake")
    env = {
        **os.environ,
        "PYTHONPATH": str(tree),
        "PATH": f"{Path(sys.executable).parent}{os.pathsep}{os.environ.get('PATH', '')}",
        "ASSAYWATCH_EMAIL": "someone@example.org",
    }
    r = subprocess.run(
        [sys.executable, "-m", "snakemake", "-n"],
        cwd=tree,
        capture_output=True,
        text=True,
        env=env,
    )
    assert r.returncode == 0, (r.stdout[-1200:], r.stderr[-1200:])
    assert "No contact address" not in r.stdout + r.stderr


def _snakemake_as_typed(tree: Path, *argv: str) -> subprocess.CompletedProcess:
    """Run Snakemake in `tree` with exactly `argv`, in the order a user would type it.

    `_snakemake` puts its own `--config` first, which is fine for flags but not for
    targets or a second `--config`: `--config` takes every following word up to the
    next flag, so where a target sits on the command line decides what it is.
    """
    env = {
        **os.environ,
        "PYTHONPATH": str(tree),
        "PATH": f"{Path(sys.executable).parent}{os.pathsep}{os.environ.get('PATH', '')}",
    }
    return subprocess.run(
        [sys.executable, "-m", "snakemake", *argv],
        cwd=tree,
        capture_output=True,
        text=True,
        env=env,
        timeout=1800,
    )


@pytest.mark.slow
def test_a_new_run_date_is_refused_while_the_previous_run_has_no_report(tree):
    """The 2026-11-17 launch on the Air, as a test. The Air half of 2026-11-15 had
    succeeded, which clears the pin, and a launch with no `run_date` pinned a new date
    and ran a whole new run. Now it refuses, and `new_run=1` says the new run is meant."""
    yesterday = (date.fromisoformat(TODAY) - timedelta(days=1)).isoformat()
    unfinished = tree / "results" / yesterday
    unfinished.mkdir()
    try:
        refused = _snakemake_as_typed(tree, "-n", "--cores", "2", "--config", "email=t@example.org")
        assert refused.returncode != 0
        out = refused.stdout + refused.stderr
        assert yesterday in out and "new_run=1" in out, out[-1500:]

        meant = _snakemake_as_typed(
            tree, "-n", "--cores", "2", "--config", "email=t@example.org", "new_run=1"
        )
        assert meant.returncode == 0, meant.stdout[-1500:] + meant.stderr[-1500:]

        # Naming the date, as the Mac half does, is never a new run and needs no flag.
        named = _snakemake_as_typed(
            tree, "-n", "--cores", "2", "--config", "email=t@example.org", f"run_date={TODAY}"
        )
        assert named.returncode == 0, named.stdout[-1500:] + named.stderr[-1500:]
    finally:
        shutil.rmtree(unfinished)


@pytest.mark.slow
def test_the_documented_mac_half_plans_exactly_the_three_rules_the_air_left_out(tree, tmp_path):
    """The Mac half of a split run (docs/running-the-pipeline.md, "Mac half").

    The tree's run folder is put in the state the Air half leaves: everything but
    `composition`'s outputs, `lineage.md` and the report. On Snakemake 9.27 the
    command as first documented, with no targets, planned nothing ("Nothing to be
    done"), probably because `--allowed-rules` also excludes `rule all`. Naming the
    two final files as targets, BEFORE `--config`, plans exactly the three rules.
    If the second assertion ever fails, Snakemake has changed how `--allowed-rules`
    treats `rule all`, and the targets in the guide are no longer strictly needed.
    """
    # As the Mac sees the Air's run: copies under `-air` names, and no `.snakemake/`, so
    # Snakemake holds no metadata for any of these files and judges them by mtime alone.
    half = tmp_path / "half"
    shutil.copytree(tree, half, symlinks=True, ignore=shutil.ignore_patterns(".snakemake"))
    (half / "data" / "retrieved").rename(half / "data" / "retrieved-air")
    (half / "results").rename(half / "results-air")
    run = Path("results-air") / TODAY
    for name in ("composition.json", "composition.tsv", "lineage.md", "report.html", "report.md"):
        (half / run / name).unlink(missing_ok=True)
    allowed = ["--allowed-rules", "composition", "lineage_analysis", "report"]
    config = [
        "--config",
        f"run_date={TODAY}",
        "retrieved_dir=data/retrieved-air",
        "results_dir=results-air",
        "email=t@example.org",
    ]

    documented = _snakemake_as_typed(
        half, "-n", f"{run}/report.html", f"{run}/lineage.md", "--cores", "4", *allowed, *config
    )
    assert _planned(documented) == {"composition", "lineage_analysis", "report"}

    without_targets = _snakemake_as_typed(half, "-n", "--cores", "4", *allowed, *config)
    assert _planned(without_targets) == set()


@pytest.mark.slow
def test_the_dry_run_plans_the_top_up_after_retrieve_and_before_every_assessing_rule(tree):
    """`snakemake -n` lists jobs in the order they would run. Retrieval is forced so it is planned."""
    r = _snakemake(tree, "-n", "--forcerun", "retrieve")
    assert r.returncode == 0, r.stdout[-1500:] + r.stderr[-1500:]
    order = re.findall(r"^(?:local)?(?:rule|checkpoint) (\w+):", r.stdout, flags=re.M)
    assert "taxonomy_topup" in order, r.stdout[-1500:]
    at = order.index("taxonomy_topup")
    assert order.index("retrieve") < at
    for rule in ("site_drift", "figures", "composition", "report", "lineage_analysis"):
        assert at < order.index(rule), (rule, order)


@pytest.mark.slow
def test_the_real_run_wrote_the_run_record_with_its_keys(tree):
    import json

    doc = json.loads((tree / "results" / TODAY / "taxonomy-topup.json").read_text())
    assert set(doc) == {"run_date", "cache", "topup", "asked", "placed", "merged", "deleted"}
    assert "Taxonomy top-up:" in (tree / "results" / TODAY / "report.md").read_text()
