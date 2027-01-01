"""`report.called_taxids` counts call rows per taxid, the way the report reads a row's taxid.

It is the count the taxonomy placement check (assaywatch#94) is given, so it must cover
every call row whatever the assay, window or date, and must not decide what a taxid
means: a merged-away id is counted under the id the record carries, and the taxonomy
follows the merge afterwards (`Taxonomy.canonical`, `Taxonomy.holds`).
"""

from __future__ import annotations

from collections import Counter

from assaywatch.report import called_taxids


def _row(record_id: str, assay_id: str = "A1", call: str = "detect") -> dict:
    return {"record_id": record_id, "assay_id": assay_id, "call": call, "window": "all"}


def test_rows_are_counted_per_taxid_across_assays_calls_and_windows():
    calls = [
        _row("X1", "A1", "detect"),
        _row("X2", "A1", "fail"),
        _row("X1", "A2", "detect"),  # same record under a second assay: a second call row
        _row("Y1", "A2", "reduced"),
        {**_row("Y2", "A3"), "window": "recent"},
    ]
    taxids = {"X1": 100, "X2": 100, "Y1": 200, "Y2": 200}
    assert called_taxids(calls, taxids) == Counter({100: 3, 200: 2})


def test_a_version_suffix_falls_back_to_the_unversioned_accession():
    taxids = {"MN1": 100, "MN2.1": 300}
    calls = [_row("MN1.2"), _row("MN2.1")]
    assert called_taxids(calls, taxids) == Counter({100: 1, 300: 1})


def test_a_merged_away_taxid_is_counted_under_the_id_the_record_carries():
    # 11232 was merged into 3052342 by NCBI; following the merge is the taxonomy's job.
    taxids = {"OLD": 11232, "NEW": 3052342}
    assert called_taxids([_row("OLD"), _row("NEW")], taxids) == Counter({11232: 1, 3052342: 1})


def test_a_row_with_no_taxid_is_left_out():
    calls = [_row("X1"), _row("NOPE"), _row("NOPE.3")]
    result = called_taxids(calls, {"X1": 100})
    assert result == Counter({100: 1})
    assert sum(result.values()) == 1
