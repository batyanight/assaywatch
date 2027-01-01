"""The report's rendered output, byte for byte, over the fixture registry.

WHY THIS EXISTS. ROADMAP "Lineage composition over time" step 10 moves the record set the
per-year graph is built from out of `report.assess_as_reported` and `drift.assess` into
shared code, so the composition panel and the graph cannot disagree about which records
exist (decision A, 2026-11-02). That is a refactor of the path that decides published
verdicts, and the only honest guard for such a change is that every byte it renders is
unchanged. Committed BEFORE the refactor, for exactly that reason.

It keeps its value afterwards: any change to the report's surface -- a column, a word, a
rounding -- fails here and has to be acknowledged by regenerating the file.

REGENERATE, having read the diff and meant it:

    UPDATE_GOLDEN=1 pytest tests/test_report_golden.py

and commit the new fixture with the change that moved it.
"""

from __future__ import annotations

import gzip
import os
from datetime import date
from pathlib import Path

import pytest
import yaml

from assaywatch.drift import FOOTPRINT_COLUMNS
from assaywatch.report import build

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
GOLDEN_MD = FIXTURES / "report-golden.md"
GOLDEN_HTML = FIXTURES / "report-golden.html"
GOLDEN_UNREVIEWED_MD = FIXTURES / "report-golden-unreviewed.md"
GOLDEN_UNREVIEWED_HTML = FIXTURES / "report-golden-unreviewed.html"
UNREVIEWED = "Unreviewed: literature-mined, not checked by a curator"

#: The three fixture entries, with a deposit history each that exercises a different
#: verdict: Encephalitozoon declines sharply, Aparavirus holds, and the Enterovirus round
#: has too few records to judge. Fixed years and calls, so the render is deterministic.
_HISTORY = {
    "Encephalitozoon_cuniculi_PTP_Xiao_2001": (
        [(2018, "detect")] * 20 + [(2025, "detect")] * 6 + [(2025, "fail")] * 24
    ),
    "Aparavirus_apisacutum_capsid_Rossi_2024": (
        [(2019, "detect")] * 18 + [(2025, "detect")] * 17 + [(2025, "reduced")] * 3
    ),
    "Enterovirus_5UTR_VP4_VP2_Wray_2016_round1": [(2024, "detect")] * 3 + [(2025, "no_amplicon")] * 2,
}


