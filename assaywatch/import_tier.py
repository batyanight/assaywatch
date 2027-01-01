"""`assaywatch import-tier <tier-export.tsv>`: one draft entry per literature-mined set.

The input is a tier export of LitWatch's candidates file (`retro.py set-queue`,
`-candidates.tsv`): one row per candidate set, with the columns named in REQUIRED. Four
optional columns, `reviewed_designed_here`, `earlier_doi`, `earlier_doi_trace` and
`earlier_by`, are read when present (any subset; an absent one reads as blank). A `no` in
`reviewed_designed_here` writes `citation.oligos_designed_here: false`; `yes`, `unclear` and
blank leave it null; any other value refuses the file before a lookup or a write. The earlier
DOIs are appended to the `literature_mined` note, labelled review, trace or hand file.
`citation.doi` stays the designer's DOI. A `no` set also gets `citation.design_year: null`, because
the designer's year is not the year the oligos were designed (Batya, 2026-12-31). Every other row
keeps its year. Each row whose designer paper has a DOI that Crossref confirms becomes a draft entry in
`--out` (default `local/tier/`, gitignored), flagged `literature_mined`, an open
flag, so nothing mined can go live until a person has read the paper's own table.

An oligo with inosine (I) is written with N in `seq` and the original in `seq_as_written`, and
the draft's review note gives the oligo and position. A row whose draft fails the schema is
`invalid`: stderr names the field and the rule, never the sequence.

A row is skipped, and counted, when it is not a complete set with a target taxid
(`incomplete`), when its designer has no DOI (`no_doi`), or when Crossref does not
resolve the DOI (`unconfirmed`: Crossref's 404, or a record that does not match). A
lookup that still fails after `papers.crossref`'s retries with no answer about the DOI
(no connection, 429, 5xx) is counted as `transient` instead, and its row number and DOI
go to stderr. Requests are paced `_PACE_S` apart. A set already in `--out` (the same DOI,
taxid and oligos) is `existing` and is not looked up again, so rerunning the same command
asks Crossref only about the rows that were not written. An entry file is never
overwritten: a set that differs but gets an id already taken is counted `existing` too.
Sequences never reach the terminal.

In a tier entry `doi_verified: true` means only that Crossref resolves the DOI LitWatch
gave, not that the citation was curated; `literature_mined` is what keeps the entry out of
`registry/` (`registry.not_live_because`) until `assaywatch curate` has been run and the flag removed.

`registry/` and `pending/` are refused as `--out`: a mined entry is reviewed in
`local/tier/` and moved by a maintainer, never written straight into either.
"""

from __future__ import annotations

import argparse
import csv
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import yaml
from pydantic import ValidationError

from assaywatch import papers, registry
from assaywatch.review import ReviewFlag
from assaywatch.schema import Assay

#: LitWatch's candidates-file columns this reads (setqueue.QueueRow, README `set-queue`).
REQUIRED = (
    "kind", "forward", "reverse", "probe", "designer", "designer_year",
    "target_status", "taxid", "target_name", "amplicon",
)  # fmt: skip
#: Optional tier-export columns (LitWatch's earlier-paper columns, #67). Read when present, never required.
_EARLIER_CALLS = ("yes", "no", "unclear", "")
ROOT = Path(__file__).resolve().parents[1]
#: Seconds between Crossref lookups (#48): the one rate measured, 100 lookups at 1 a second
#: with every reply an answer. 2,806 rows take at least 2,806 s (47 minutes) plus latency.
_PACE_S = 1.0
REFUSED = ("registry", "pending")

NOTE = (
    "Mined from the literature by a script: oligos and amplicon come from an in-silico "
    "reading of the paper's text, not from a person reading its table. Read the paper's own "
    "table before this entry goes anywhere. The chemistry is guessed from whether a probe is "
    "present, and amplicon_bp is LitWatch's in-silico value, not a measurement: check both."
)


@dataclass
class Counts:
    read: int = 0
    written: int = 0
    unconfirmed: int = 0
    no_doi: int = 0
    incomplete: int = 0
    existing: int = 0
    transient: int = 0
    invalid: int = 0

    def line(self) -> str:
        return (
            f"read {self.read}, written {self.written}, skipped: unconfirmed {self.unconfirmed}, "
            f"no_doi {self.no_doi}, incomplete {self.incomplete}, invalid {self.invalid}, "
            f"existing {self.existing}, "
            f"transient {self.transient}"
        )


def _check_out(out: Path) -> None:
    # By identity, not spelling: APFS ignores case, and a symlink resolves to its target.
    # Every existing ancestor of --out (itself included) is compared with samefile.
    here = out.resolve()
    ancestors = [p for p in (here, *here.parents) if p.exists()]
    for base in {ROOT, Path.cwd().resolve()}:
        for name in REFUSED:
            guarded = base / name
            if guarded.exists() and any(os.path.samefile(a, guarded) for a in ancestors):
                raise SystemExit(
                    f"import-tier: refusing --out {out}: {name}/ is reviewed by hand, never written here"
                )


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_")


