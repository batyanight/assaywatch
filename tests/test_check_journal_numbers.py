"""`scripts/check_journal_numbers.py`: every result number in a journal entry must be
printed by the script the entry reports on.

Issue #62. The first Knight 2025 entry held hand-worked figures beside the script's own
output, and several were wrong ("seven assays", a fraction from the wrong row of a table).
The check turns "every number is printed by one command" into something a reviewer runs.

The fixtures are small texts written here, so the tests say what the rules are even on a
day when no real entry exists.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _module():
    spec = importlib.util.spec_from_file_location(
        "check_journal_numbers", ROOT / "scripts" / "check_journal_numbers.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run(tmp_path, capsys, entry: str, *outputs: str):
    """Write the entry and the outputs, run the script, return (exit status, printed lines)."""
    entry_path = tmp_path / "entry.md"
    entry_path.write_text(entry)
    out_paths = []
    for i, text in enumerate(outputs):
        p = tmp_path / f"out{i}.txt"
        p.write_text(text)
        out_paths.append(str(p))
    status = _module().main([str(entry_path), *out_paths])
    lines = capsys.readouterr().out.splitlines()
    return status, lines


def test_clean_entry_prints_nothing_and_exits_zero(tmp_path, capsys):
    status, lines = _run(
        tmp_path,
        capsys,
        "# Title\n\nThe script found 175 templates, 0.93 sensitive.\n",
        "templates 175\nsensitivity 0.93\n",
    )
    assert lines == []
    assert status == 0


def test_changed_figure_is_printed_with_its_line_and_exits_one(tmp_path, capsys):
    status, lines = _run(
        tmp_path,
        capsys,
        "# Title\n\nThe script found 176 templates.\n",
        "templates 175\n",
    )
    assert status == 1
    assert len(lines) == 1
    line_no, number, text = lines[0].split("\t")
    assert (line_no, number) == ("3", "176")
    assert text == "The script found 176 templates."


def test_whole_token_not_substring(tmp_path, capsys):
    status, lines = _run(tmp_path, capsys, "There were 48 hits.\n", "total 148\n")
    assert status == 1
    assert lines[0].split("\t")[1] == "48"


def test_thousands_separator_and_trailing_zeros(tmp_path, capsys):
    status, lines = _run(
        tmp_path,
        capsys,
        "Reads: 50,000. Sensitivity 0.93, specificity 0.7.\n",
        "50000\n0.930\n0.70\n",
    )
    assert (status, lines) == (0, [])


def test_leading_zero_is_optional(tmp_path, capsys):
    status, lines = _run(tmp_path, capsys, "Value .93 here.\n", "x 0.93\n")
    assert (status, lines) == (0, [])


def test_scientific_notation(tmp_path, capsys):
    ok = _run(tmp_path, capsys, "p below 1e-8.\n", "p 1e-08\n")
    assert ok == (0, [])
    bad = _run(tmp_path, capsys, "p below 1e-8.\n", "p 1e-06\n")
    assert bad[0] == 1


def test_fraction_is_one_unit(tmp_path, capsys):
    ok = _run(tmp_path, capsys, "Sensitivity 52/56.\n", "TP/(TP+FN) 52/56\n")
    assert ok == (0, [])
    # 52 and 56 both appear in the output, but not as a fraction: still flagged.
    bad = _run(tmp_path, capsys, "Sensitivity 52/56.\n", "TP 52\nTotal 56\n")
    assert bad[0] == 1
    assert bad[1][0].split("\t")[1] == "52/56"


def test_fraction_written_with_of(tmp_path, capsys):
    status, lines = _run(tmp_path, capsys, "It is 11 of 12.\n", "band 11/12\n")
    assert (status, lines) == (0, [])


def test_fraction_parts_in_output_satisfy_a_plain_number(tmp_path, capsys):
    status, lines = _run(tmp_path, capsys, "Of the 56 changed.\n", "sens 52/56\n")
    assert (status, lines) == (0, [])


def test_percentage(tmp_path, capsys):
    assert _run(tmp_path, capsys, "About 93% detected.\n", "rate 93%\n") == (0, [])
    assert _run(tmp_path, capsys, "About 93% detected.\n", "rate 0.93\n") == (0, [])
    assert _run(tmp_path, capsys, "About 93% detected.\n", "rate 0.83\n")[0] == 1


def test_sources_section_is_skipped_until_the_next_heading(tmp_path, capsys):
    entry = (
        "# T\n\nText 10.\n\n## Sources\n\nThe paper reports 4321 samples.\n\n"
        "### Detail\n\nStill sources 777.\n\n## Results\n\nNow 11.\n"
    )
    status, lines = _run(tmp_path, capsys, entry, "10\n")
    assert status == 1
    assert [ln.split("\t")[1] for ln in lines] == ["11"]


def test_dates_years_and_references_are_skipped(tmp_path, capsys):
    entry = (
        "Dated 2026-12-30, from the 2025 paper, see #36 and PR 61 and issue 37.\n"
        "DOI 10.1038/s41598-025-98444-8 at https://example.org/a/12345 and\n"
        "[a link](https://example.org/9876) in `scripts/knight_confusion.py` or `config2.yaml`.\n"
        "SHA-256 checked.\n"
    )
    assert _run(tmp_path, capsys, entry, "nothing\n") == (0, [])


def test_year_before_a_comma_is_skipped_but_a_thousands_number_is_not(tmp_path, capsys):
    status, lines = _run(tmp_path, capsys, "Sci Rep 2025, then 2,025 reads.\n", "nothing\n")
    assert status == 1
    assert [ln.split("\t")[1] for ln in lines] == ["2,025"]


def test_list_markers_and_heading_numbers_are_skipped(tmp_path, capsys):
    entry = "## 3. Method\n\n1. First 5.\n2) Second\n\n## 2.1 Detail\n"
    status, lines = _run(tmp_path, capsys, entry, "5\n")
    assert (status, lines) == (0, [])


def test_command_blocks_are_skipped_but_output_blocks_are_not(tmp_path, capsys):
    entry = (
        "Run it:\n\n"
        "    python scripts/thing.py data --n 99\n\n"
        "```bash\npytest -k 88\n```\n\n"
        "```\ntable 44\n```\n\n"
        "```\ntable 45\n```\n"
    )
    status, lines = _run(tmp_path, capsys, entry, "table 44\n")
    assert status == 1
    assert [ln.split("\t")[1] for ln in lines] == ["45"]


def test_several_output_files_are_pooled(tmp_path, capsys):
    status, lines = _run(tmp_path, capsys, "Values 1 and 2.\n", "1\n", "2\n")
    assert (status, lines) == (0, [])


def test_missing_file_is_an_error(tmp_path):
    with pytest.raises(SystemExit):
        _module().main([str(tmp_path / "nope.md"), str(tmp_path / "nope.txt")])


def test_numbers_stuck_to_letters_are_names_not_numbers(tmp_path, capsys):
    entry = "Assays P1, N2 and ORF1b, variant T28306C, commit b36601f, v1.5, x_2.\n"
    assert _run(tmp_path, capsys, entry, "nothing\n") == (0, [])


def test_output_under_a_dollar_command_is_looked_up(tmp_path, capsys):
    entry = "```\n$ run --n 7 \\\n    --m 8\n9595\n```\n"
    status, lines = _run(tmp_path, capsys, entry, "nothing\n")
    assert status == 1
    assert [ln.split("\t")[1] for ln in lines] == ["9595"]


def test_a_fraction_whose_second_part_looks_like_a_year_is_one_unit(tmp_path, capsys):
    ok = _run(tmp_path, capsys, "Found 12 of 2020 hits and 5/2016.\n", "12/2020\n5/2016\n")
    assert ok == (0, [])
    bad = _run(tmp_path, capsys, "Found 12 of 2020 hits.\n", "12\n2020\n")
    assert bad[0] == 1
    assert bad[1][0].split("\t")[1] == "12 of 2020"


def test_documented_percent_and_year_rules(tmp_path, capsys):
    # An output 50% satisfies an entry 0.5; a bare integer 1900-2099 is a year and is not looked up.
    assert _run(tmp_path, capsys, "Rate 0.5 with 2016 samples.\n", "rate 50%\n") == (0, [])


# --- a ratio in brackets is checked against the fraction before it (#64) -----------------


def test_a_bracketed_ratio_is_checked_against_its_fraction(tmp_path, capsys):
    # 52/56 = 0.92857...: 0.93 is right, 0.94 is not. The fraction itself is still looked up.
    ok = _run(tmp_path, capsys, "Sensitivity 52/56 (0.93).\n", "hits 52/56\n")
    assert ok == (0, [])
    status, lines = _run(tmp_path, capsys, "Sensitivity 52/56 (0.94).\n", "hits 52/56\n")
    assert status == 1
    assert [ln.split("\t")[:2] for ln in lines] == [["1", "0.94"]]


def test_a_wrong_ratio_is_reported_even_when_its_value_is_printed_elsewhere(tmp_path, capsys):
    status, lines = _run(tmp_path, capsys, "Sensitivity 52/56 (0.94).\n", "hits 52/56\nother 0.94\n")
    assert status == 1
    assert [ln.split("\t")[1] for ln in lines] == ["0.94"]


def test_a_bracketed_percentage_is_checked_to_its_own_precision(tmp_path, capsys):
    out = "hits 52/56\n"
    assert _run(tmp_path, capsys, "Found 52/56 (93%) and 52 of 56 (92.9%).\n", out) == (0, [])
    status, lines = _run(tmp_path, capsys, "Found 52/56 (94%).\n", out)
    assert status == 1
    assert [ln.split("\t")[1] for ln in lines] == ["94%"]


def test_ratio_rounding_is_half_up_or_half_even_at_the_stated_places(tmp_path, capsys):
    # 1/8 = 0.125 exactly: 0.13 (half up) and 0.12 (half even) both pass, 0.14 and 0.11 do not.
    out = "hits 1/8\n"
    assert _run(tmp_path, capsys, "A 1/8 (0.13) and 1/8 (0.12).\n", out) == (0, [])
    _, lines = _run(tmp_path, capsys, "A 1/8 (0.14) and 1/8 (0.11).\n", out)
    assert [ln.split("\t")[1] for ln in lines] == ["0.14", "0.11"]
    # Truncation is not rounding: 52/56 = 0.92857 is not 0.92.
    assert _run(tmp_path, capsys, "B 52/56 (0.92).\n", "hits 52/56\n")[0] == 1


def test_a_ratio_not_straight_after_a_fraction_is_left_to_the_output_lookup(tmp_path, capsys):
    assert _run(tmp_path, capsys, "Rate (0.93) overall.\n", "rate 0.93\n") == (0, [])
    _, lines = _run(tmp_path, capsys, "Rate (0.94) overall.\n", "rate 0.93\n")
    assert [ln.split("\t")[1] for ln in lines] == ["0.94"]
    # A bracket that holds more than the ratio is not paired either.
    assert _run(tmp_path, capsys, "Found 52/56 (0.93, n = 56).\n", "52/56\n0.93\n56\n") == (0, [])


def test_a_fraction_with_a_zero_denominator_cannot_have_a_ratio(tmp_path, capsys):
    status, lines = _run(tmp_path, capsys, "Found 0/0 (0.00).\n", "hits 0/0\n")
    assert status == 1
    assert [ln.split("\t")[1] for ln in lines] == ["0.00"]