def _inputs(tmp_path: Path, footprints: bool = False) -> tuple[Path, Path]:
    """Fixture calls and archive metadata on disk; returns (calls path, retrieved dir)."""
    retrieved = tmp_path / "retrieved"
    rows = [("assay_id", "record_id", "call")]
    if footprints:
        # Binding-site footprints, so the duplication check can confirm a flag: each failing
        # record has a mismatch pattern of its own, each detected one is clean.
        rows = [(*rows[0], "fwd_penalty", "rev_penalty", *FOOTPRINT_COLUMNS)]
    meta: dict[int, list[tuple[str, ...]]] = {}
    n = 0
    for assay_id, history in _HISTORY.items():
        taxid = yaml.safe_load((FIXTURES / "registry" / f"{assay_id}.yaml").read_text())["target"]["taxid"]
        for year, call in history:
            acc = f"AB{n:05d}"
            n += 1
            row = (assay_id, f"{acc}.1", call)
            if footprints and call in ("detect", "fail", "reduced"):
                mm = (str(1 + n % 5), str(1 + (n // 5) % 5), "") if call == "fail" else (str(6 + n), "", "")
                row += ("0", "0", *mm, "0", "0", "0")
            elif footprints:
                row += ("",) * 8
            rows.append(row)
            meta.setdefault(int(taxid), []).append(
                (str(n), acc, f"{year}-03-01", f"{year}-03-01", "500", f"Fixture organism {year} clone {n}")
            )
    for taxid, lines in meta.items():
        group = retrieved / str(taxid)
        group.mkdir(parents=True, exist_ok=True)
        with gzip.open(group / "2026-10-03.meta.tsv.gz", "wt") as fh:
            fh.write(
                "uid\taccession\tcreated\tupdated\tlength\ttitle\ttaxid\n"
            )  # empty taxid cells: no record has one, and the guard (#30) needs the column or full sidecar coverage
            for line in lines:
                fh.write("\t".join(line) + "\t\n")
    calls_path = tmp_path / "2026-11-01" / "calls.tsv"
    calls_path.parent.mkdir(parents=True)
    calls_path.write_text("\n".join("\t".join(r) for r in rows) + "\n")
    return calls_path, retrieved


def _render(
    tmp_path: Path, tier: str | None = None, footprints: bool = False, registry: Path = FIXTURES / "registry"
) -> tuple[str, str]:
    calls_path, retrieved = _inputs(tmp_path, footprints)
    # The pipeline's taxonomy top-up record (#101); the report reads its count for one line.
    (calls_path.parent / "taxonomy-topup.json").write_text(
        '{"run_date": "2026-11-01", "asked": 2, "placed": 2, "merged": {}, "deleted": []}'
    )
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text())
    # `lineage.taxid_backfill` names a gitignored file under data/retrieved. Left alone, the
    # render depended on whether this machine held it: the lineage sections appear only when
    # the map has entries, so the fixture passed locally and failed in CI on 2026-11-04.
    backfill = tmp_path / "backfill.tsv.gz"
    with gzip.open(backfill, "wt") as fh:
        fh.write("accession\ttaxid\nZZ99999\t9\n")
    cfg["lineage"]["taxid_backfill"] = str(backfill)
    if tier is not None:
        cfg["tier"] = tier
    md, page, _drifts, _nests = build(
        calls_path,
        registry,
        retrieved,
        cfg,
        run_date="2026-11-01",
        today=date(2026, 11, 1),
    )
    return md, page


def test_the_report_renders_the_same_bytes_as_the_committed_fixture(tmp_path):
    md, page = _render(tmp_path)
    if os.environ.get("UPDATE_GOLDEN"):
        GOLDEN_MD.write_text(md)
        GOLDEN_HTML.write_text(page)
        pytest.skip("golden fixtures rewritten")
    hint = "\n\nRead the diff; if it is meant, UPDATE_GOLDEN=1 pytest tests/test_report_golden.py"
    assert md == GOLDEN_MD.read_text(), "report.md changed" + hint
    assert page == GOLDEN_HTML.read_text(), "report.html changed" + hint


def test_the_render_does_not_depend_on_where_it_ran(tmp_path):
    """Two renders in different directories must agree, or the fixture above would pin a
    path. The run is deterministic otherwise: `today` and `run_date` are fixed, and
    nothing in the report reads the clock."""
    first = _render(tmp_path / "one")
    second = _render(tmp_path / "two")
    assert first == second


def test_the_unreviewed_tier_renders_the_same_bytes_as_its_committed_fixture(tmp_path):
    """The tier variant: a literature-mined run, labelled in the title and on every assay row."""
    md, page = _render(tmp_path, tier="unreviewed", footprints=True)
    if os.environ.get("UPDATE_GOLDEN"):
        GOLDEN_UNREVIEWED_MD.write_text(md)
        GOLDEN_UNREVIEWED_HTML.write_text(page)
        pytest.skip("golden fixtures rewritten")
    hint = "\n\nRead the diff; if it is meant, UPDATE_GOLDEN=1 pytest tests/test_report_golden.py"
    assert md == GOLDEN_UNREVIEWED_MD.read_text(), "unreviewed report.md changed" + hint
    assert page == GOLDEN_UNREVIEWED_HTML.read_text(), "unreviewed report.html changed" + hint


def test_the_unreviewed_label_is_in_the_title_and_on_every_assay_row(tmp_path):
    md, page = _render(tmp_path, tier="unreviewed", footprints=True)
    assert UNREVIEWED in md.splitlines()[0]
    assert UNREVIEWED in page.split("<h1>")[1].split("</h1>")[0]
    status_rows = [ln for ln in md.splitlines() if ln.startswith("| `") and ln.count("|") >= 10]
    assert status_rows, "the fixture should produce status-table rows"
    assert all(UNREVIEWED in ln for ln in status_rows)


def _mined_registry(tmp_path: Path, extra_flag: str | None = None) -> Path:
    """The fixture entries as `import-tier` writes them: draft, flagged `literature_mined`."""
    out = tmp_path / "tier"
    out.mkdir()
    for src in (FIXTURES / "registry").glob("*.yaml"):
        doc = yaml.safe_load(src.read_text())
        doc["status"] = "draft"
        doc["needs_review"] = [{"flag": "literature_mined", "note": "Mined from the literature by a script."}]
        if extra_flag:
            doc["needs_review"].append({"flag": extra_flag, "note": "A second, real question."})
        (out / src.name).write_text(yaml.safe_dump(doc, sort_keys=False))
    return out


def test_literature_mined_entries_are_scored_and_labelled_in_the_unreviewed_tier(tmp_path):
    """Batya, 2026-12-28 (#41): the tier's point is a status for each mined set. The flag keeps
    an entry out of registry/; it does not withhold its status. Pilot #44 showed every tier
    entry as "not scoreable" before this."""
    md, _page = _render(tmp_path, tier="unreviewed", footprints=True, registry=_mined_registry(tmp_path))
    assert "## Not scoreable" not in md
    status_rows = [ln for ln in md.splitlines() if ln.startswith("| `") and ln.count("|") >= 10]
    assert len(status_rows) >= 2
    assert all(UNREVIEWED in ln for ln in status_rows)


def test_mined_entries_in_a_run_with_no_tier_label_are_refused(tmp_path):
    """A hand-run report on a mined folder without `tier: unreviewed` would score the
    entries with no label; the Snakefile's validate rule never sees that path."""
    with pytest.raises(SystemExit, match="literature_mined"):
        _render(tmp_path, tier=None, footprints=True, registry=_mined_registry(tmp_path))


def _site_drift(tmp_path: Path, tier: str | None, registry: Path) -> tuple[str, str]:
    from assaywatch import sitedrift

    calls_path, retrieved = _inputs(tmp_path, footprints=True)
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text())
    cfg["lineage"]["taxid_backfill"] = None
    cfg["sitedrift"]["min_records_for_position"] = 1  # the fixture has few records per position
    if tier is not None:
        cfg["tier"] = tier
    md, tsv, results = sitedrift.build(calls_path, registry, retrieved, cfg, run_date="2026-11-01")
    assert any(r.positions for r in results), "the fixture should list a drifting assay"
    return md, tsv


def test_site_drift_labels_every_status_in_the_unreviewed_tier(tmp_path):
    """#52: site-drift.md and .tsv printed mined assays' statuses with no label."""
    md, tsv = _site_drift(tmp_path, "unreviewed", _mined_registry(tmp_path))
    assert UNREVIEWED in md.splitlines()[0]
    status_lines = [ln for ln in md.splitlines() if "status **" in ln]
    assert status_lines and all(UNREVIEWED in ln for ln in status_lines)
    header, *rows = [ln.split("\t") for ln in tsv.splitlines()]
    assert header[-1] == "tier_label"
    assert rows and all(len(r) == len(header) and r[-1] == UNREVIEWED for r in rows)


def test_site_drift_of_the_registry_tier_carries_no_label(tmp_path):
    for tier in (None, "registry"):
        md, tsv = _site_drift(tmp_path / str(tier), tier, FIXTURES / "registry")
        assert "Unreviewed" not in md and "Unreviewed" not in tsv
        assert "tier_label" not in tsv


def test_site_drift_refuses_mined_entries_in_a_run_with_no_tier_label(tmp_path):
    with pytest.raises(SystemExit, match="literature_mined"):
        _site_drift(tmp_path, None, _mined_registry(tmp_path))


def _figures(tmp_path: Path, tier: str | None, registry: Path) -> dict[str, str]:
    from assaywatch import figures

    calls_path, retrieved = _inputs(tmp_path, footprints=True)
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text())
    cfg["lineage"]["taxid_backfill"] = None
    cfg["sitedrift"]["min_records_for_position"] = 1  # the fixture has few records per position
    if tier is not None:
        cfg["tier"] = tier
    return figures.build(calls_path, registry, retrieved, cfg, run_date="2026-11-01")