def _cell(row: dict[str, str], key: str) -> str:
    """A stripped cell; "" when the column is absent or the row is shorter than the header."""
    return (row.get(key) or "").strip()


def _skip_reason(row: dict[str, str]) -> str | None:
    """`incomplete` or `no_doi` when the row is skipped before any lookup, else None."""
    if (
        row["kind"] != "complete"
        or not row["forward"]
        or not row["reverse"]
        or not row["taxid"].isdigit()
        or row["taxid"] == "0"
    ):
        return "incomplete"
    if not row["designer"].strip().startswith("10."):
        return "no_doi"
    return None


def _earlier_note(row: dict[str, str]) -> str:
    """The earlier paper's DOIs as free text for the review flag's note; "" when there is none.

    Review's DOI first, the trace's second, each labelled. `earlier_doi` is labelled by
    `earlier_by`: `hand` is the hand file's, `trace` is the trace's, anything else the review's.
    Only values that start with "10." are shown. One DOI that both columns hold is shown once
    with both labels. Absent columns read as blank.
    """
    first = _cell(row, "earlier_doi")
    second = _cell(row, "earlier_doi_trace")
    by = _cell(row, "earlier_by").lower()
    first_label = {"hand": "hand file", "trace": "trace"}.get(by, "review")
    found: list[tuple[str, list[str]]] = []
    for doi, label in ((first, first_label), (second, "trace")):
        if not doi.startswith("10."):
            continue
        for seen, labels in found:
            if seen.lower() == doi.lower():
                if label not in labels:
                    labels.append(label)
                break
        else:
            found.append((doi, [label]))
    return " ".join(f"Earlier paper ({' and '.join(labels)}): {doi}." for doi, labels in found)


def _check_calls(rows: list[dict[str, str]], src: Path) -> None:
    """Refuse the whole file when a row that would be looked up has a `reviewed_designed_here`
    value LitWatch does not write. A row skipped as incomplete or without a DOI is not read."""
    for n, row in enumerate(rows, start=1):
        if _skip_reason(row) is None and _cell(row, "reviewed_designed_here").lower() not in _EARLIER_CALLS:
            raise SystemExit(
                f"import-tier: {src}: row {n}: reviewed_designed_here is not yes, no, unclear or blank"
            )


def _oligo(seq: str) -> dict[str, str]:
    """An oligo as the registry stores it: inosine (I) is N in `seq`, the original in `seq_as_written`."""
    seq = seq.strip()
    if "I" not in seq.upper():
        return {"seq": seq}
    return {"seq": seq.upper().replace("I", "N"), "seq_as_written": seq.upper()}


def _inosine_note(row: dict[str, str]) -> str:
    """Where the source oligos hold inosine, for the review note ("" when none). Positions, never bases."""
    found = []
    for name in ("forward", "reverse", "probe"):
        where = [str(i) for i, b in enumerate(row[name].strip().upper(), start=1) if b == "I"]
        if where:
            found.append(f"{name} position {', '.join(where)}")
    if not found:
        return ""
    return (
        f"The source has inosine at {'; '.join(found)}: written as N in seq, "
        "with the original in seq_as_written."
    )


def _invalid_reason(err: ValidationError) -> str:
    """Field and rule of the first failure, bases removed (a pydantic message can echo the value)."""
    first = err.errors()[0]
    field = ".".join(str(p) for p in first["loc"])
    rule = re.sub(r"[ACGTURYSWKMBDHVNI]{6,}", "<seq>", first["msg"])
    return f"{field}: {rule}"


def _entry(row: dict[str, str], cit: papers.Citation, doi: str) -> dict:
    year = int(row["designer_year"] or 0) or cit.year
    if _cell(row, "reviewed_designed_here").lower() == "no":
        year = None  # the designer paper printed these oligos but did not design them (#67)
    author = cit.first_author
    reference = f"{author} et al. {cit.year}. {cit.title}. {cit.journal}".strip()
    probe = row["probe"].strip()
    amplicon = int(row["amplicon"] or 0)
    inosine = _inosine_note(row)
    doc: dict = {
        "id": "_".join(
            p for p in (_slug(row["target_name"]), "mined", _slug(author), str(cit.year or "")) if p
        ),
        "name": f"{row['target_name']} (literature-mined, {author} {cit.year})",
        "target": {"taxid": int(row["taxid"]), "taxon_name": row["target_name"]},
        "chemistry": "hydrolysis_probe" if probe else "conventional",
        "oligos": {"forward": _oligo(row["forward"]), "reverse": _oligo(row["reverse"])},
        "citation": {
            "doi": doi,
            "design_year": year,
            "doi_verified": True,
            "reference": reference,
        },
        "status": "draft",
        "needs_review": [
            {
                "flag": ReviewFlag.literature_mined.value,
                "note": " ".join(p for p in (NOTE, inosine, _earlier_note(row)) if p),
            }
        ],
    }
    if _cell(row, "reviewed_designed_here").lower() == "no":
        doc["citation"]["oligos_designed_here"] = False
    if probe:
        doc["oligos"]["probe"] = _oligo(probe)
    if amplicon > 0:
        doc["amplicon_bp"] = amplicon
    return doc


