"""`scripts/otwell_confusion.py`: reading Otwell 2025's files and labelling its templates.

Otwell T et al., Front Cell Infect Microbiol 2025, doi:10.3389/fcimb.2025.1524025,
Supplementary File 2 writes each template as Knight 2025 does: square brackets around the
two primer sites, round brackets around the probe site, a lower-case letter for a
substitution and `-` for a deleted base. Every sequence and Ct value here is made up;
none is from the paper.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _module():
    spec = importlib.util.spec_from_file_location(
        "otwell_confusion", ROOT / "scripts" / "otwell_confusion.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


oc = _module()

FWD = "ACGTACGTAC"
PROBE = "GGGCCCAAAT"
REV_SITE = "TTGACCATGA"  # template sense; the primer is its reverse complement
MARKED = f"AAAA[{FWD}]CC({PROBE})CC[{REV_SITE}]AAAA"


# --- reading the files ---------------------------------------------------------------


def test_oligos_by_assay_reads_forward_reverse_and_probe_by_name(monkeypatch):
    monkeypatch.setattr(oc, "_OLIGO_PREFIX", {"A1": "a1_"})
    rows = [
        ("a1_for", "Primer", FWD.lower()),
        ("a1_IO", "Probe", PROBE),
        ("a1_rev", "primer", " TCATGGTCAA "),
    ]
    assert oc._oligos_by_assay(rows) == {"A1": (FWD, "TCATGGTCAA", PROBE)}


def test_oligos_by_assay_stops_on_a_missing_oligo(monkeypatch):
    monkeypatch.setattr(oc, "_OLIGO_PREFIX", {"A1": "a1_"})
    with pytest.raises(SystemExit, match="a1_IO"):
        oc._oligos_by_assay([("a1_for", "Primer", FWD), ("a1_rev", "Primer", "TCATGGTCAA")])


def _sheet(*rows):
    head = (
        None, "Assay", "Template ID", "Primary issue (primer or probe)", "50 copies", "500 copies",
        "5,000 copies", "50,000 copies", "Template sequence, aligned to positive control",
        "Forward Primer Mismatches", "Reverse Primer Mismatches", "Probe mismatches",
    )  # fmt: skip
    return [head, *rows]


def test_template_rows_strip_names_keep_the_four_cts_and_skip_blank_rows():
    rows = oc._template_rows(
        _sheet(
            (None, "China_N ", " FN1 ", "primer", 33.1, "ND", 27, 23, MARKED, 1, 0, 0),
            (None, None, None, None, None, None, None, None, None, None, None, None),
        )
    )
    assert len(rows) == 1
    r = rows[0]
    assert (r["assay"], r["template_id"], r["ct"], r["sheet_row"]) == (
        "China_N",
        "FN1",
        [33.1, "ND", 27, 23],
        2,
    )
    assert (r["fwd_mm_otwell"], r["rev_mm_otwell"], r["probe_mm_otwell"]) == (1, 0, 0)


@pytest.mark.parametrize(
    ("tid", "kind"), [("PC", "DNA"), ("PC-RNA", "RNA"), ("FN5289-RNA", "RNA"), ("BA.1 Twist rna", "RNA")]
)
def test_template_type_reads_rna_from_the_id(tid, kind):
    assert oc._template_type(tid) == kind


# --- perfect matches and the reference -----------------------------------------------


def _scored(call="detect", penalty=0.0, fwd="", rev="", probe=""):
    return {
        "call": call,
        "penalty": penalty,
        "fwd_mispairs": fwd,
        "rev_mispairs": rev,
        "probe_mispairs": probe,
    }


def test_perfect_match_needs_detect_zero_penalty_and_no_mispair():
    assert oc._perfect_match(_scored())
    assert not oc._perfect_match(_scored(penalty=0.5, rev="G:G@15"))
    assert not oc._perfect_match(_scored(probe="A:A@3"))
    assert not oc._perfect_match(_scored(call="reduced", penalty=0.0))


def _row(tid, ct, reference=False, ttype="DNA"):
    return {"template_id": tid, "ct": ct, "reference": reference, "template_type": ttype}


def test_reference_is_the_mean_of_same_type_perfect_matches():
    rows = [
        _row("PC", [30.0, 26.0, 22.0, 18.0], True),
        _row("PC", [32.0, 28.0, 24.0, 20.0], True),
        _row("PC-RNA", [40.0, 40.0, 40.0, 40.0], True, "RNA"),
    ]
    ref, n, basis = oc._reference(rows, "DNA")
    assert ref == [31.0, 27.0, 23.0, 19.0]
    assert (n, basis) == (2, "perfect matches, same type")


def test_reference_falls_back_to_either_type():
    rows = [_row("WT RNA", [35.0, 31.0, 27.0, 24.0], True, "RNA")]
    ref, n, basis = oc._reference(rows, "DNA")
    assert ref == [35.0, 31.0, 27.0, 24.0]
    assert basis == "perfect matches, either type"


def test_reference_falls_back_to_pc_rows_when_the_assay_has_no_perfect_match():
    rows = [_row("PC", [30.0, 26.0, 22.0, 18.0]), _row("FN1", [40.0, 36.0, 32.0, 28.0])]
    ref, n, basis = oc._reference(rows, "DNA")
    assert ref == [30.0, 26.0, 22.0, 18.0]
    assert (n, basis) == (1, "PC rows, no unmarked perfect match, same type")


def test_reference_leaves_an_nd_cell_out_of_its_copy_number_only():
    rows = [_row("PC", ["ND", 26.0, 22.0, 18.0], True), _row("PC", [34.0, 28.0, 24.0, 20.0], True)]
    ref, _, _ = oc._reference(rows, "DNA")
    assert ref == [34.0, 27.0, 23.0, 19.0]


def test_no_reference_when_the_assay_has_neither():
    assert oc._reference([_row("FN1", [30.0] * 4)], "DNA") == (None, 0, "none")


# --- the printed oligos against the templates ----------------------------------------


def test_oligo_disagreements_count_positions_both_readings_name():
    from assaywatch.iupac import reverse_complement

    rev = reverse_complement(REV_SITE)
    assert oc._oligo_disagreements((FWD, rev, PROBE), [FWD, PROBE, REV_SITE]) == 0
    # one forward base differs; a `?` in the reading never counts
    assert oc._oligo_disagreements((FWD, rev, PROBE), ["TCGTACGTA?", PROBE, REV_SITE]) == 1
    # the probe may be printed on the other strand
    assert oc._oligo_disagreements((FWD, rev, reverse_complement(PROBE)), [FWD, PROBE, REV_SITE]) == 0
    # a printed oligo of another length cannot be compared
    assert oc._oligo_disagreements((FWD + "A", rev, PROBE), [FWD, PROBE, REV_SITE]) == -1


# --- the overlap with Knight ----------------------------------------------------------


def test_sites_key_maps_the_assay_name_and_ignores_the_flanks():
    longer = "GGGG" + MARKED + "TTTT"
    assert oc._sites_key("CDC_N2", MARKED, "DNA") == oc._sites_key("CDC_N2", longer, "DNA")
    assert oc._sites_key("CDC_N2", MARKED, "DNA")[0] == "CDC-N2"
    assert oc._sites_key("CDC_N2", MARKED, "DNA") != oc._sites_key("CDC_N2", MARKED, "RNA")


def test_same_cts_compares_numbers_within_the_tolerance_and_nd_exactly():
    assert oc._same_cts([33.0, "ND", 27.0, 23.0], [33.004, "ND", 27.0, 23.0])
    assert not oc._same_cts([33.0, "ND", 27.0, 23.0], [33.2, "ND", 27.0, 23.0])
    assert oc._same_cts([33.0, "ND", 27.0, 23.0], [33.2, "ND", 27.0, 23.0], 0.5)
    assert not oc._same_cts([33.0, "ND", 27.0, 23.0], [33.0, 40.0, 27.0, 23.0], 0.5)


def test_confusion_line_reads_the_named_label():
    rows = [{"call": "fail", "changed": True, "other": False}]
    assert "TP 1" in oc._confusion_line(rows, frozenset({"fail"}))
    assert "FP 1" in oc._confusion_line(rows, frozenset({"fail"}), "other")


def test_spearman_points_rank_nd_highest_or_leave_it_out_and_skip_no_amplicon():
    rows = [
        {"penalty": 1.0, "ct": [30.0, 29.0, 28.0, 27.0], "max_delta_ct": 0.5},
        {"penalty": 4.0, "ct": ["ND", 35.0, 31.0, 28.0], "max_delta_ct": 4.0},
        {"penalty": None, "ct": [30.0, 29.0, 28.0, 27.0], "max_delta_ct": 1.0},
    ]
    assert oc._spearman_points(rows, keep_nd=True) == [(1.0, 0.5), (4.0, float("inf"))]
    assert oc._spearman_points(rows, keep_nd=False) == [(1.0, 0.5)]


def test_alternative_labels_one_copy_number_and_a_higher_threshold():
    ct, ref = [34.0, 30.0, 26.0, 22.0], [30.0, 26.0, 25.0, 21.0]
    labels = oc._alternative_labels(ct, ref)
    assert labels["50 copies alone"] is True
    assert labels["50,000 copies alone"] is False
    assert labels["two or more of four (the paper's rule)"] is True
    assert labels["threshold 5, two or more"] is False


# --- the real entry against the script's own output -----------------------------------

ENTRY = ROOT / "docs" / "journal" / "2026-12-31-otwell-2025-templates.md"
FILES = ROOT / "local" / "otwell2025-supplement" / "files"
KNIGHT = ROOT / "local" / "knight2025-supplement"


@pytest.fixture(scope="module")
def otwell_outputs(tmp_path_factory):
    """Run the script on the paper's files (kept out of git); return its stdout."""
    if not ((FILES / "Table2.xlsx").exists() and KNIGHT.is_dir()):
        pytest.skip("Otwell 2025 or Knight 2025 supplementary files are not under local/")
    out = tmp_path_factory.mktemp("otwell-out")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
        assert oc.main([str(FILES), "--knight", str(KNIGHT), "--out", str(out)]) in (0, None)
    stdout = out / "stdout.txt"
    stdout.write_text(buf.getvalue())
    # The entry's "check of ten values" is printed by the second, independent script.
    spec = importlib.util.spec_from_file_location(
        "otwell_check_ten", ROOT / "scripts" / "otwell_check_ten.py"
    )
    assert spec and spec.loader
    ten = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ten)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        assert ten.main([str(FILES / "Table2.xlsx"), str(out / "otwell2025-templates.tsv")]) in (0, None)
    checked = out / "check-ten.txt"
    checked.write_text(buf.getvalue())
    return [stdout, checked]


def test_the_real_entry_has_no_number_its_script_does_not_print(otwell_outputs):
    spec = importlib.util.spec_from_file_location(
        "check_journal_numbers", ROOT / "scripts" / "check_journal_numbers.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        mod.main([str(ENTRY), *map(str, otwell_outputs)])
    assert [ln for ln in buf.getvalue().splitlines() if ln] == []