def test_every_figure_output_of_the_unreviewed_tier_carries_the_label(tmp_path):
    """#59: the plots colour and title by status, and said nothing about the tier."""
    out = _figures(tmp_path, "unreviewed", _mined_registry(tmp_path))
    page = out["figures.html"]
    assert UNREVIEWED in page.split("<title>")[1].split("</title>")[0]
    assert UNREVIEWED in page.split("<h1>")[1].split("</h1>")[0]
    # matplotlib draws text as paths and leaves the string in a comment beside them.
    assert "Detection against threshold" in out["forest.svg"] and UNREVIEWED in out["forest.svg"]
    assert "Detection penalty" in out["site-positions.svg"] and UNREVIEWED in out["site-positions.svg"]


def test_the_figures_of_the_registry_tier_carry_no_label(tmp_path):
    plain = _figures(tmp_path / "none", None, FIXTURES / "registry")
    named = _figures(tmp_path / "named", "registry", FIXTURES / "registry")
    assert plain == named
    assert not any("Unreviewed" in text for text in plain.values())


def test_another_open_flag_still_withholds_a_tier_entrys_status(tmp_path):
    md, _page = _render(
        tmp_path, tier="unreviewed", footprints=True, registry=_mined_registry(tmp_path, "do_not_use")
    )
    assert "## Not scoreable" in md and "do_not_use" in md