#: What makes two sets the same one: DOI, taxid, forward, reverse, probe. Not the DOI
#: alone, because one paper can design sets for several targets.
SetKey = tuple[str, int, str, str, str]


def _set_key(doi: str, taxid: int, *seqs: str) -> SetKey:
    forward, reverse, probe = (s.strip().upper() for s in seqs)
    # Inosine is stored as N, so a row with I finds its own draft on a rerun.
    return doi.lower(), taxid, forward.replace("I", "N"), reverse.replace("I", "N"), probe.replace("I", "N")


def _already_written(out: Path) -> set[SetKey]:
    """The sets in `out`. A file that does not load is left out, so its row is asked again."""
    keys = set()
    for path in sorted(Path(out).glob("*.yaml")):
        try:
            a = registry.load_one(path)
        except (ValueError, yaml.YAMLError):
            continue
        o = a.oligos
        if a.citation.doi and a.target.taxid and o.forward and o.reverse:
            probe = o.probe.seq if o.probe else ""
            keys.add(_set_key(a.citation.doi, a.target.taxid, o.forward.seq, o.reverse.seq, probe))
    return keys


def import_tier(
    src: Path, out: Path, *, email: str, get: papers.Get | None = None, dry_run: bool = False
) -> Counts:
    _check_out(out)
    get = get or papers.http()
    with Path(src).open(newline="") as fh:
        reader = csv.DictReader(fh, delimiter="\t")
        missing = [c for c in REQUIRED if c not in (reader.fieldnames or [])]
        if missing:
            raise SystemExit(f"import-tier: {src} lacks columns {', '.join(missing)}")
        rows = list(reader)
    _check_calls(rows, src)
    counts = Counts()
    written = _already_written(out)
    asked = False
    for row in rows:
        counts.read += 1
        reason = _skip_reason(row)
        if reason == "incomplete":
            counts.incomplete += 1
            continue
        if reason == "no_doi":
            counts.no_doi += 1
            continue
        doi = row["designer"].strip()
        if _set_key(doi, int(row["taxid"]), row["forward"], row["reverse"], row["probe"]) in written:
            counts.existing += 1
            continue
        if asked:
            papers._sleep(_PACE_S)
        asked = True
        cit, transient = papers._crossref_lookup(doi, get, email=email)
        if transient:
            counts.transient += 1
            print(f"import-tier: row {counts.read}: no answer from Crossref about {doi}", file=sys.stderr)
            continue
        ok = False
        if cit is not None:
            reference = f"{cit.first_author} et al. {cit.year}"
            ok, _ = papers.citation_matches(cit, cit.year, reference)
        if cit is None or not ok:
            counts.unconfirmed += 1
            continue
        try:
            assay = Assay.model_validate(_entry(row, cit, doi))
        except ValidationError as err:
            print(f"import-tier: row {counts.read} invalid, skipped: {_invalid_reason(err)}", file=sys.stderr)
            counts.invalid += 1
            continue
        except ValueError:
            print(f"import-tier: row {counts.read} does not validate; skipped", file=sys.stderr)
            counts.incomplete += 1
            continue
        path = Path(out) / f"{assay.id}.yaml"
        if path.exists():
            counts.existing += 1
            continue
        if not dry_run:
            registry.write(assay, path)
        counts.written += 1
    return counts


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="assaywatch import-tier",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument(
        "tier_export", type=Path, help="tier-export.tsv, from LitWatch's set-queue candidates file"
    )
    ap.add_argument(
        "--out", type=Path, default=Path("local/tier"), help="where the drafts go (default local/tier/)"
    )
    ap.add_argument("--email", required=True, help="contact address for Crossref")
    ap.add_argument("--dry-run", action="store_true", help="count what would be written; write nothing")
    args = ap.parse_args(argv)
    counts = import_tier(args.tier_export, args.out, email=args.email, dry_run=args.dry_run)
    print(("dry run: " if args.dry_run else "") + counts.line())
    return 0


if __name__ == "__main__":
    sys.exit(main())
