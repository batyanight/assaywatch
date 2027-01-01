"""`assaywatch import-tier`: a tier export of LitWatch candidate sets becomes draft entries.

Made-up sequences and made-up papers; Crossref is a stub, so no network.
"""

import json
from pathlib import Path

import pytest
import yaml

from assaywatch import cli, import_tier, registry
from assaywatch.review import OPEN, ReviewFlag

COLUMNS = [
    "kind", "forward", "reverse", "probe", "designer", "designer_year", "n_reuse",
    "target_status", "taxid", "target_name", "amplicon",
]  # fmt: skip
GOOD = ["complete", "ACGTACGTACGTACGTACGT", "TGCATGCATGCATGCATGCA", "", "10.9999/good.1", "2015", "3", "target", "11111", "Fake virus", "120"]  # fmt: skip
BAD = ["complete", "GGGTTTAAACCCGGGTTTAA", "CCCAAATTTGGGCCCAAATT", "", "10.9999/gone.2", "2016", "1", "target", "11111", "Fake virus", "99"]  # fmt: skip
PROBED = ["complete", "AACCGGTTAACCGGTTAACC", "TTGGCCAATTGGCCAATTGG", "ACGTTGCAACGTTGCAACGT", "10.9999/good.1", "2015", "2", "target", "22222", "Other virus", "88"]  # fmt: skip


def tsv(tmp_path: Path, *rows: list[str]) -> Path:
    p = tmp_path / "tier-export.tsv"
    p.write_text("\n".join("\t".join(r) for r in [COLUMNS, *rows]) + "\n")
    return p