def test_the_registry_tier_carries_no_label(tmp_path):
    for tier in (None, "registry"):
        md, page = _render(tmp_path / str(tier), tier=tier)
        assert "Unreviewed" not in md and "Unreviewed" not in page


def test_the_unreviewed_label_is_on_every_start_here_row_in_both_renders(tmp_path):
    md, page = _render(tmp_path, tier="unreviewed", footprints=True)
    start = md.split("## Start here")[1].split("\n## ")[0]
    rows = [ln for ln in start.splitlines() if ln.startswith("| `")]
    assert rows, "the tier fixture should have a Start here row"
    assert all(UNREVIEWED in ln for ln in rows)
    table = page.split("id='start-here'")[1].split("</table>")[0]
    cells = table.split("<tr>")[2:]
    assert cells and all(UNREVIEWED in c for c in cells)


def test_the_registry_start_here_rows_carry_no_label(tmp_path):
    md, page = _render(tmp_path, footprints=True)
    assert "## Start here" in md and "Unreviewed" not in md and "Unreviewed" not in page


def _strip_taxid_column(retrieved: Path) -> list[str]:
    """Rewrite every fixture archive as production holds the old ones: no `taxid` column.
    Returns the accessions, so a test can write a sidecar that covers some or all of them."""
    accessions = []
    for path in sorted(retrieved.rglob("*.meta.tsv.gz")):
        with gzip.open(path, "rt") as fh:
            rows = [ln.rstrip("\n").split("\t")[:-1] for ln in fh]
        with gzip.open(path, "wt") as fh:
            fh.writelines("\t".join(r) + "\n" for r in rows)
        accessions += [r[1] for r in rows[1:]]
    return accessions


def _build_without_taxid_column(tmp_path: Path, sidecar_rows: int | None) -> None:
    calls_path, retrieved = _inputs(tmp_path)
    accessions = _strip_taxid_column(retrieved)
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text())
    backfill = tmp_path / "backfill.tsv.gz"
    with gzip.open(backfill, "wt") as fh:
        fh.write("accession\ttaxid\n")
        fh.writelines(f"{a}\t562\n" for a in sorted(accessions)[:sidecar_rows])
    cfg["lineage"]["taxid_backfill"] = str(backfill)
    build(calls_path, FIXTURES / "registry", retrieved, cfg, run_date="2026-11-01", today=date(2026, 11, 1))


def test_a_partial_backfill_stops_the_report_when_archives_have_no_taxid_column(tmp_path):
    """#30: production archives older than #33 carry no `taxid` column, and the 2026-10-18
    sidecar held no `GCA_` row. Only the unit tests covered that path end to end; without the
    guard those records silently lost their taxids and 25 statuses moved."""
    with pytest.raises(FileNotFoundError, match=r"lacks \d+ accession"):
        _build_without_taxid_column(tmp_path, sidecar_rows=5)


def test_a_complete_backfill_lets_the_report_build_when_archives_have_no_taxid_column(tmp_path):
    _build_without_taxid_column(tmp_path, sidecar_rows=None)
