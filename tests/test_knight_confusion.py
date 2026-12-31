"""`scripts/knight_confusion.py`: reading Knight 2025's marked templates and labels.

Knight B et al., Sci Rep 2025, doi:10.1038/s41598-025-98444-8, Supplementary File 1
writes each template as one string: square brackets around the two primer binding
sites, round brackets around the probe binding site, a lower-case letter for a
substitution and `-` for a deleted base. Every sequence here is made up and short;
none is from the paper.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _module():
    spec = importlib.util.spec_from_file_location(
        "knight_confusion", ROOT / "scripts" / "knight_confusion.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    # A dataclass looks its module up in sys.modules while it is being built.
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


kc = _module()


# --- parse_template -------------------------------------------------------------


def test_parse_splits_flanks_primers_and_probe_in_order():
    t = kc.parse_template("GG[ACGT]TT(CCAA)T[GGCC]A")
    assert [s.role for s in t.sites] == ["primer", "probe", "primer"]
    assert [s.text for s in t.sites] == ["ACGT", "CCAA", "GGCC"]


def test_parse_record_is_upper_case_with_deletions_removed():
    t = kc.parse_template("GG[AcGT]TT(CC-A)T[GGCC]A")
    assert t.record == "GGACGTTTCCATGGCCA"


def test_parse_marks_substitutions_by_position_within_the_site():
    t = kc.parse_template("[AcGt]TT(CCAA)T[gGCC]")
    assert t.sites[0].substitutions == (1, 3)
    assert t.sites[1].substitutions == ()
    assert t.sites[2].substitutions == (0,)


def test_parse_marks_deletions_by_position_within_the_site():
    t = kc.parse_template("[AC-T]TT(C--A)T[GGCC]")
    assert t.sites[0].deletions == (2,)
    assert t.sites[1].deletions == (1, 2)
    assert t.sites[2].deletions == ()


def test_parse_ignores_case_outside_the_sites():
    # A lower-case letter in a flank is a substitution nobody scores; it must not
    # leak into a site and must still be upper-cased in the record.
    t = kc.parse_template("ga[ACGT]t(CCAA)T[GGCC]")
    assert t.record == "GAACGTTCCAATGGCC"
    assert all(s.substitutions == () for s in t.sites)


def test_parse_refuses_a_template_without_two_primers_and_a_probe():
    with pytest.raises(ValueError):
        kc.parse_template("[ACGT]TTTT[GGCC]")
    with pytest.raises(ValueError):
        kc.parse_template("[ACGT](CCAA")


# --- read_oligos ----------------------------------------------------------------


def test_read_oligos_takes_each_site_base_from_any_template_showing_it_upper_case():
    # The first template hides position 1 of the forward site, the second shows it.
    a = "[AcGT]TT(CCAA)T[GGCC]"
    b = "[ACGt]TT(CCAA)T[GGCC]"
    assert kc.read_oligos([a, b]) == ["ACGT", "CCAA", "GGCC"]


def test_read_oligos_leaves_a_base_no_template_shows_as_unknown():
    a = "[AcGT]TT(CC-A)T[GGCC]"
    assert kc.read_oligos([a]) == ["A?GT", "CC?A", "GGCC"]


def test_read_oligos_leaves_a_base_the_templates_disagree_on_as_unknown():
    # Two upper-case readings of one oligo position contradict each other.
    a = "[ACGT]TT(CCAA)T[GGCC]"
    b = "[AGGT]TT(CCAA)T[GGCC]"
    assert kc.read_oligos([a, b]) == ["A?GT", "CCAA", "GGCC"]


def test_read_oligos_refuses_templates_whose_sites_differ_in_length():
    with pytest.raises(ValueError):
        kc.read_oligos(["[ACGT]TT(CCAA)T[GGCC]", "[ACG]TT(CCAA)T[GGCC]"])


# --- assay_oligos ---------------------------------------------------------------


def test_assay_oligos_reverse_complements_the_second_primer_site():
    fwd, rev, probe = kc.assay_oligos(["ACGT", "CCAA", "GGCA"])
    assert (fwd, rev, probe) == ("ACGT", "TGCC", "CCAA")


def test_assay_oligos_keeps_unknown_positions_through_the_reverse_complement():
    assert kc.assay_oligos(["ACGT", "CCAA", "G?CA"])[1] == "TG?C"


# --- oligo_choices --------------------------------------------------------------


def test_oligo_choices_is_the_oligo_itself_when_nothing_is_unknown():
    assert kc.oligo_choices("ACGT", "ACGT") == ["ACGT"]


def test_oligo_choices_never_puts_the_template_base_at_a_marked_substitution():
    # Template-sense site text `AcGT` with the oligo base unknown at position 1:
    # it is a substitution, so the oligo base is anything but C.
    assert sorted(kc.oligo_choices("A?GT", "AcGT")) == ["AAGT", "AGGT", "ATGT"]


def test_oligo_choices_tries_all_four_bases_under_a_deletion_or_a_conflict():
    assert sorted(kc.oligo_choices("A?GT", "A-GT")) == ["AAGT", "ACGT", "AGGT", "ATGT"]
    assert len(kc.oligo_choices("A?GT", "ACGT")) == 4


# --- knight_counts --------------------------------------------------------------


def _row(pct_mm, frac_del, length):
    return ("A", "T", "[...]", *pct_mm, *frac_del, *length)


def test_knight_counts_turns_fractions_into_counts_in_written_order():
    # P1 20 nt with 2 substitutions, P2 24 nt with 1, a 25 nt probe with 1 deletion.
    row = _row((0.1, 1 / 24, 0.0), (0.0, 0.0, 0.04), (20, 24, 25))
    assert kc.knight_counts(row, first_is_p1=True) == ([2, 0, 1], [0, 1, 0])


def test_knight_counts_swaps_the_primers_when_p1_is_written_second():
    row = _row((0.1, 1 / 24, 0.0), (0.0, 0.0, 0.04), (20, 24, 25))
    assert kc.knight_counts(row, first_is_p1=False) == ([1, 0, 2], [0, 1, 0])


# --- significantly_changed and reference_ct -------------------------------------


def test_changed_needs_the_ct_rise_at_two_or_more_copy_numbers():
    ref = [30.0, 27.0, 24.0, 21.0]
    assert not kc.significantly_changed([33.5, 27.0, 24.0, 21.0], ref)
    assert kc.significantly_changed([33.5, 30.5, 24.0, 21.0], ref)


def test_changed_is_strictly_over_the_threshold():
    ref = [30.0, 27.0, 24.0, 21.0]
    assert not kc.significantly_changed([33.0, 30.0, 24.0, 21.0], ref)


def test_not_detected_counts_as_changed_and_a_blank_counts_as_neither():
    ref = [30.0, 27.0, 24.0, 21.0]
    assert kc.significantly_changed(["ND", "ND", 24.0, 21.0], ref)
    assert not kc.significantly_changed([None, "ND", 24.0, 21.0], ref)


def test_changed_takes_the_threshold_and_count_as_arguments():
    ref = [30.0, 27.0, 24.0, 21.0]
    ct = [31.5, 27.0, 24.0, 21.0]
    assert kc.significantly_changed(ct, ref, threshold=1.0, min_changed=1)
    assert not kc.significantly_changed(ct, ref, threshold=1.0, min_changed=2)


def test_reference_is_the_study_control_else_the_assay_mean():
    controls = {
        ("S1", "A"): [[30.0, 27.0, 24.0, 21.0]],
        ("S2", "A"): [[32.0, 29.0, 26.0, 23.0]],
    }
    assert kc.reference_ct("S1", "A", controls) == [30.0, 27.0, 24.0, 21.0]
    assert kc.reference_ct("S9", "A", controls) == [31.0, 28.0, 25.0, 22.0]


def test_reference_averages_a_study_with_two_controls():
    controls = {("S1", "A"): [[30.0, 27.0, 24.0, 21.0], [32.0, 29.0, 26.0, 23.0]]}
    assert kc.reference_ct("S1", "A", controls) == [31.0, 28.0, 25.0, 22.0]


def test_max_delta_ct_ignores_not_detected_and_blank_cells():
    ref = [30.0, 27.0, 24.0, 21.0]
    assert kc.max_delta_ct(["ND", 29.0, 25.5, None], ref) == pytest.approx(2.0)
    assert kc.max_delta_ct(["ND", "ND", None, None], ref) is None
