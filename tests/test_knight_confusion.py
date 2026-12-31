"""`scripts/knight_confusion.py`: reading Knight 2025's marked templates and labels.

Knight B et al., Sci Rep 2025, doi:10.1038/s41598-025-98444-8, Supplementary File 1
writes each template as one string: square brackets around the two primer binding
sites, round brackets around the probe binding site, a lower-case letter for a
substitution and `-` for a deleted base. Every sequence here is made up and short;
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
        "knight_confusion", ROOT / "scripts" / "knight_confusion.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    # A dataclass looks its module up in sys.modules while it is being built.
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


kc = _module()


# --- _parse_template -------------------------------------------------------------


def test_parse_splits_flanks_primers_and_probe_in_order():
    t = kc._parse_template("GG[ACGT]TT(CCAA)T[GGCC]A")
    assert [s.role for s in t.sites] == ["primer", "probe", "primer"]
    assert [s.text for s in t.sites] == ["ACGT", "CCAA", "GGCC"]


def test_parse_record_is_upper_case_with_deletions_removed():
    t = kc._parse_template("GG[AcGT]TT(CC-A)T[GGCC]A")
    assert t.record == "GGACGTTTCCATGGCCA"


def test_parse_marks_substitutions_by_position_within_the_site():
    t = kc._parse_template("[AcGt]TT(CCAA)T[gGCC]")
    assert t.sites[0].substitutions == (1, 3)
    assert t.sites[1].substitutions == ()
    assert t.sites[2].substitutions == (0,)


def test_parse_marks_deletions_by_position_within_the_site():
    t = kc._parse_template("[AC-T]TT(C--A)T[GGCC]")
    assert t.sites[0].deletions == (2,)
    assert t.sites[1].deletions == (1, 2)
    assert t.sites[2].deletions == ()


def test_parse_ignores_case_outside_the_sites():
    # A lower-case letter in a flank is a substitution nobody scores; it must not
    # leak into a site and must still be upper-cased in the record.
    t = kc._parse_template("ga[ACGT]t(CCAA)T[GGCC]")
    assert t.record == "GAACGTTCCAATGGCC"
    assert all(s.substitutions == () for s in t.sites)


def test_parse_refuses_a_template_without_two_primers_and_a_probe():
    with pytest.raises(ValueError):
        kc._parse_template("[ACGT]TTTT[GGCC]")
    with pytest.raises(ValueError):
        kc._parse_template("[ACGT](CCAA")


# --- _read_oligos ----------------------------------------------------------------


def test_read_oligos_takes_each_site_base_from_any_template_showing_it_upper_case():
    # The first template hides position 1 of the forward site, the second shows it.
    a = "[AcGT]TT(CCAA)T[GGCC]"
    b = "[ACGt]TT(CCAA)T[GGCC]"
    assert kc._read_oligos([a, b]) == ["ACGT", "CCAA", "GGCC"]


def test_read_oligos_leaves_a_base_no_template_shows_as_unknown():
    a = "[AcGT]TT(CC-A)T[GGCC]"
    assert kc._read_oligos([a]) == ["A?GT", "CC?A", "GGCC"]


def test_read_oligos_leaves_a_base_the_templates_disagree_on_as_unknown():
    # Two upper-case readings of one oligo position contradict each other.
    a = "[ACGT]TT(CCAA)T[GGCC]"
    b = "[AGGT]TT(CCAA)T[GGCC]"
    assert kc._read_oligos([a, b]) == ["A?GT", "CCAA", "GGCC"]


def test_read_oligos_refuses_templates_whose_sites_differ_in_length():
    with pytest.raises(ValueError):
        kc._read_oligos(["[ACGT]TT(CCAA)T[GGCC]", "[ACG]TT(CCAA)T[GGCC]"])


# --- _assay_oligos ---------------------------------------------------------------


def test_assay_oligos_reverse_complements_the_second_primer_site():
    fwd, rev, probe = kc._assay_oligos(["ACGT", "CCAA", "GGCA"])
    assert (fwd, rev, probe) == ("ACGT", "TGCC", "CCAA")


def test_assay_oligos_keeps_unknown_positions_through_the_reverse_complement():
    assert kc._assay_oligos(["ACGT", "CCAA", "G?CA"])[1] == "TG?C"


# --- _oligo_choices --------------------------------------------------------------


def test_oligo_choices_is_the_oligo_itself_when_nothing_is_unknown():
    assert kc._oligo_choices("ACGT", "ACGT") == ["ACGT"]


def test_oligo_choices_never_puts_the_template_base_at_a_marked_substitution():
    # Template-sense site text `AcGT` with the oligo base unknown at position 1:
    # it is a substitution, so the oligo base is anything but C.
    assert sorted(kc._oligo_choices("A?GT", "AcGT")) == ["AAGT", "AGGT", "ATGT"]


def test_oligo_choices_tries_all_four_bases_under_a_deletion_or_a_conflict():
    assert sorted(kc._oligo_choices("A?GT", "A-GT")) == ["AAGT", "ACGT", "AGGT", "ATGT"]
    assert len(kc._oligo_choices("A?GT", "ACGT")) == 4


# --- _knight_counts --------------------------------------------------------------


def _row(pct_mm, frac_del, length):
    return ("A", "T", "[...]", *pct_mm, *frac_del, *length)


def test_knight_counts_turns_fractions_into_counts_in_written_order():
    # P1 20 nt with 2 substitutions, P2 24 nt with 1, a 25 nt probe with 1 deletion.
    row = _row((0.1, 1 / 24, 0.0), (0.0, 0.0, 0.04), (20, 24, 25))
    assert kc._knight_counts(row, first_is_p1=True) == ([2, 0, 1], [0, 1, 0])


def test_knight_counts_swaps_the_primers_when_p1_is_written_second():
    row = _row((0.1, 1 / 24, 0.0), (0.0, 0.0, 0.04), (20, 24, 25))
    assert kc._knight_counts(row, first_is_p1=False) == ([1, 0, 2], [0, 1, 0])


# --- significantly_changed and reference_ct -------------------------------------


def test_changed_needs_the_ct_rise_at_two_or_more_copy_numbers():
    ref = [30.0, 27.0, 24.0, 21.0]
    assert not kc._significantly_changed([33.5, 27.0, 24.0, 21.0], ref)
    assert kc._significantly_changed([33.5, 30.5, 24.0, 21.0], ref)


def test_changed_is_strictly_over_the_threshold():
    ref = [30.0, 27.0, 24.0, 21.0]
    assert not kc._significantly_changed([33.0, 30.0, 24.0, 21.0], ref)


def test_not_detected_counts_as_changed_and_a_blank_counts_as_neither():
    ref = [30.0, 27.0, 24.0, 21.0]
    assert kc._significantly_changed(["ND", "ND", 24.0, 21.0], ref)
    assert not kc._significantly_changed([None, "ND", 24.0, 21.0], ref)


def test_changed_takes_the_threshold_and_count_as_arguments():
    ref = [30.0, 27.0, 24.0, 21.0]
    ct = [31.5, 27.0, 24.0, 21.0]
    assert kc._significantly_changed(ct, ref, threshold=1.0, min_changed=1)
    assert not kc._significantly_changed(ct, ref, threshold=1.0, min_changed=2)


def test_reference_is_the_study_control_else_the_assay_mean():
    controls = {
        ("S1", "A"): [[30.0, 27.0, 24.0, 21.0]],
        ("S2", "A"): [[32.0, 29.0, 26.0, 23.0]],
    }
    assert kc._reference_ct("S1", "A", controls) == [30.0, 27.0, 24.0, 21.0]
    assert kc._reference_ct("S9", "A", controls) == [31.0, 28.0, 25.0, 22.0]


def test_reference_averages_a_study_with_two_controls():
    controls = {("S1", "A"): [[30.0, 27.0, 24.0, 21.0], [32.0, 29.0, 26.0, 23.0]]}
    assert kc._reference_ct("S1", "A", controls) == [31.0, 28.0, 25.0, 22.0]


def test_max_delta_ct_ignores_not_detected_and_blank_cells():
    ref = [30.0, 27.0, 24.0, 21.0]
    assert kc._max_delta_ct(["ND", 29.0, 25.5, None], ref) == pytest.approx(2.0)
    assert kc._max_delta_ct(["ND", "ND", None, None], ref) is None


def test_reference_without_own_control_can_average_study_means_instead_of_rows():
    # S1 ran two controls, S2 one. Over rows the mean is (30+32+36)/3; over
    # study means it is (31+36)/2.
    controls = {
        ("S1", "A"): [[30.0], [32.0]],
        ("S2", "A"): [[36.0]],
    }
    assert kc._reference_ct("S9", "A", controls) == [pytest.approx(98 / 3)]
    assert kc._reference_ct("S9", "A", controls, fallback="studies") == [33.5]
    # A study with its own control uses it under either fallback.
    assert kc._reference_ct("S2", "A", controls, fallback="studies") == [36.0]


def test_reference_always_the_assay_mean_ignores_the_own_study_control():
    controls = {("S1", "A"): [[30.0]], ("S2", "A"): [[36.0]]}
    assert kc._reference_ct("S1", "A", controls, own_study=False) == [33.0]


# --- _unread_kinds --------------------------------------------------------------


def test_unread_kinds_tells_a_hidden_base_from_two_contradicting_marks():
    # Position 1 of the forward site: never upper case. Position 2: upper-case G in
    # one template, lower-case g (a substitution of that same base) in the other.
    a = "[AcGT]TT(CCAA)T[GGCC]"
    b = "[AcgT]TT(CCAA)T[GGCC]"
    assert kc._unread_kinds([a, b]) == {"never upper case": 1, "upper and lower case of one base": 1}


def test_unread_kinds_counts_two_different_upper_case_bases():
    assert kc._unread_kinds(["[ACGT]TT(CCAA)T[GGCC]", "[AGGT]TT(CCAA)T[GGCC]"]) == {"two upper-case bases": 1}


# --- _self_substitutions --------------------------------------------------------


def test_self_substitutions_finds_a_lower_case_mark_that_is_the_oligo_base():
    # The oligo reads ACGT in the first site; this template marks position 2 as a
    # substitution but writes the oligo's own G there, so the record keeps a match.
    tpl = kc._parse_template("[ACgT]TT(CCAA)T[GGCC]")
    assert kc._self_substitutions(["ACGT", "CCAA", "GGCC"], tpl) == [(0, 2)]


def test_self_substitutions_ignores_real_substitutions_and_unread_bases():
    tpl = kc._parse_template("[AcGT]TT(CCaA)T[GGCC]")
    # The oligo has G where the template writes a substituted c: a real change.
    assert kc._self_substitutions(["AGGT", "CC?A", "GGCC"], tpl) == []


# --- _implied_split -------------------------------------------------------------


def test_implied_split_finds_every_split_that_gives_both_fractions_exactly():
    # 3/4 sensitivity and 5/6 specificity over 10 templates: 4 positives, 6 negatives.
    assert kc._implied_split(3 / 4, 5 / 6, 10) == [(3, 4, 5, 6)]


def test_implied_split_is_empty_when_no_split_fits():
    assert kc._implied_split(1 / 3, 1 / 7, 5) == []


# --- _binary_outcome ------------------------------------------------------------


def test_binary_outcome_is_fixed_when_every_call_falls_on_one_side():
    not_detected = {"reduced", "fail", "no_amplicon"}
    assert kc._binary_outcome({"reduced", "fail"}, not_detected) is True
    assert kc._binary_outcome({"detect"}, not_detected) is False


def test_binary_outcome_is_none_when_the_calls_straddle_the_line():
    assert kc._binary_outcome({"detect", "fail"}, {"reduced", "fail", "no_amplicon"}) is None


# --- _penalised_oligos ----------------------------------------------------------


def test_penalised_oligos_names_each_oligo_with_a_non_zero_penalty():
    row = {"fwd_penalty": "1.5", "rev_penalty": "0", "probe_penalty": "2"}
    assert kc._penalised_oligos(row) == "forward+probe"
    assert kc._penalised_oligos({"fwd_penalty": "0", "rev_penalty": "0", "probe_penalty": ""}) == "none"


# --- _deletion_kind -------------------------------------------------------------


def test_deletion_kind_says_where_the_deletion_is_and_what_the_screen_did():
    probe_lost = {"dels_fwd_probe_rev": "0,3,0", "call": "fail", "reason": "no probe site inside amplicon"}
    probe_shifted = {"dels_fwd_probe_rev": "0,1,0", "call": "fail", "reason": ""}
    primer_lost = {"dels_fwd_probe_rev": "3,0,0", "call": "no_amplicon", "reason": "no forward site"}
    primer_shifted = {"dels_fwd_probe_rev": "0,0,2", "call": "reduced", "reason": ""}
    assert kc._deletion_kind(probe_lost) == ("probe", "no probe site")
    assert kc._deletion_kind(probe_shifted) == ("probe", "found shifted")
    assert kc._deletion_kind(primer_lost) == ("primer", "no primer site")
    assert kc._deletion_kind(primer_shifted) == ("primer", "found shifted")


# --- _shared_mismatches ---------------------------------------------------------


def test_shared_mismatches_are_the_positions_every_row_carries():
    rows = [{"fwd_mm_from_3prime": "22,21,20"}, {"fwd_mm_from_3prime": "22,21,20,9"}]
    assert kc._shared_mismatches(rows, "fwd_mm_from_3prime") == (22, 21, 20)
    assert kc._shared_mismatches([{"fwd_mm_from_3prime": ""}], "fwd_mm_from_3prime") == ()


# --- the real entry against the script's own output (#62) ----------------------------

ENTRY = ROOT / "docs" / "journal" / "2026-12-30-knight-2025-confusion-table.md"
SUPPLEMENT = ROOT / "local" / "knight2025-supplement"


@pytest.fixture(scope="module")
def knight_outputs(tmp_path_factory):
    """Run the script on the paper's two files (kept out of git); return its stdout and summary."""
    if not (SUPPLEMENT.is_dir() and any(SUPPLEMENT.glob("*.xlsx"))):
        pytest.skip("Knight 2025 supplementary files are not in local/knight2025-supplement")
    out = tmp_path_factory.mktemp("knight-out")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
        assert kc.main([str(SUPPLEMENT), "--out", str(out)]) in (0, None)
    stdout = out / "stdout.txt"
    stdout.write_text(buf.getvalue())
    return [stdout, out / "summary.md"]


