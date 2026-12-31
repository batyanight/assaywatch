#!/usr/bin/env python3
"""AssayWatch's call beside Knight 2025's measured Ct change, template by template (#36).

    python scripts/knight_confusion.py local/knight2025-supplement
    python scripts/knight_confusion.py local/knight2025-supplement --out local/knight2025-confusion

Read-only. It scores Knight B et al.'s 228 synthetic templates with `score.screen_record`
exactly as it ships (config.yaml untouched), and sets the call beside the paper's label
"Ct change over 3, or not detected". Source: Knight B et al., "Using machine learning
models to predict the impact of template mismatches on polymerase chain reaction assay
performance", Sci Rep 2025, doi:10.1038/s41598-025-98444-8 (PMC12064694, CC BY),
Supplementary File 1. The two supplementary files are inputs only and stay out of git;
the per-template table this writes goes to `--out`, which defaults to the gitignored
`local/`. The record of the run is docs/journal/2026-12-30-knight-2025-confusion-table.md.

THE OLIGOS COME FROM THE TEMPLATES. Each template string marks the primer sites with
`[]`, the probe site with `()`, a substitution with a lower-case letter and a deleted
base with `-`. An upper-case base inside a site is one the oligo matches, so the
oligo is read, position by position, from whichever template of the assay shows that
position upper case (`read_oligos`). A position no template shows, or that two
templates show differently, is unknown. The forward primer is the first `[]` site as
written, the reverse primer the reverse complement of the second, and the probe the
`()` site as written (a probe's strand does not change its score).

AN UNKNOWN OLIGO BASE IS NOT GUESSED. Every base the files allow there is tried
(`oligo_choices`) and the template counts as scored only when every choice gives the
same call and the same total penalty; otherwise the files do not determine the score
and the template is reported as such.

THE LABEL (`significantly_changed`). Knight's rule as the 2026-12-15 journal read it
from the paper's full text: the Ct change is the template's average Ct minus the
perfect-match control's, at each of 50, 500, 5,000 and 50,000 copies per reaction; a
copy number counts when the change is over 3 or the template was not detected (`ND`);
the template is changed when two or more copy numbers count. The control is the one
run in the same study, averaged if there are two, else the mean of the assay's
controls (`reference_ct`). This reproduces the classifier sheet's split exactly (90
changed, 138 not), which is how the reading was checked.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import itertools
import re
import statistics
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

FILE1 = "41598_2025_98444_MOESM1_ESM.xlsx"
FILE2 = "41598_2025_98444_MOESM2_ESM.xlsx"
#: First 16 hex digits of each file's SHA-256, as recorded on 2026-12-28.
SHA256_PREFIX = {FILE1: "f9f917c27c3a5462", FILE2: "c6ee6434301bd9d3"}
CONTROL_ID = "Positive Control (Perfect Match)"
COPIES = (50, 500, 5000, 50000)
#: Assay names in the files that are the same primer and probe design as another
#: (the second takes its oligos from the first's templates too). `main` checks that
#: the two agree at every position either one shows before it pools them.
SAME_DESIGN = {"Japan_N": "Japan_N2"}
#: Most oligo choices tried for one template; above it the template is reported as
#: undetermined rather than enumerated.
MAX_CHOICES = 4096
COMP = str.maketrans("ACGT?", "TGCA?")

TOKEN = re.compile(r"\[([^\]\[()]*)\]|\(([^\]\[()]*)\)|([^\]\[()]+)")


# --- reading a marked template --------------------------------------------------


@dataclass(frozen=True)
class MarkedSite:
    """One binding site as Knight writes it, in the template's sense."""

    role: str  # primer | probe
    text: str  # as written: upper case matches, lower case substitutes, `-` deleted
    substitutions: tuple[int, ...]  # positions within the site
    deletions: tuple[int, ...]