class Crossref:
    """A `papers.Get`: one DOI resolves, the rest are 404."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def __call__(self, url: str, headers: dict[str, str]) -> tuple[int, str, bytes]:
        self.calls.append(url)
        if "10.9999%2Fgood.1" in url:
            msg = {
                "message": {
                    "DOI": "10.9999/good.1",
                    "title": ["A made-up paper"],
                    "container-title": ["J Fake"],
                    "issued": {"date-parts": [[2015]]},
                    "author": [{"family": "Quill"}],
                }
            }
            return 200, "application/json", json.dumps(msg).encode()
        return 404, "text/plain", b""


def test_one_valid_draft_with_the_flag_and_the_unconfirmed_one_skipped(tmp_path, capsys):
    out = tmp_path / "tier"
    counts = import_tier.import_tier(tsv(tmp_path, GOOD, BAD), out, email="x@example.org", get=Crossref())
    files = sorted(out.glob("*.yaml"))
    assert len(files) == 1
    assay = registry.load_one(files[0])  # validates against the schema
    assert assay.status.value == "draft"
    assert assay.citation.doi == "10.9999/good.1" and assay.citation.doi_verified
    assert assay.target.taxid == 11111
    assert [i.flag for i in assay.needs_review] == [ReviewFlag.literature_mined]
    assert ReviewFlag.literature_mined in OPEN
    assert counts.written == 1 and counts.unconfirmed == 1
    assert "ACGT" not in capsys.readouterr().out  # counts only


def test_probe_sets_get_a_probe_chemistry(tmp_path):
    out = tmp_path / "tier"
    import_tier.import_tier(tsv(tmp_path, PROBED), out, email="x@example.org", get=Crossref())
    doc = yaml.safe_load(next(out.glob("*.yaml")).read_text())
    assert doc["chemistry"] == "hydrolysis_probe" and doc["oligos"]["probe"]["seq"] == PROBED[3]


def test_dry_run_writes_nothing_but_counts(tmp_path):
    out = tmp_path / "tier"
    counts = import_tier.import_tier(
        tsv(tmp_path, GOOD), out, email="x@example.org", get=Crossref(), dry_run=True
    )
    assert counts.written == 1 and not out.exists()


def test_a_second_run_does_not_overwrite(tmp_path):
    out = tmp_path / "tier"
    src = tsv(tmp_path, GOOD)
    import_tier.import_tier(src, out, email="x@example.org", get=Crossref())
    again = import_tier.import_tier(src, out, email="x@example.org", get=Crossref())
    assert again.written == 0 and again.existing == 1


def test_a_set_with_no_doi_is_skipped_without_asking_crossref(tmp_path):
    row = [*GOOD]
    row[4] = "pmid:123"
    get = Crossref()
    counts = import_tier.import_tier(tsv(tmp_path, row), tmp_path / "t", email="x@example.org", get=get)
    assert counts.no_doi == 1 and get.calls == []


def test_missing_columns_are_an_error(tmp_path):
    p = tmp_path / "bad.tsv"
    p.write_text("forward\treverse\nAAAA\tCCCC\n")
    with pytest.raises(SystemExit):
        import_tier.import_tier(p, tmp_path / "t", email="x@example.org", get=Crossref())


@pytest.mark.parametrize("sub", ["registry", "pending"])
def test_refuses_the_live_and_pending_directories(tmp_path, sub):
    root = Path(import_tier.__file__).resolve().parents[1]
    src = tsv(tmp_path, GOOD)
    with pytest.raises(SystemExit):
        import_tier.main([str(src), "--out", str(root / sub), "--email", "x@example.org"])
    with pytest.raises(SystemExit):
        import_tier.main([str(src), "--out", str(root / sub / "deeper"), "--email", "x@example.org"])


def test_the_stage_is_registered():
    assert cli.resolve("import-tier") == "assaywatch.import_tier"


def test_validate_refuses_a_tier_draft_in_registry_mode_but_takes_it_as_pending(tmp_path, capsys):
    from assaywatch import validate

    out = tmp_path / "tier"
    import_tier.import_tier(tsv(tmp_path, GOOD), out, email="x@example.org", get=Crossref())
    assert validate.main([str(out)]) != 0
    assert "literature_mined" in capsys.readouterr().out
    assert validate.main([str(out), "--pending"]) == 0


def test_out_is_compared_by_identity_not_spelling(tmp_path):
    """APFS is case-insensitive: `Registry` and `PENDING/x` are the live directories.

    On a case-sensitive filesystem (Linux CI) `Registry` is a different directory,
    so writing there is not writing into registry/ and there is nothing to refuse.
    """
    root = Path(import_tier.__file__).resolve().parents[1]
    if not (root / "REGISTRY").exists():
        pytest.skip("case-sensitive filesystem: other spellings are other directories")
    src = tsv(tmp_path, GOOD)
    for spelled in (root / "Registry", root / "PENDING" / "x", root / "pending" / ".." / "Registry"):
        with pytest.raises(SystemExit):
            import_tier.main([str(src), "--out", str(spelled), "--email", "x@example.org"])


def test_a_symlink_into_registry_is_refused(tmp_path):
    root = Path(import_tier.__file__).resolve().parents[1]
    link = tmp_path / "link"
    link.symlink_to(root / "registry")
    src = tsv(tmp_path, GOOD)
    with pytest.raises(SystemExit):
        import_tier.main([str(src), "--out", str(link), "--email", "x@example.org"])
    with pytest.raises(SystemExit):
        import_tier.main([str(src), "--out", str(link / "new"), "--email", "x@example.org"])


def test_a_row_the_schema_rejects_is_invalid_not_incomplete_and_no_sequence_is_printed(tmp_path, capsys):
    bad = [*GOOD]
    bad[1] = "ACGTQQQQACGTQQQQACGT"
    counts = import_tier.import_tier(
        tsv(tmp_path, bad), tmp_path / "t", email="x@example.org", get=Crossref()
    )
    assert counts.invalid == 1 and counts.incomplete == 0 and counts.written == 0
    assert "invalid 1" in counts.line()
    seen = capsys.readouterr()
    assert "QQQQ" not in seen.out + seen.err and "ACGTQQ" not in seen.err
    assert "row 1" in seen.err and "oligos.forward" in seen.err


def test_an_inosine_reverse_primer_is_written_as_n_with_the_note(tmp_path, capsys):
    ino = [*GOOD]
    ino[2] = "TGCATGCAIGCATGCATGCA"  # inosine at position 9
    out = tmp_path / "t"
    counts = import_tier.import_tier(tsv(tmp_path, ino), out, email="x@example.org", get=Crossref())
    assert counts.written == 1 and counts.invalid == 0 and counts.incomplete == 0
    assay = registry.load_one(next(out.glob("*.yaml")))  # validates
    assert assay.oligos.reverse.seq == "TGCATGCANGCATGCATGCA"
    assert assay.oligos.reverse.seq_as_written == "TGCATGCAIGCATGCATGCA"
    assert assay.oligos.forward.seq_as_written is None
    note = assay.needs_review[0].note
    assert "inosine" in note and "reverse position 9" in note
    seen = capsys.readouterr()
    assert "TGCATGCA" not in seen.out + seen.err


def test_inosine_in_forward_and_probe_is_noted_and_a_rerun_finds_the_set(tmp_path):
    row = [*PROBED]
    row[1] = "IACCGGTTAACCGGTTAACC"
    row[3] = "ACGTTGCAACGTTGCAACIT"
    out = tmp_path / "t"
    src = tsv(tmp_path, row)
    import_tier.import_tier(src, out, email="x@example.org", get=Crossref())
    assay = registry.load_one(next(out.glob("*.yaml")))
    assert assay.oligos.forward.seq.startswith("NACC") and assay.oligos.probe.seq.endswith("CNT")
    note = assay.needs_review[0].note
    assert "forward position 1" in note and "probe position 19" in note
    again = import_tier.import_tier(src, out, email="x@example.org", get=Crossref())
    assert again.existing == 1 and again.written == 0


# --- transient Crossref failures (#48) ---


class Flaky(Crossref):
    """Fails the first `fails` requests with `status`, then answers as `Crossref` does."""

    def __init__(self, status: int, fails: int = 1) -> None:
        super().__init__()
        self.status, self.fails, self.seen = status, fails, 0

    def __call__(self, url, headers):
        if self.seen < self.fails:
            self.seen += 1
            self.calls.append(url)
            return self.status, "text/plain", b""
        return super().__call__(url, headers)


@pytest.fixture(autouse=True)
def slept(monkeypatch):
    """No real waits: every pause is recorded instead.

    Autouse, because a test that imports several rows pays the pacing sleep
    between them whether or not it asks for this fixture.
    """
    from assaywatch import papers

    pauses: list[float] = []
    monkeypatch.setattr(papers, "_sleep", pauses.append)
    return pauses


@pytest.mark.parametrize("status", [429, 503, 0])
def test_a_transient_failure_is_retried_and_the_row_written(tmp_path, slept, status):
    get = Flaky(status)
    counts = import_tier.import_tier(tsv(tmp_path, GOOD), tmp_path / "tier", email="x@example.org", get=get)
    assert counts.written == 1 and counts.unconfirmed == 0 and counts.transient == 0
    assert len(get.calls) == 2
    assert slept  # it waited before the retry


def test_a_404_is_not_retried_and_the_row_is_unconfirmed(tmp_path, slept):
    get = Crossref()
    counts = import_tier.import_tier(tsv(tmp_path, BAD), tmp_path / "tier", email="x@example.org", get=get)
    assert counts.unconfirmed == 1 and counts.transient == 0
    assert len(get.calls) == 1


def test_a_failure_that_outlasts_the_retries_counts_as_transient(tmp_path, slept):
    get = Flaky(503, fails=99)
    counts = import_tier.import_tier(tsv(tmp_path, GOOD), tmp_path / "tier", email="x@example.org", get=get)
    assert counts.written == 0 and counts.transient == 1 and counts.unconfirmed == 0
    assert "transient 1" in counts.line()


def test_requests_are_paced(tmp_path, slept):
    get = Crossref()
    import_tier.import_tier(tsv(tmp_path, GOOD, PROBED), tmp_path / "tier", email="x@example.org", get=get)
    assert len(get.calls) == 2 and len(slept) >= 1 and all(p > 0 for p in slept)


# --- a rerun asks only for what is missing (#53) ---


def test_a_rerun_does_not_ask_crossref_about_a_row_already_written(tmp_path, slept):
    src, out = tsv(tmp_path, GOOD, PROBED), tmp_path / "tier"
    import_tier.import_tier(src, out, email="x@example.org", get=Crossref())
    slept.clear()
    get = Crossref()
    again = import_tier.import_tier(src, out, email="x@example.org", get=get)
    assert again.existing == 2 and again.written == 0
    assert get.calls == [] and slept == []


def test_a_rerun_after_a_transient_failure_asks_for_that_row_only(tmp_path, slept):
    """GOOD is lost to a 503 that outlasts the retries; the rerun writes it and re-asks nothing else."""
    src, out = tsv(tmp_path, GOOD, PROBED), tmp_path / "tier"
    fails = len(import_tier.papers._RETRY_DELAYS) + 1
    first = import_tier.import_tier(src, out, email="x@example.org", get=Flaky(503, fails=fails))
    assert first.transient == 1 and first.written == 1
    get = Crossref()
    again = import_tier.import_tier(src, out, email="x@example.org", get=get)
    assert again.written == 1 and again.existing == 1 and again.transient == 0
    assert len(get.calls) == 1


def test_a_second_set_from_the_same_paper_is_still_imported(tmp_path):
    """The skip is by set, not by DOI: one paper can design sets for two targets."""
    out = tmp_path / "tier"
    import_tier.import_tier(tsv(tmp_path, GOOD), out, email="x@example.org", get=Crossref())
    counts = import_tier.import_tier(tsv(tmp_path, GOOD, PROBED), out, email="x@example.org", get=Crossref())
    assert counts.existing == 1 and counts.written == 1


def test_a_changed_sequence_is_not_taken_for_the_entry_on_disk(tmp_path):
    out = tmp_path / "tier"
    import_tier.import_tier(tsv(tmp_path, GOOD), out, email="x@example.org", get=Crossref())
    changed = [*GOOD]
    changed[1] = "ACGTACGTACGTACGTAAAA"
    get = Crossref()
    counts = import_tier.import_tier(tsv(tmp_path, changed), out, email="x@example.org", get=get)
    assert len(get.calls) == 1 and counts.existing == 1  # asked, then its id is taken: never overwritten


def test_an_unreadable_entry_on_disk_does_not_stop_the_import(tmp_path):
    out = tmp_path / "tier"
    out.mkdir()
    (out / "broken.yaml").write_text("id: [unclosed")
    counts = import_tier.import_tier(tsv(tmp_path, GOOD), out, email="x@example.org", get=Crossref())
    assert counts.written == 1


def test_a_transient_failure_names_the_row_and_doi_on_stderr(tmp_path, capsys):
    import_tier.import_tier(
        tsv(tmp_path, GOOD), tmp_path / "tier", email="x@example.org", get=Flaky(503, fails=99)
    )
    seen = capsys.readouterr()
    assert "row 1" in seen.err and "10.9999/good.1" in seen.err
    assert "ACGT" not in seen.out + seen.err


# --- the earlier-paper columns (#67) -----------------------------------------------------

EARLIER = ["reviewed_designed_here", "earlier_doi", "earlier_doi_trace", "earlier_by"]
REV, TRC = "10.9999/earlier.rev", "10.9999/earlier.trc"


def tsv_earlier(tmp_path: Path, rows: list[list[str]], columns: list[str] | None = None) -> Path:
    """Rows shaped like GOOD, then some or all of the four earlier-paper columns."""
    cols = EARLIER if columns is None else columns
    p = tmp_path / "tier-export.tsv"
    lines = ["\t".join([*COLUMNS, *cols])] + ["\t".join(r) for r in rows]
    p.write_text("\n".join(lines) + "\n")
    return p


def run_one(tmp_path: Path, row: list[str], columns: list[str] | None = None) -> dict:
    out = tmp_path / "tier"
    src = tsv_earlier(tmp_path, [row], columns)
    import_tier.import_tier(src, out, email="x@example.org", get=Crossref())
    return yaml.safe_load(next(out.glob("*.yaml")).read_text())


def review_note(doc: dict) -> str:
    (item,) = doc["needs_review"]
    return item["note"]


def test_a_no_call_is_false_and_its_note_holds_the_review_doi(tmp_path):
    doc = run_one(tmp_path, [*GOOD, "no", REV, "", "review"])
    assert doc["citation"]["oligos_designed_here"] is False
    assert review_note(doc).startswith(import_tier.NOTE)
    assert f"Earlier paper (review): {REV}" in review_note(doc)


@pytest.mark.parametrize("call", ["yes", "unclear", ""])
def test_a_yes_an_unclear_and_a_blank_call_stay_null(tmp_path, call):
    doc = run_one(tmp_path, [*GOOD, call, "", "", ""])
    assert doc["citation"]["oligos_designed_here"] is None


def test_review_and_trace_dois_that_differ_both_appear_review_first(tmp_path):
    note = review_note(run_one(tmp_path, [*GOOD, "no", REV, TRC, "review"]))
    assert note.index(f"(review): {REV}") < note.index(f"(trace): {TRC}")


def test_only_a_trace_doi_is_labelled_as_the_traces(tmp_path):
    note = review_note(run_one(tmp_path, [*GOOD, "no", "", TRC, "trace"]))
    assert f"Earlier paper (trace): {TRC}" in note
    assert "(review)" not in note


def test_one_doi_from_both_readers_is_shown_once_with_both_labels(tmp_path):
    note = review_note(run_one(tmp_path, [*GOOD, "no", REV, REV, "both"]))
    assert note.count(REV) == 1 and f"(review and trace): {REV}" in note


def test_a_hand_file_doi_is_labelled_as_the_hand_files(tmp_path):
    note = review_note(run_one(tmp_path, [*GOOD, "no", REV, "", "hand"]))
    assert f"Earlier paper (hand file): {REV}" in note and "(review)" not in note


def test_a_yes_call_with_an_earlier_doi_shows_the_doi_and_stays_null(tmp_path):
    doc = run_one(tmp_path, [*GOOD, "yes", REV, "", "review"])
    assert doc["citation"]["oligos_designed_here"] is None
    assert REV in review_note(doc)


def test_a_file_without_the_four_columns_gives_todays_entry_field_for_field(tmp_path):
    out = tmp_path / "tier"
    import_tier.import_tier(tsv(tmp_path, GOOD), out, email="x@example.org", get=Crossref())
    doc = yaml.safe_load(next(out.glob("*.yaml")).read_text())
    assert doc["needs_review"] == [{"flag": "literature_mined", "note": import_tier.NOTE}]
    assert doc["citation"] == {
        "doi": "10.9999/good.1", "claim": None, "description": None, "design_year": 2015,
        "n_sequences_at_design": None, "doi_verified": True,
        "reference": "Quill et al. 2015. A made-up paper. J Fake", "oligos_designed_here": None,
    }  # fmt: skip


def test_blank_columns_write_the_same_bytes_as_no_columns(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    import_tier.import_tier(
        tsv(tmp_path / "a", GOOD), tmp_path / "a" / "t", email="x@example.org", get=Crossref()
    )
    blank = tsv_earlier(tmp_path / "b", [[*GOOD, "", "", "", ""]])
    import_tier.import_tier(blank, tmp_path / "b" / "t", email="x@example.org", get=Crossref())
    (a,) = (tmp_path / "a" / "t").glob("*.yaml")
    (b,) = (tmp_path / "b" / "t").glob("*.yaml")
    assert a.read_bytes() == b.read_bytes()


def test_required_is_unchanged():
    assert import_tier.REQUIRED == (
        "kind", "forward", "reverse", "probe", "designer", "designer_year",
        "target_status", "taxid", "target_name", "amplicon",
    )  # fmt: skip


@pytest.mark.parametrize("call", ["no", "yes", "unclear", ""])
def test_citation_doi_is_the_designers_in_every_case(tmp_path, call):
    doc = run_one(tmp_path, [*GOOD, call, REV, TRC, "both"])
    assert doc["citation"]["doi"] == "10.9999/good.1"


def test_a_no_row_with_earlier_dois_validates_and_loads(tmp_path):
    out = tmp_path / "tier"
    src = tsv_earlier(tmp_path, [[*GOOD, "no", REV, TRC, "review"]])
    import_tier.import_tier(src, out, email="x@example.org", get=Crossref())
    assay = registry.load_one(next(out.glob("*.yaml")))  # validates against the schema
    assert assay.citation.oligos_designed_here is False


def test_a_file_with_some_of_the_columns_reads_them_and_treats_the_rest_as_blank(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    doc = run_one(tmp_path / "a", [*GOOD, "no", TRC], ["reviewed_designed_here", "earlier_doi_trace"])
    assert doc["citation"]["oligos_designed_here"] is False
    assert f"Earlier paper (trace): {TRC}" in review_note(doc)
    doc = run_one(tmp_path / "b", [*GOOD, REV], ["earlier_doi"])
    assert doc["citation"]["oligos_designed_here"] is None
    assert f"Earlier paper (review): {REV}" in review_note(doc)


def test_an_unknown_call_refuses_the_file_before_any_lookup_or_write(tmp_path, capsys):
    out = tmp_path / "tier"
    src = tsv_earlier(tmp_path, [[*GOOD, "yes", "", "", ""], [*PROBED, "maybe", "", "", ""]])
    get = Crossref()
    with pytest.raises(SystemExit) as err:
        import_tier.import_tier(src, out, email="x@example.org", get=get)
    assert "row 2" in str(err.value) and "reviewed_designed_here" in str(err.value)
    assert not out.exists() and get.calls == []


def test_a_non_doi_earlier_value_is_left_out_of_the_note(tmp_path):
    note = review_note(run_one(tmp_path, [*GOOD, "no", "pmid:123", TRC, "review"]))
    assert "pmid:123" not in note and TRC in note


def test_a_row_shorter_than_the_header_still_imports(tmp_path):
    out = tmp_path / "tier"
    src = tmp_path / "tier-export.tsv"
    src.write_text("\t".join([*COLUMNS, *EARLIER]) + "\n" + "\t".join(GOOD) + "\n")  # no trailing cells
    counts = import_tier.import_tier(src, out, email="x@example.org", get=Crossref())
    assert counts.written == 1
    assert registry.load_one(next(out.glob("*.yaml"))).citation.oligos_designed_here is None


def test_an_unknown_call_in_a_row_that_is_skipped_anyway_does_not_refuse_the_file(tmp_path):
    incomplete = ["partial", *GOOD[1:], "maybe", "", "", ""]
    no_doi = [*GOOD[:4], "pmid:123", *GOOD[5:], "maybe", "", "", ""]
    src = tsv_earlier(tmp_path, [[*GOOD, "", "", "", ""], incomplete, no_doi])
    counts = import_tier.import_tier(src, tmp_path / "t", email="x@example.org", get=Crossref())
    assert (counts.written, counts.incomplete, counts.no_doi) == (1, 1, 1)


# --- design year of a `no` set (#67, decided 2026-12-31: null) ---------------------------------


@pytest.mark.parametrize("call", ["no", "No", " NO "])
def test_a_no_call_writes_a_null_design_year_and_keeps_the_designers_doi(tmp_path, call):
    doc = run_one(tmp_path, [*GOOD, call, REV, "", "review"])
    assert doc["citation"]["design_year"] is None
    assert doc["citation"]["doi"] == "10.9999/good.1"


@pytest.mark.parametrize("call", ["yes", "unclear", ""])
def test_any_other_call_keeps_the_design_year(tmp_path, call):
    doc = run_one(tmp_path, [*GOOD, call, REV, TRC, "both"])
    assert doc["citation"]["design_year"] == 2015


def test_a_no_draft_loads_and_lists_the_design_year_as_missing_for_promotion(tmp_path):
    out = tmp_path / "tier"
    import_tier.import_tier(
        tsv_earlier(tmp_path, [[*GOOD, "no", REV, "", "review"]]), out, email="x@example.org", get=Crossref()
    )
    assay = registry.load_one(next(out.glob("*.yaml")))
    assert assay.status.value == "draft"
    assert "citation.design_year" in assay.missing_for_active


def test_a_no_row_is_written_and_counted_like_any_other(tmp_path):
    src = tsv_earlier(tmp_path, [[*GOOD, "no", "", "", ""], [*BAD, "no", "", "", ""]])
    counts = import_tier.import_tier(src, tmp_path / "t", email="x@example.org", get=Crossref())
    assert (counts.written, counts.unconfirmed) == (1, 1)