def _check(entry: Path, outputs: list[Path]) -> list[str]:
    """What scripts/check_journal_numbers.py prints for this entry and these outputs."""
    spec = importlib.util.spec_from_file_location(
        "check_journal_numbers", ROOT / "scripts" / "check_journal_numbers.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        mod.main([str(entry), *map(str, outputs)])
    return [ln for ln in buf.getvalue().splitlines() if ln]


def test_the_real_entry_has_no_number_its_script_does_not_print(knight_outputs):
    assert _check(ENTRY, knight_outputs) == []


@pytest.mark.parametrize(
    ("stated", "changed", "reported"),
    [
        ("(17 of 18)", "(16 of 18)", "16 of 18"),
        ("(15 of 18)", "(14 of 18)", "14 of 18"),
        ("(15 of 23)", "(14 of 23)", "14 of 23"),
        ("(8 of 23)", "(7 of 23)", "7 of 23"),
        ("50 to 3,000 bp", "50 to 3,001 bp", "3,001"),
        ("below 1e-8", "below 1e-7", "1e-7"),
    ],
)
def test_each_figure_changed_in_a_copy_of_the_real_entry_is_reported(
    knight_outputs, tmp_path, stated, changed, reported
):
    text = ENTRY.read_text()
    assert text.count(stated) == 1
    copy = tmp_path / "entry.md"
    copy.write_text(text.replace(stated, changed, 1))
    printed = _check(copy, knight_outputs)
    assert [ln.split("\t")[1] for ln in printed] == [reported]


# --- the section of figures the entry quotes (runs without the paper's files) --------


def _figure_row(dels="0,0,0", call="detect", reason="", penalty=0.0, changed=False):
    return {
        "has_deletion": dels != "0,0,0",
        "dels_fwd_probe_rev": dels,
        "call": call,
        "reason": reason,
        "penalty": penalty,
        "changed": changed,
    }


def _figure_rows():
    main = [_figure_row(call="fail", changed=True)] * 3 + [_figure_row(call="fail")] + [_figure_row()] * 5
    probe_lost = [_figure_row("0,3,0", "fail", "no probe site", 0.0)] * 2
    probe_found = [_figure_row("0,2,0", "reduced", "", 2.0)]
    primer_shifted = [_figure_row("1,0,0", "reduced", "", 3.0)] * 4
    primer_lost = [_figure_row("2,0,0", "no_amplicon", "no forward site", None)] * 3
    return main, probe_lost + probe_found + primer_shifted + primer_lost


def test_quoted_figures_count_each_figure_from_the_rows():
    main, dels = _figure_rows()
    cfg = {"amplicon": {"min_bp": 50, "max_bp": 3000}}
    lines = kc._quoted_figures(main, dels, cfg, [1.3e-09, 3e-19])
    assert lines == [
        "- Substitution-only templates called fail that are changed: 3 of 4",
        "- Probe-site deletions called fail at penalty 0.0 (no probe site): 2 of 3",
        "- Primer-site deletions found shifted and scored as mismatches: 4 of 7",
        "- Primer-site deletions called no_amplicon: 3 of 7",
        "- Product-size window applied (config.yaml amplicon): 50 to 3,000 bp",
        "- Spearman p-values above (2 in all): all below 1e-8",
    ]


def test_quoted_figures_read_the_window_from_the_repos_config():
    from assaywatch.score import load_config

    cfg = load_config(None)
    amp = cfg["amplicon"]
    lines = kc._quoted_figures([], [], cfg, [])
    assert f"{int(amp['min_bp']):,} to {int(amp['max_bp']):,} bp" in lines[-1]


def test_probe_fails_at_zero_leaves_out_a_found_probe_a_non_fail_and_a_penalty():
    rows = [
        _figure_row("0,3,0", "fail", "no probe site", 0.0),
        _figure_row("0,3,0", "reduced", "no probe site", 0.0),
        _figure_row("0,3,0", "fail", "no probe site", 1.0),
        _figure_row("0,3,0", "fail", "", 0.0),
        _figure_row(call="fail", penalty=0.0),
    ]
    assert kc._probe_fails_at_zero(rows) == rows[:1]


@pytest.mark.parametrize(
    ("pvalues", "expected"),
    [
        ([1.3e-09, 3e-19], "- Spearman p-values above (2 in all): all below 1e-8"),
        ([3e-06, 1e-12], "- Spearman p-values above (2 in all): all below 1e-5"),
        ([0.0, 0.0], "- Spearman p-values above (2 in all): largest 0"),
        ([float("nan"), 1e-9], "- Spearman p-values above (2 in all): largest nan"),
        ([1.0, 1e-9], "- Spearman p-values above (2 in all): largest 1"),
    ],
)
def test_pvalue_line_gives_a_bound_only_when_the_largest_is_finite_and_between_0_and_1(pvalues, expected):
    assert kc._pvalue_line(pvalues) == expected


def test_pvalue_line_is_absent_without_p_values():
    assert kc._pvalue_line([]) is None