@dataclass(frozen=True)
class Template:
    record: str  # the sequence an assay would meet: upper case, deletions removed
    sites: tuple[MarkedSite, ...]  # forward primer, probe, reverse primer, in written order


def parse_template(marked: str) -> Template:
    """Split one marked template into its record sequence and its three sites."""
    sites: list[MarkedSite] = []
    record: list[str] = []
    pos = 0
    for m in TOKEN.finditer(marked):
        if m.start() != pos:
            raise ValueError(f"unbalanced brackets near position {pos}: {marked!r}")
        pos = m.end()
        primer, probe, flank = m.groups()
        text = primer if primer is not None else probe
        if text is None:
            record.append(flank)
            continue
        sites.append(
            MarkedSite(
                "primer" if primer is not None else "probe",
                text,
                tuple(i for i, c in enumerate(text) if c.islower()),
                tuple(i for i, c in enumerate(text) if c == "-"),
            )
        )
        record.append(text)
    if pos != len(marked):
        raise ValueError(f"unbalanced brackets near position {pos}: {marked!r}")
    if [s.role for s in sites].count("primer") != 2 or [s.role for s in sites].count("probe") != 1:
        raise ValueError(f"expected two primer sites and one probe site: {marked!r}")
    return Template("".join(record).replace("-", "").upper(), tuple(sites))


def read_oligos(marked_templates: list[str]) -> list[str]:
    """Each site's oligo in template sense, `?` where no template settles a base."""
    parsed = [parse_template(t) for t in marked_templates]
    lengths = {tuple(len(s.text) for s in p.sites) for p in parsed}
    if len(lengths) != 1:
        raise ValueError(f"site lengths differ between templates: {sorted(lengths)}")
    out = []
    for i, n in enumerate(next(iter(lengths))):
        seen = [{p.sites[i].text[j] for p in parsed if p.sites[i].text[j].isupper()} for j in range(n)]
        out.append("".join(next(iter(b)) if len(b) == 1 else "?" for b in seen))
    return out


def revcomp(seq: str) -> str:
    return seq.upper().translate(COMP)[::-1]


def assay_oligos(site_oligos: list[str]) -> tuple[str, str, str]:
    """(forward, reverse, probe) from the three template-sense site readings."""
    first, probe, second = site_oligos
    return first, revcomp(second), probe


def oligo_choices(oligo: str, site_text: str) -> list[str]:
    """Every oligo the files allow, given one template's marking of the same site.

    At a `?` the oligo base is any of A, C, G, T, except that where this template
    marks a substitution the oligo cannot be the template's own base there.
    """
    options = []
    for o, t in zip(oligo, site_text, strict=True):
        if o != "?":
            options.append(o)
        elif t.islower():
            options.append("".join(b for b in "ACGT" if b != t.upper()))
        else:
            options.append("ACGT")
    return ["".join(c) for c in itertools.product(*options)]


# --- the label ------------------------------------------------------------------


def _is_nd(v: Any) -> bool:
    return v is not None and not isinstance(v, (int, float))


def significantly_changed(
    ct: list[Any], ref: list[float], threshold: float = 3.0, min_changed: int = 2
) -> bool:
    """Knight's label: Ct up by more than `threshold`, or not detected, at `min_changed` copy numbers.

    A blank cell (a copy number not run) counts neither way.
    """
    n = 0
    for c, r in zip(ct, ref, strict=True):
        if c is None:
            continue
        if _is_nd(c) or c - r > threshold:
            n += 1
    return n >= min_changed


def reference_ct(study: str, assay: str, controls: dict[tuple[str, str], list[list[float]]]) -> list[float]:
    """The perfect-match control of the same study (averaged), else the assay's mean control."""
    rows = controls.get((study, assay)) or [r for (_, a), v in controls.items() if a == assay for r in v]
    return [statistics.mean(r[i] for r in rows) for i in range(len(rows[0]))]


def max_delta_ct(ct: list[Any], ref: list[float]) -> float | None:
    """The largest numeric Ct change over the copy numbers; ND and blanks are skipped."""
    vals = [c - r for c, r in zip(ct, ref, strict=True) if c is not None and not _is_nd(c)]
    return max(vals) if vals else None


# --- reading the files ----------------------------------------------------------


def sha256_prefix(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def load(indir: Path) -> tuple[list[tuple], list[tuple], dict[str, int]]:
    """Template Details rows, Full Experiment Result rows, and the classifier sheet's split."""
    import openpyxl

    for name, want in SHA256_PREFIX.items():
        got = sha256_prefix(indir / name)
        if got != want:
            raise SystemExit(f"{name}: SHA-256 starts {got}, expected {want}")
    wb = openpyxl.load_workbook(indir / FILE1, read_only=True, data_only=True)
    td = [r for r in list(wb["Template Details"].iter_rows(values_only=True))[1:] if any(r)]
    fr = [r[:7] for r in list(wb["Full Experiment Result"].iter_rows(values_only=True))[1:] if any(r[:7])]
    wb2 = openpyxl.load_workbook(indir / FILE2, read_only=True, data_only=True)
    rows = list(wb2["CT > 3 or ND"].iter_rows(values_only=True))
    head = rows[0]
    rf = next(r for r in rows[1:] if r[0] == "Random Forest")
    sens, spec = rf[head.index("10 Fold CV Sensitivity")], rf[head.index("10 Fold CV Specificity")]
    # The changed/not-changed split of the templates that gives both fractions exactly.
    n = len(td)

    def exact(f: float, k: int) -> bool:
        return k > 0 and abs(round(f * k) / k - f) < 1e-12

    fits = [p for p in range(1, n) if exact(sens, p) and exact(spec, n - p)]
    split = {"changed": fits[0], "not_changed": n - fits[0], "n_fits": len(fits)}
    return td, fr, split


def knight_counts(row: tuple, first_is_p1: bool) -> tuple[list[int], list[int]]:
    """Knight's own substitution and deletion counts per site, in written order.

    Template Details gives `% MM` and `# Del` (despite its name, a fraction of the
    oligo length too) for P1, P2 and the probe, with lengths. Knight's P1 is the
    first written primer site in some assays and the second in others, so the
    caller says which.
    """
    pct_mm, pct_del, length = row[3:6], row[6:9], row[9:12]
    mm = [round(pct_mm[i] * length[i]) for i in range(3)]
    dl = [round(pct_del[i] * length[i]) for i in range(3)]
    order = [0, 2, 1] if first_is_p1 else [1, 2, 0]
    return [mm[i] for i in order], [dl[i] for i in order]


# --- scoring --------------------------------------------------------------------


def make_assay(name: str, fwd: str, rev: str, probe: str):
    from assaywatch.schema import Assay

    return Assay.model_validate(
        {
            "id": "KNIGHT2025_" + re.sub(r"[^A-Za-z0-9_.-]", "_", name),
            "name": f"{name} (Knight 2025 template set)",
            "target": {"taxid": 2697049, "taxon_name": "Severe acute respiratory syndrome coronavirus 2"},
            "chemistry": "hydrolysis_probe",
            "oligos": {"forward": {"seq": fwd}, "reverse": {"seq": rev}, "probe": {"seq": probe}},
            "citation": {"doi": "10.1038/s41598-025-98444-8"},
            "status": "draft",
        }
    )


def score_template(name: str, site_oligos: list[str], tpl: Template, cfg: dict) -> dict[str, Any]:
    """Score one template under every oligo the files allow; scored only if all agree."""
    from assaywatch.score import screen_record

    per_site = [oligo_choices(o, s.text) for o, s in zip(site_oligos, tpl.sites, strict=True)]
    n = 1
    for c in per_site:
        n *= len(c)
    if n > MAX_CHOICES:
        return {"status": "undetermined", "n_choices": n, "outcomes": ""}
    outcomes = Counter()
    last = None
    for combo in itertools.product(*per_site):
        fwd, rev, probe = assay_oligos(list(combo))
        call = screen_record(make_assay(name, fwd, rev, probe), "template", tpl.record, cfg)
        outcomes[(call.call, call.penalty)] += 1
        last = call
    out = {"n_choices": n, "outcomes": ";".join(f"{c}:{p}" for c, p in sorted(outcomes, key=str))}
    if len(outcomes) > 1:
        return {"status": "undetermined", **out}
    row = last.as_row()
    return {
        "status": "scored",
        **out,
        "call": last.call,
        "penalty": last.penalty,
        "fwd_penalty": row["fwd_penalty"],
        "rev_penalty": row["rev_penalty"],
        "probe_penalty": row["probe_penalty"],
        "fwd_mm_from_3prime": row["fwd_mm_from_3prime"],
        "rev_mm_from_3prime": row["rev_mm_from_3prime"],
        "probe_mm_from_3prime": row["probe_mm_from_3prime"],
        "reason": last.reason,
    }


# --- tables ---------------------------------------------------------------------


def frac(k: int, n: int) -> str:
    return f"{k}/{n} ({k / n:.2f})" if n else f"{k}/0 (n/a)"


def confusion(rows: list[dict], positive_calls: set[str], label: str = "changed") -> dict[str, int]:
    c = Counter()
    for r in rows:
        pred = r["call"] in positive_calls
        c[("T" if pred == r[label] else "F") + ("P" if pred else "N")] += 1
    return {k: c[k] for k in ("TP", "FN", "FP", "TN")}


def sens_spec(c: dict[str, int]) -> tuple[str, str]:
    return frac(c["TP"], c["TP"] + c["FN"]), frac(c["TN"], c["TN"] + c["FP"])


def md_table(head: list[str], body: list[list[Any]]) -> str:
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    lines += ["| " + " | ".join(str(x) for x in r) + " |" for r in body]
    return "\n".join(lines)


def band(p: float | None) -> str:
    if p is None:
        return "no penalty (no_amplicon)"
    if p == 0:
        return "0"
    if p <= 1:
        return "over 0, to 1"
    if p <= 3:
        return "over 1, to 3"
    if p <= 6:
        return "over 3, to 6"
    return "over 6"


BANDS = ["0", "over 0, to 1", "over 1, to 3", "over 3, to 6", "over 6", "no penalty (no_amplicon)"]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("indir", type=Path, help="folder holding Knight 2025's two supplementary .xlsx files")
    ap.add_argument("--out", type=Path, default=REPO / "local" / "knight2025-confusion")
    ap.add_argument("--config", type=Path, default=None, help="config.yaml (default: the repo's)")
    args = ap.parse_args(argv)

    from scipy.stats import spearmanr

    from assaywatch.score import load_config

    cfg = load_config(args.config)
    td, fr, split = load(args.indir)
    out: list[str] = []

    def say(s: str = "") -> None:
        out.append(s)

    # ---- the four points, before any join --------------------------------------
    say("## Inputs")
    say(f"- {FILE1}: SHA-256 starts {sha256_prefix(args.indir / FILE1)}")
    say(f"- {FILE2}: SHA-256 starts {sha256_prefix(args.indir / FILE2)}")
    say(f"- Template Details: {len(td)} rows; Full Experiment Result: {len(fr)} rows")
    say()

    by_assay: dict[str, list[tuple]] = defaultdict(list)
    for r in td:
        by_assay[r[0]].append(r)
    say("## Point 1: assays and designs")
    oligos: dict[str, list[str]] = {}
    for a, rows in by_assay.items():
        oligos[a] = read_oligos([r[2] for r in rows])
    for a, b in SAME_DESIGN.items():
        oa, ob = oligos[a], oligos[b]
        agree = all(
            x == y or "?" in (x, y)
            for sa, sb in zip(oa, ob, strict=True)
            for x, y in zip(sa, sb, strict=True)
        )
        known = sum(
            x != "?" and y != "?" for sa, sb in zip(oa, ob, strict=True) for x, y in zip(sa, sb, strict=True)
        )
        total = sum(len(s) for s in oa)
        say(
            f"- {a} ({len(by_assay[a])} templates) and {b} ({len(by_assay[b])} templates): sites of the same "
            f"lengths, and the oligos agree at {known} of {total} positions both show, with no disagreement: "
            f"{'same design' if agree else 'DIFFERENT'}"
        )
        if not agree:
            raise SystemExit(f"{a} and {b} disagree; SAME_DESIGN is wrong")
        pooled = read_oligos([r[2] for r in by_assay[a] + by_assay[b]])
        oligos[a] = oligos[b] = pooled
    say(f"- {len(by_assay)} assay names, {len(by_assay) - len(SAME_DESIGN)} distinct designs")
    unknown = {a: sum(s.count("?") for s in o) for a, o in oligos.items()}
    say()
    say(
        md_table(
            [
                "Assay",
                "Templates",
                "Forward (5'-3')",
                "Probe (template sense)",
                "Reverse (5'-3')",
                "Unread bases",
            ],
            [
                [a, len(by_assay[a]), fwd, probe, rev, unknown[a]]
                for a in sorted(by_assay)
                for fwd, rev, probe in [assay_oligos(oligos[a])]
            ],
        )
    )
    say()

    say("## Point 2: template IDs")
    ids = Counter(r[1] for r in td)
    pairs = Counter((r[0], r[1]) for r in td)
    say(
        f"- Template Details: {len(td)} rows, {len(ids)} distinct IDs, {len(pairs)} distinct (assay, ID) pairs"
    )
    for tid, n in sorted(ids.items()):
        if n > 1:
            where = sorted({r[0] for r in td if r[1] == tid})
            seqs = {r[2] for r in td if r[1] == tid}
            same = "identical sequences" if len(seqs) == 1 else f"{len(seqs)} different sequences"
            say(f"  - {tid!r}: {n} rows, assays {', '.join(where)}, {same}")
    fids = Counter(r[2] for r in fr)
    fpairs = Counter((r[1], r[2]) for r in fr if r[2] != CONTROL_ID)
    n_ctrl = fids[CONTROL_ID]
    say(
        f"- Full Experiment Result: {len(fr)} rows = {len(fr) - n_ctrl} template rows + {n_ctrl} rows of "
        f"{CONTROL_ID!r}; {len(fids)} distinct IDs = {len(ids)} template IDs + the control ID"
    )
    say(f"- Every (assay, ID) pair occurs as often in one sheet as in the other: {fpairs == pairs}")
    if fpairs != pairs:
        raise SystemExit("the two sheets do not pair up")
    say()

    controls: dict[tuple[str, str], list[list[float]]] = defaultdict(list)
    for r in fr:
        if r[2] == CONTROL_ID:
            controls[(r[0], r[1])].append(list(r[3:7]))
    muts = [r for r in fr if r[2] != CONTROL_ID]
    own = sum((r[0], r[1]) in controls for r in muts)
    say("## Point 3: the perfect-match reference")
    say(
        f"- {n_ctrl} control rows in {len(controls)} (study, assay) pairs; every assay has at least one: "
        f"{all(any(a == x for _, x in controls) for a in by_assay)}"
    )
    say(
        f"- {own} of {len(muts)} template rows have a control in their own study; the other {len(muts) - own} take the assay's mean control"
    )
    say()

    nd = sum(_is_nd(v) for r in muts for v in r[3:7])
    blank = sum(v is None for r in muts for v in r[3:7])
    say("## Point 4: cells that are not numbers")
    say(
        f"- Template rows: {nd} ND cells and {blank} blank cells, of {4 * len(muts)}; control rows: {sum(_is_nd(v) or v is None for r in fr if r[2] == CONTROL_ID for v in r[3:7])}"
    )
    for i, c in enumerate(COPIES):
        say(
            f"  - {c} copies: {sum(_is_nd(r[3 + i]) for r in muts)} ND, {sum(r[3 + i] is None for r in muts)} blank"
        )
    say()

    # ---- the join and the label -------------------------------------------------
    # k-th row of an (assay, ID) in one sheet with the k-th in the other. Where an ID
    # repeats within an assay its rows' sequences are identical (checked above), so
    # the order cannot change a score.
    def marked_counts(tpl: Template) -> tuple[list[int], list[int]]:
        return [len(s.substitutions) for s in tpl.sites], [len(s.deletions) for s in tpl.sites]

    def p1_readings(r: tuple, tpl: Template) -> list[bool]:
        """Which written primer site Knight's P1 can be, from the row's own lengths.

        The order varies row by row within an assay (in CDC-N1, P1 is 20 nt on some
        rows and 24 nt on others), so it is read per row; where both primers are the
        same length both readings are allowed.
        """
        first, second = len(tpl.sites[0].text), len(tpl.sites[2].text)
        out = [flag for flag, n in ((True, first), (False, second)) if n == r[9]]
        return out or [True, False]

    n_swapped = 0

    taken: Counter = Counter()
    fr_by_key: dict[tuple, list[tuple]] = defaultdict(list)
    for r in muts:
        fr_by_key[(r[1], r[2])].append(r)
    table: list[dict[str, Any]] = []
    for r in td:
        key = (r[0], r[1])
        res = fr_by_key[key][taken[key]]
        taken[key] += 1
        ref = reference_ct(res[0], res[1], controls)
        ct = list(res[3:7])
        tpl = parse_template(r[2])
        mm, dels = marked_counts(tpl)
        readings = p1_readings(r, tpl)
        flag = next((f for f in readings if knight_counts(r, f) == (mm, dels)), readings[0])
        n_swapped += not flag
        knight_mm, knight_del = knight_counts(r, flag)
        row = {
            "assay": r[0],
            "template_id": r[1],
            "study": res[0],
            "has_deletion": any(dels),
            "marks_match_knight_counts": mm == knight_mm and dels == knight_del,
            "subs_fwd_probe_rev": ",".join(map(str, mm)),
            "dels_fwd_probe_rev": ",".join(map(str, dels)),
            "knight_subs_fwd_probe_rev": ",".join(map(str, knight_mm)),
            "knight_dels_fwd_probe_rev": ",".join(map(str, knight_del)),
            "changed": significantly_changed(ct, ref),
            "max_delta_ct": max_delta_ct(ct, ref),
            "any_nd": any(_is_nd(v) for v in ct),
            **{
                f"changed_{c}": significantly_changed([ct[i]], [ref[i]], 3.0, 1) for i, c in enumerate(COPIES)
            },
            "changed_blank_as_nd": significantly_changed(["ND" if v is None else v for v in ct], ref),
            "changed_assay_mean_ref": significantly_changed(ct, reference_ct("", res[1], controls)),
            "changed_gt1": significantly_changed(ct, ref, 1.0),
            "changed_gt5": significantly_changed(ct, ref, 5.0),
            **{f"ct_{c}": ct[i] for i, c in enumerate(COPIES)},
            **{f"ref_{c}": round(ref[i], 3) for i, c in enumerate(COPIES)},
        }
        row.update(score_template(r[0], oligos[r[0]], tpl, cfg))
        table.append(row)

    n_changed = sum(r["changed"] for r in table)
    say("## The label")
    say(
        f"- Changed (Ct change over 3 or ND at two or more copy numbers): {frac(n_changed, len(table))}; "
        f"the classifier sheet's random-forest fractions imply {split['changed']} changed and "
        f"{split['not_changed']} not: {'match' if (n_changed, len(table) - n_changed) == (split['changed'], split['not_changed']) else 'NO MATCH'}"
    )
    say(f"- Blank cells counted as ND instead: {sum(r['changed_blank_as_nd'] for r in table)} changed")
    say(
        f"- Reference always the assay's mean control instead: {sum(r['changed_assay_mean_ref'] for r in table)} changed"
    )
    say(
        f"- Threshold 1: {sum(r['changed_gt1'] for r in table)} changed; threshold 5: {sum(r['changed_gt5'] for r in table)} changed"
    )
    say(f"- Split check: {split['n_fits']} split(s) of {len(table)} reproduce both fractions")
    say()
    say("## Marks against Knight's own counts")
    say(
        f"- Knight's P1 is the second written primer site on {n_swapped} of {len(table)} rows (read from each row's lengths)"
    )
    agree = [r for r in table if r["marks_match_knight_counts"]]
    say(
        f"- Templates whose marks give Knight's substitution and deletion counts for all three sites: {frac(len(agree), len(table))}"
    )
    for r in table:
        if not r["marks_match_knight_counts"]:
            say(
                f"  - {r['assay']} / {r['template_id']}: marked subs {r['subs_fwd_probe_rev']} dels "
                f"{r['dels_fwd_probe_rev']}; Knight subs {r['knight_subs_fwd_probe_rev']} dels "
                f"{r['knight_dels_fwd_probe_rev']} (forward, probe, reverse)"
            )
    say()

    # ---- groups -----------------------------------------------------------------
    scored = [r for r in table if r["status"] == "scored"]
    main_set = [r for r in scored if not r["has_deletion"]]
    del_set = [r for r in scored if r["has_deletion"]]
    undet = [r for r in table if r["status"] == "undetermined"]
    say("## What could be scored")
    say(f"- Scored, substitutions only: {len(main_set)}")
    say(f"- Scored, with a deletion in a binding site (counted separately): {len(del_set)}")
    say(f"- Not determined by the files: {len(undet)}")
    for r in undet:
        say(
            f"  - {r['assay']} / {r['template_id']} ({'changed' if r['changed'] else 'not changed'}): "
            f"{r['n_choices']} oligo choices; outcomes {r['outcomes'] or 'not enumerated'}"
        )
    say()

    calls = ["detect", "reduced", "fail", "no_amplicon", "indeterminate"]

    def call_table(rows: list[dict], title: str) -> None:
        say(f"### {title} (n = {len(rows)})")
        body = []
        for c in calls:
            k = [r for r in rows if r["call"] == c]
            if k:
                body.append([c, sum(r["changed"] for r in k), sum(not r["changed"] for r in k), len(k)])
        body.append(
            ["total", sum(r["changed"] for r in rows), sum(not r["changed"] for r in rows), len(rows)]
        )
        say(md_table(["AssayWatch call", "Changed", "Not changed", "Total"], body))
        say()
        for name, pos in (
            (
                "not detected = reduced, fail or no_amplicon (the repo's reading for a probe assay)",
                {"reduced", "fail", "no_amplicon"},
            ),
            ("not detected = fail or no_amplicon", {"fail", "no_amplicon"}),
        ):
            c = confusion(rows, pos)
            se, sp = sens_spec(c)
            say(
                f"- {name}: TP {c['TP']}, FN {c['FN']}, FP {c['FP']}, TN {c['TN']}; sensitivity {se}, specificity {sp}"
            )
        say()

    say("## Confusion tables")
    call_table(main_set, "Substitution-only templates")
    call_table(del_set, "Templates with a deletion in a binding site")
    call_table(scored, "All scored templates")

    say("### Per assay, substitution-only templates, not detected = reduced, fail or no_amplicon")
    body = []
    for a in sorted(by_assay):
        rows = [r for r in main_set if r["assay"] == a]
        nd_ = [r for r in table if r["assay"] == a and r not in main_set]
        if not rows:
            body.append([a, 0, "", "", "", "", "", "", len(nd_)])
            continue
        c = confusion(rows, {"reduced", "fail", "no_amplicon"})
        se, sp = sens_spec(c)
        body.append([a, len(rows), c["TP"], c["FN"], c["FP"], c["TN"], se, sp, len(nd_)])
    say(
        md_table(
            ["Assay", "n", "TP", "FN", "FP", "TN", "Sensitivity", "Specificity", "Not in this table"], body
        )
    )
    say()

    say("### By copy number, substitution-only templates, not detected = reduced, fail or no_amplicon")
    body = []
    for lab, name in (
        [("changed", "two or more of four (the paper's rule)")]
        + [(f"changed_{c}", f"{c} copies alone") for c in COPIES]
        + [
            ("changed_blank_as_nd", "two or more, blank cells as ND"),
            ("changed_assay_mean_ref", "two or more, reference always the assay's mean control"),
            ("changed_gt1", "threshold 1, two or more"),
            ("changed_gt5", "threshold 5, two or more"),
        ]
    ):
        c = confusion(main_set, {"reduced", "fail", "no_amplicon"}, lab)
        se, sp = sens_spec(c)
        body.append([name, sum(r[lab] for r in main_set), se, sp])
    say(md_table(["Label", "Changed", "Sensitivity", "Specificity"], body))
    say()

    # ---- Ct change against total penalty ---------------------------------------
    say("## Ct change against total penalty")
    for rows, title in ((main_set, "Substitution-only templates"), (scored, "All scored templates")):
        say(f"### {title} (n = {len(rows)})")
        body = []
        for b in BANDS:
            k = [r for r in rows if band(r["penalty"]) == b]
            if not k:
                continue
            num = [r["max_delta_ct"] for r in k if r["max_delta_ct"] is not None]
            med = f"{statistics.median(num):.2f}" if num else "n/a"
            body.append(
                [b, len(k), frac(sum(r["changed"] for r in k), len(k)), sum(r["any_nd"] for r in k), med]
            )
        say(
            md_table(
                ["Total penalty", "n", "Changed", "With any ND", "Median of largest numeric Ct change"], body
            )
        )
        say()
        have = [r for r in rows if r["penalty"] is not None]
        # ND ranks above every number: an undetected template is the largest change.
        y = [float("inf") if r["any_nd"] else r["max_delta_ct"] for r in have]
        pairs_ = [(r["penalty"], v) for r, v in zip(have, y, strict=True) if v is not None]
        rho, p = spearmanr([a for a, _ in pairs_], [b for _, b in pairs_])
        say(
            f"- Spearman rho, total penalty against largest Ct change, ND ranked highest: {rho:.3f} (n = {len(pairs_)}, p = {p:.2g})"
        )
        num = [
            (r["penalty"], r["max_delta_ct"])
            for r in have
            if not r["any_nd"] and r["max_delta_ct"] is not None
        ]
        rho2, p2 = spearmanr([a for a, _ in num], [b for _, b in num])
        say(f"- The same without templates that had any ND: {rho2:.3f} (n = {len(num)}, p = {p2:.2g})")
        say(
            f"- Left out: {len(rows) - len(have)} no_amplicon templates (no penalty), {len(have) - len(pairs_)} with no numeric Ct and no ND"
        )
        say()

    args.out.mkdir(parents=True, exist_ok=True)
    cols = list(table[0].keys() | set().union(*(r.keys() for r in table)))
    cols = list(dict.fromkeys([*table[0].keys(), *sorted(set(cols) - set(table[0].keys()))]))
    with (args.out / "templates.tsv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, delimiter="\t", extrasaction="ignore")
        w.writeheader()
        w.writerows(table)
    (args.out / "summary.md").write_text("\n".join(out) + "\n")
    print("\n".join(out))
    print(f"\nwrote {args.out / 'templates.tsv'} and {args.out / 'summary.md'}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
