#!/usr/bin/env python3
"""AssayWatch's call beside Knight 2025's measured Ct change, template by template (#36).

    python scripts/knight_confusion.py local/knight2025-supplement
    python scripts/knight_confusion.py local/knight2025-supplement --out local/knight2025-confusion

Read-only. It scores Knight B et al.'s 228 synthetic templates with `score.screen_record`
exactly as it ships (config.yaml untouched), and sets the call beside the paper's label.
Source: Knight B et al., "Using machine learning models to predict the impact of template
mismatches on polymerase chain reaction assay performance", Sci Rep 2025,
doi:10.1038/s41598-025-98444-8 (PMC12064694, CC BY), Supplementary Files 1 and 2. The two
files are inputs only and stay out of git; the per-template table this writes goes to
`--out`, which defaults to the gitignored `local/`. Every number in
docs/journal/2026-12-30-knight-2025-confusion-table.md is printed by this script.

THE OLIGOS COME FROM THE TEMPLATES. Each template string marks the primer sites with
`[]`, the probe site with `()`, a substitution with a lower-case letter and a deleted
base with `-`. An upper-case base inside a site is one the oligo matches, so the
oligo is read, position by position, from whichever template of the assay shows that
position upper case (`_read_oligos`). A position no template shows, or that the
templates mark inconsistently, is unknown. The forward primer is the first `[]` site
as written, the reverse primer the reverse complement of the second, and the probe
the `()` site as written (a probe's strand does not change its score).

AN UNKNOWN OLIGO BASE IS NOT GUESSED. Every base the files allow there is tried
(`_oligo_choices`) and the template counts as scored only when every choice gives the
same call and the same total penalty; otherwise the files do not determine the score
and the template is reported as such.

THE LABEL (`_significantly_changed`). A template is "changed" when its Ct change is
over 3, or it was not detected (`ND`), at two or more of the four copy numbers (50,
500, 5,000 and 50,000 per reaction). The Ct change is the template's average Ct minus
the perfect-match control's. The control is the one run in the same study (averaged
where there are two), else the mean of the assay's control rows (`_reference_ct`).
That rule is not the only one giving the 90/138 split Supplementary File 2 fixes; the
script prints the alternatives' counts.

The penalty bands of the Ct-change table (`_band`) are reporting bins chosen for that
table. They carry no scoring meaning.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import itertools
import math
import re
import statistics
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from assaywatch.iupac import reverse_complement  # noqa: E402

_FILE1 = "41598_2025_98444_MOESM1_ESM.xlsx"
_FILE2 = "41598_2025_98444_MOESM2_ESM.xlsx"
#: First 16 hex digits of each file's SHA-256, as recorded on 2026-12-28.
_SHA256_PREFIX = {_FILE1: "f9f917c27c3a5462", _FILE2: "c6ee6434301bd9d3"}
_CONTROL_ID = "Positive Control (Perfect Match)"
_COPIES = (50, 500, 5000, 50000)
#: Assay names in the files that are the same primer and probe design as another
#: (the second takes its oligos from the first's templates too). `main` checks that
#: the two agree at every position either one shows before it pools them.
_SAME_DESIGN = {"Japan_N": "Japan_N2"}
#: Most oligo choices tried for one template; above it the template is reported as
#: undetermined rather than enumerated.
_MAX_CHOICES = 4096
#: This entry's reading of the call: everything but `detect` is "not detected".
_NOT_DETECTED = frozenset({"reduced", "fail", "no_amplicon"})
#: The stricter reading reported beside it.
_FAIL_ONLY = frozenset({"fail", "no_amplicon"})
#: File 2's sheets, one per label threshold.
_FILE2_SHEETS = ("CT > 1 or ND", "CT > 3 or ND", "CT > 5 or ND")

_TOKEN = re.compile(r"\[([^\]\[()]*)\]|\(([^\]\[()]*)\)|([^\]\[()]+)")


# --- reading a marked template --------------------------------------------------


@dataclass(frozen=True)
class _MarkedSite:
    """One binding site as Knight writes it, in the template's sense."""

    role: str  # primer | probe
    text: str  # as written: upper case matches, lower case substitutes, `-` deleted
    substitutions: tuple[int, ...]  # positions within the site
    deletions: tuple[int, ...]


@dataclass(frozen=True)
class _Template:
    record: str  # the sequence an assay would meet: upper case, deletions removed
    sites: tuple[_MarkedSite, ...]  # forward primer, probe, reverse primer, in written order


def _parse_template(marked: str) -> _Template:
    """Split one marked template into its record sequence and its three sites."""
    sites: list[_MarkedSite] = []
    record: list[str] = []
    pos = 0
    for m in _TOKEN.finditer(marked):
        if m.start() != pos:
            raise ValueError(f"unbalanced brackets near position {pos}: {marked!r}")
        pos = m.end()
        primer, probe, flank = m.groups()
        text = primer if primer is not None else probe
        if text is None:
            record.append(flank)
            continue
        sites.append(
            _MarkedSite(
                "primer" if primer is not None else "probe",
                text,
                tuple(i for i, c in enumerate(text) if c.islower()),
                tuple(i for i, c in enumerate(text) if c == "-"),
            )
        )
        record.append(text)
    if pos != len(marked):
        raise ValueError(f"unbalanced brackets near position {pos}: {marked!r}")
    roles = [s.role for s in sites]
    if roles.count("primer") != 2 or roles.count("probe") != 1:
        raise ValueError(f"expected two primer sites and one probe site: {marked!r}")
    return _Template("".join(record).replace("-", "").upper(), tuple(sites))


def _parse_all(marked_templates: list[str]) -> tuple[list[_Template], tuple[int, ...]]:
    parsed = [_parse_template(t) for t in marked_templates]
    lengths = {tuple(len(s.text) for s in p.sites) for p in parsed}
    if len(lengths) != 1:
        raise ValueError(f"site lengths differ between templates: {sorted(lengths)}")
    return parsed, next(iter(lengths))


def _read_oligos(marked_templates: list[str]) -> list[str]:
    """Each site's oligo in template sense, `?` where no template settles a base."""
    parsed, lengths = _parse_all(marked_templates)
    out = []
    for i, n in enumerate(lengths):
        seen = [{p.sites[i].text[j] for p in parsed if p.sites[i].text[j].isupper()} for j in range(n)]
        out.append("".join(next(iter(b)) if len(b) == 1 else "?" for b in seen))
    return out


def _unread_kinds(marked_templates: list[str]) -> dict[str, int]:
    """Why each unread oligo position is unread, counted by reason.

    `never upper case`: no template shows the base. `two upper-case bases`: two
    templates show different matching bases. `upper and lower case of one base`: one
    template marks a base as matching and another marks the same base as substituted,
    so one of the two marks is wrong.
    """
    parsed, lengths = _parse_all(marked_templates)
    kinds: Counter = Counter()
    for i, n in enumerate(lengths):
        for j in range(n):
            col = [p.sites[i].text[j] for p in parsed]
            upper = {c for c in col if c.isupper()}
            lower = {c.upper() for c in col if c.islower()}
            if not upper:
                kinds["never upper case"] += 1
            elif len(upper) > 1:
                kinds["two upper-case bases"] += 1
            elif upper & lower:
                kinds["upper and lower case of one base"] += 1
    return dict(kinds)


def _self_substitutions(site_oligos: list[str], tpl: _Template) -> list[tuple[int, int]]:
    """(site, position) where the template marks a substitution but writes the oligo's own base.

    The record then keeps a match there, so the screen sees no change where the file
    says there is one.
    """
    return [
        (i, j)
        for i, (oligo, site) in enumerate(zip(site_oligos, tpl.sites, strict=True))
        for j in site.substitutions
        if oligo[j] != "?" and site.text[j].upper() == oligo[j]
    ]


def _assay_oligos(site_oligos: list[str]) -> tuple[str, str, str]:
    """(forward, reverse, probe) from the three template-sense site readings."""
    first, probe, second = site_oligos
    return first, reverse_complement(second), probe


def _oligo_choices(oligo: str, site_text: str) -> list[str]:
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


def _significantly_changed(
    ct: list[Any], ref: list[float], threshold: float = 3.0, min_changed: int = 2
) -> bool:
    """Ct up by more than `threshold`, or not detected, at `min_changed` copy numbers.

    A blank cell (a copy number not run) counts neither way.
    """
    n = 0
    for c, r in zip(ct, ref, strict=True):
        if c is None:
            continue
        if _is_nd(c) or c - r > threshold:
            n += 1
    return n >= min_changed


def _reference_ct(
    study: str,
    assay: str,
    controls: dict[tuple[str, str], list[list[float]]],
    fallback: str = "rows",
    own_study: bool = True,
) -> list[float]:
    """The perfect-match reference Ct at each copy number.

    The same study's control (its rows averaged) when there is one and `own_study`
    is set. Otherwise the assay's controls: with `fallback="rows"` the mean of every
    control row, with `fallback="studies"` the mean of each study's own mean.
    """
    if own_study and controls.get((study, assay)):
        rows = controls[(study, assay)]
        return [statistics.mean(r[i] for r in rows) for i in range(len(rows[0]))]
    groups = [v for (_, a), v in controls.items() if a == assay]
    if fallback == "studies":
        means = [[statistics.mean(r[i] for r in g) for i in range(len(g[0]))] for g in groups]
        return [statistics.mean(m[i] for m in means) for i in range(len(means[0]))]
    rows = [r for g in groups for r in g]
    return [statistics.mean(r[i] for r in rows) for i in range(len(rows[0]))]


def _max_delta_ct(ct: list[Any], ref: list[float]) -> float | None:
    """The largest numeric Ct change over the copy numbers; ND and blanks are skipped."""
    vals = [c - r for c, r in zip(ct, ref, strict=True) if c is not None and not _is_nd(c)]
    return max(vals) if vals else None


def _implied_split(sens: float, spec: float, n: int) -> list[tuple[int, int, int, int]]:
    """Every (TP, positives, TN, negatives) over `n` that gives both fractions exactly."""

    def hits(f: float, k: int) -> int | None:
        if k <= 0:
            return None
        h = round(f * k)
        return h if abs(h / k - f) < 1e-12 else None

    out = []
    for p in range(1, n):
        tp, tn = hits(sens, p), hits(spec, n - p)
        if tp is not None and tn is not None:
            out.append((tp, p, tn, n - p))
    return out


# --- reading the files ----------------------------------------------------------


def _sha256_prefix(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def _load(indir: Path) -> tuple[list[tuple], list[tuple], dict[str, tuple[float, float]]]:
    """Template Details rows, Full Experiment Result rows, and File 2's random-forest fractions."""
    import openpyxl

    for name, want in _SHA256_PREFIX.items():
        got = _sha256_prefix(indir / name)
        if got != want:
            raise SystemExit(f"{name}: SHA-256 starts {got}, expected {want}")
    wb = openpyxl.load_workbook(indir / _FILE1, read_only=True, data_only=True)
    td = [r for r in list(wb["Template Details"].iter_rows(values_only=True))[1:] if any(r)]
    fr = [r[:7] for r in list(wb["Full Experiment Result"].iter_rows(values_only=True))[1:] if any(r[:7])]
    wb2 = openpyxl.load_workbook(indir / _FILE2, read_only=True, data_only=True)
    rf: dict[str, tuple[float, float]] = {}
    for sheet in _FILE2_SHEETS:
        rows = list(wb2[sheet].iter_rows(values_only=True))
        head = rows[0]
        r = next(x for x in rows[1:] if x[0] == "Random Forest")
        rf[sheet] = (r[head.index("10 Fold CV Sensitivity")], r[head.index("10 Fold CV Specificity")])
    return td, fr, rf


def _knight_counts(row: tuple, first_is_p1: bool) -> tuple[list[int], list[int]]:
    """Knight's own substitution and deletion counts per site, in written order.

    Template Details gives `% MM` and `# Del` (despite its name, a fraction of the
    oligo length too) for P1, P2 and the probe, with lengths. Knight's P1 is the
    first written primer site on some rows and the second on others, so the caller
    says which.
    """
    pct_mm, pct_del, length = row[3:6], row[6:9], row[9:12]
    mm = [round(pct_mm[i] * length[i]) for i in range(3)]
    dl = [round(pct_del[i] * length[i]) for i in range(3)]
    order = [0, 2, 1] if first_is_p1 else [1, 2, 0]
    return [mm[i] for i in order], [dl[i] for i in order]


# --- scoring --------------------------------------------------------------------


def _make_assay(name: str, fwd: str, rev: str, probe: str):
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


def _score_template(name: str, site_oligos: list[str], tpl: _Template, cfg: dict) -> dict[str, Any]:
    """Score one template under every oligo the files allow; scored only if all agree."""
    from assaywatch.score import screen_record

    per_site = [_oligo_choices(o, s.text) for o, s in zip(site_oligos, tpl.sites, strict=True)]
    n = 1
    for c in per_site:
        n *= len(c)
    if n > _MAX_CHOICES:
        return {"status": "undetermined", "n_choices": n, "outcomes": "", "outcome_calls": set()}
    outcomes: Counter = Counter()
    last = None
    for combo in itertools.product(*per_site):
        fwd, rev, probe = _assay_oligos(list(combo))
        call = screen_record(_make_assay(name, fwd, rev, probe), "template", tpl.record, cfg)
        outcomes[(call.call, call.penalty)] += 1
        last = call
    out = {
        "n_choices": n,
        "outcomes": ";".join(f"{c}:{p}" for c, p in sorted(outcomes, key=str)),
        "outcome_calls": {c for c, _ in outcomes},
    }
    if len(outcomes) > 1:
        return {"status": "undetermined", **out}
    row = last.as_row()
    return {
        "status": "scored",
        **out,
        "call": last.call,
        "penalty": last.penalty,
        **{
            k: row[k]
            for k in (
                "fwd_penalty",
                "rev_penalty",
                "probe_penalty",
                "fwd_mm_from_3prime",
                "rev_mm_from_3prime",
                "probe_mm_from_3prime",
                "fwd_mispairs",
                "rev_mispairs",
                "probe_mispairs",
                "exclusion",
            )
        },
        "reason": last.reason,
    }


def _binary_outcome(calls: set[str], not_detected: frozenset[str] | set[str]) -> bool | None:
    """True (not detected) or False (detected) when every call agrees; None when they straddle."""
    sides = {c in not_detected for c in calls}
    return next(iter(sides)) if len(sides) == 1 else None


def _penalised_oligos(row: dict[str, Any]) -> str:
    """Which oligos carry a non-zero penalty, as `forward+reverse` and so on."""
    names = [
        name
        for name, key in (("forward", "fwd_penalty"), ("reverse", "rev_penalty"), ("probe", "probe_penalty"))
        if row.get(key) not in ("", "0", None) and float(row[key]) != 0
    ]
    return "+".join(names) or "none"


def _deletion_kind(row: dict[str, Any]) -> tuple[str, str]:
    """(where the deletion is, what the screen did with that site)."""
    fwd, probe, rev = (int(x) for x in row["dels_fwd_probe_rev"].split(","))
    where = "probe" if probe else "primer"
    if row["reason"].startswith("no probe site"):
        return where, "no probe site"
    if row["call"] == "no_amplicon":
        return where, "no primer site"
    return where, "found shifted"


def _shared_mismatches(rows: list[dict[str, Any]], key: str) -> tuple[int, ...]:
    """Mismatch positions (from the 3' end) that every row carries, in the first row's order."""
    sets = [[int(x) for x in str(r[key]).split(",") if x] for r in rows]
    if not sets:
        return ()
    common = set(sets[0]).intersection(*map(set, sets[1:]))
    return tuple(x for x in sets[0] if x in common)


# --- tables ---------------------------------------------------------------------


def _frac(k: int, n: int) -> str:
    return f"{k}/{n} ({k / n:.2f})" if n else f"{k}/0 (n/a)"


def _confusion(rows: list[dict], positive_calls: frozenset[str], label: str = "changed") -> dict[str, int]:
    c: Counter = Counter()
    for r in rows:
        pred = r["call"] in positive_calls
        c[("T" if pred == r[label] else "F") + ("P" if pred else "N")] += 1
    return {k: c[k] for k in ("TP", "FN", "FP", "TN")}


def _sens_spec(c: dict[str, int]) -> tuple[str, str]:
    return _frac(c["TP"], c["TP"] + c["FN"]), _frac(c["TN"], c["TN"] + c["FP"])


def _md_table(head: list[str], body: list[list[Any]]) -> str:
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    lines += ["| " + " | ".join(str(x) for x in r) + " |" for r in body]
    return "\n".join(lines)


def _probe_fails_at_zero(rows: list[dict]) -> list[dict]:
    """Deletion templates whose probe site is gone: called fail at penalty 0, nothing scored."""
    return [
        r
        for r in rows
        if r["has_deletion"]
        and _deletion_kind(r) == ("probe", "no probe site")
        and r["call"] == "fail"
        and r["penalty"] == 0
    ]


def _pvalue_line(pvalues: list[float]) -> str | None:
    """The p-value line: a power-of-ten bound when the largest is finite and in (0, 1)."""
    if not pvalues:
        return None
    top = float("nan") if any(math.isnan(p) for p in pvalues) else max(pvalues)
    head = f"- Spearman p-values above ({len(pvalues)} in all)"
    if math.isfinite(top) and 0 < top < 1:
        # The smallest power of ten above the largest p-value: every p-value is below it.
        return f"{head}: all below 1e{math.floor(math.log10(top)) + 1}"
    return f"{head}: largest {top:.2g}"


def _quoted_figures(main_set: list[dict], del_set: list[dict], cfg: dict, pvalues: list[float]) -> list[str]:
    """The figures the journal entry states in words, each computed from the scored rows."""
    lines = []
    sub_fail = [r for r in main_set if r["call"] == "fail"]
    lines.append(
        f"- Substitution-only templates called fail that are changed: "
        f"{sum(r['changed'] for r in sub_fail)} of {len(sub_fail)}"
    )
    probe_dels = [r for r in del_set if _deletion_kind(r)[0] == "probe"]
    lines.append(
        f"- Probe-site deletions called fail at penalty 0.0 (no probe site): "
        f"{len(_probe_fails_at_zero(probe_dels))} of {len(probe_dels)}"
    )
    primer_dels = [r for r in del_set if _deletion_kind(r)[0] == "primer"]
    primer_shifted = [r for r in primer_dels if _deletion_kind(r)[1] == "found shifted"]
    primer_lost = [r for r in primer_dels if r["call"] == "no_amplicon"]
    lines.append(
        f"- Primer-site deletions found shifted and scored as mismatches: {len(primer_shifted)} of {len(primer_dels)}"
    )
    lines.append(f"- Primer-site deletions called no_amplicon: {len(primer_lost)} of {len(primer_dels)}")
    amp_cfg = cfg["amplicon"]
    lines.append(
        f"- Product-size window applied (config.yaml amplicon): {int(amp_cfg['min_bp']):,} to {int(amp_cfg['max_bp']):,} bp"
    )
    p_line = _pvalue_line(pvalues)
    if p_line:
        lines.append(p_line)
    return lines


def _band(p: float | None) -> str:
    """A reporting bin for the Ct-change table. No scoring meaning."""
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


_BANDS = ["0", "over 0, to 1", "over 1, to 3", "over 3, to 6", "over 6", "no penalty (no_amplicon)"]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("indir", type=Path, help="folder holding Knight 2025's two supplementary .xlsx files")
    ap.add_argument("--out", type=Path, default=ROOT / "local" / "knight2025-confusion")
    ap.add_argument("--config", type=Path, default=None, help="config.yaml (default: the repo's)")
    args = ap.parse_args(argv)

    from scipy.stats import spearmanr

    from assaywatch.score import load_config

    cfg = load_config(args.config)
    td, fr, rf = _load(args.indir)
    out: list[str] = []

    def say(s: str = "") -> None:
        out.append(s)

    # ---- the four points, before any join --------------------------------------
    say("## Inputs")
    say(f"- {_FILE1}: SHA-256 starts {_sha256_prefix(args.indir / _FILE1)}")
    say(f"- {_FILE2}: SHA-256 starts {_sha256_prefix(args.indir / _FILE2)}")
    say(f"- Template Details: {len(td)} rows; Full Experiment Result: {len(fr)} rows")
    say()

    by_assay: dict[str, list[tuple]] = defaultdict(list)
    for r in td:
        by_assay[r[0]].append(r)
    say("## Point 1: assays and designs")
    oligos: dict[str, list[str]] = {}
    for a, rows in by_assay.items():
        oligos[a] = _read_oligos([r[2] for r in rows])
    for a, b in _SAME_DESIGN.items():
        pos = [
            (x, y) for sa, sb in zip(oligos[a], oligos[b], strict=True) for x, y in zip(sa, sb, strict=True)
        ]
        agree = all(x == y or "?" in (x, y) for x, y in pos)
        known = sum(x != "?" and y != "?" for x, y in pos)
        say(
            f"- {a} ({len(by_assay[a])} templates) and {b} ({len(by_assay[b])} templates): sites of the same "
            f"lengths, and the oligos agree at {known} of {len(pos)} positions both show, with no disagreement: "
            f"{'same design' if agree else 'DIFFERENT'}"
        )
        if not agree:
            raise SystemExit(f"{a} and {b} disagree; _SAME_DESIGN is wrong")
        oligos[a] = oligos[b] = _read_oligos([r[2] for r in by_assay[a] + by_assay[b]])
    say(f"- {len(by_assay)} assay names, {len(by_assay) - len(_SAME_DESIGN)} distinct designs")
    say()
    body = []
    for a in sorted(by_assay):
        fwd, rev, probe = _assay_oligos(oligos[a])
        pool = by_assay[a] + [
            r for x, y in _SAME_DESIGN.items() if a in (x, y) for r in by_assay[y if a == x else x]
        ]
        kinds = _unread_kinds([r[2] for r in pool])
        why = ", ".join(f"{v} {k}" for k, v in sorted(kinds.items())) or ""
        body.append([a, len(by_assay[a]), fwd, probe, rev, sum(s.count("?") for s in oligos[a]), why])
    say(
        _md_table(
            [
                "Assay",
                "Templates",
                "Forward (5'-3')",
                "Probe (template sense)",
                "Reverse (5'-3')",
                "Unread",
                "Why",
            ],
            body,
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
    fpairs = Counter((r[1], r[2]) for r in fr if r[2] != _CONTROL_ID)
    n_ctrl = fids[_CONTROL_ID]
    say(
        f"- Full Experiment Result: {len(fr)} rows = {len(fr) - n_ctrl} template rows + {n_ctrl} rows of "
        f"{_CONTROL_ID!r}; {len(fids)} distinct IDs = {len(ids)} template IDs + the control ID"
    )
    say(f"- Every (assay, ID) pair occurs as often in one sheet as in the other: {fpairs == pairs}")
    if fpairs != pairs:
        raise SystemExit("the two sheets do not pair up")
    say()

    controls: dict[tuple[str, str], list[list[float]]] = defaultdict(list)
    for r in fr:
        if r[2] == _CONTROL_ID:
            controls[(r[0], r[1])].append(list(r[3:7]))
    muts = [r for r in fr if r[2] != _CONTROL_ID]
    own = sum((r[0], r[1]) in controls for r in muts)
    say("## Point 3: the perfect-match reference")
    say(
        f"- {n_ctrl} control rows in {len(controls)} (study, assay) pairs; every assay has at least one: "
        f"{all(any(a == x for _, x in controls) for a in by_assay)}"
    )
    say(
        f"- {own} of {len(muts)} template rows have a control in their own study; the other {len(muts) - own} do not"
    )
    say()

    nd = sum(_is_nd(v) for r in muts for v in r[3:7])
    blank = sum(v is None for r in muts for v in r[3:7])
    ctrl_odd = sum(_is_nd(v) or v is None for r in fr if r[2] == _CONTROL_ID for v in r[3:7])
    say("## Point 4: cells that are not numbers")
    say(
        f"- Template rows: {nd} ND cells and {blank} blank cells, of {4 * len(muts)}; control rows: {ctrl_odd}"
    )
    for i, c in enumerate(_COPIES):
        nd_i = sum(_is_nd(r[3 + i]) for r in muts)
        say(f"  - {c} copies: {nd_i} ND, {sum(r[3 + i] is None for r in muts)} blank")
    say()

    # ---- the join and the label -------------------------------------------------
    # k-th row of an (assay, ID) in one sheet with the k-th in the other. Where an ID
    # repeats within an assay its rows' sequences are identical (checked above), so
    # the order cannot change a score.
    def marked_counts(tpl: _Template) -> tuple[list[int], list[int]]:
        return [len(s.substitutions) for s in tpl.sites], [len(s.deletions) for s in tpl.sites]

    def p1_readings(r: tuple, tpl: _Template) -> list[bool]:
        # Knight's P1 is the first written primer on some rows and the second on
        # others, within one assay, so it is read from the row's own lengths; where
        # both primers are the same length both readings are allowed.
        first, second = len(tpl.sites[0].text), len(tpl.sites[2].text)
        found = [flag for flag, n in ((True, first), (False, second)) if n == r[9]]
        return found or [True, False]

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
        ref = _reference_ct(res[0], res[1], controls)
        ct = list(res[3:7])
        tpl = _parse_template(r[2])
        mm, dels = marked_counts(tpl)
        readings = p1_readings(r, tpl)
        flag = next((f for f in readings if _knight_counts(r, f) == (mm, dels)), readings[0])
        n_swapped += not flag
        knight_mm, knight_del = _knight_counts(r, flag)
        row = {
            "assay": r[0],
            "template_id": r[1],
            "study": res[0],
            "has_deletion": any(dels),
            "marks_match_knight_counts": mm == knight_mm and dels == knight_del,
            "self_substitutions": len(_self_substitutions(oligos[r[0]], tpl)),
            "subs_fwd_probe_rev": ",".join(map(str, mm)),
            "dels_fwd_probe_rev": ",".join(map(str, dels)),
            "knight_subs_fwd_probe_rev": ",".join(map(str, knight_mm)),
            "knight_dels_fwd_probe_rev": ",".join(map(str, knight_del)),
            "changed": _significantly_changed(ct, ref),
            "max_delta_ct": _max_delta_ct(ct, ref),
            "any_nd": any(_is_nd(v) for v in ct),
            **{
                f"changed_{c}": _significantly_changed([ct[i]], [ref[i]], 3.0, 1)
                for i, c in enumerate(_COPIES)
            },
            "changed_blank_as_nd": _significantly_changed(["ND" if v is None else v for v in ct], ref),
            "changed_study_means_ref": _significantly_changed(
                ct, _reference_ct(res[0], res[1], controls, fallback="studies")
            ),
            "changed_assay_mean_ref": _significantly_changed(
                ct, _reference_ct(res[0], res[1], controls, own_study=False)
            ),
            "changed_gt1": _significantly_changed(ct, ref, 1.0),
            "changed_gt5": _significantly_changed(ct, ref, 5.0),
            **{f"ct_{c}": ct[i] for i, c in enumerate(_COPIES)},
            **{f"ref_{c}": round(ref[i], 3) for i, c in enumerate(_COPIES)},
        }
        row.update(_score_template(r[0], oligos[r[0]], tpl, cfg))
        table.append(row)

    n = len(table)

    def count(key: str) -> int:
        return sum(r[key] for r in table)

    say("## The label")
    say(
        f"- Changed (Ct change over 3, or ND, at two or more of four copy numbers): {_frac(count('changed'), n)}"
    )
    for sheet, key in zip(_FILE2_SHEETS, ("changed_gt1", "changed", "changed_gt5"), strict=True):
        sens, spec = rf[sheet]
        fits = _implied_split(sens, spec, n)
        got = count(key)
        implied = "; ".join(f"sensitivity {tp}/{p}, specificity {tn}/{q}" for tp, p, tn, q in fits) or "none"
        match = "match" if [f[1] for f in fits] == [got] else "no match"
        say(
            f"- File 2 sheet {sheet!r}, random forest, 10-fold: {sens:.12g} and {spec:.12g}; "
            f"splits of {n} that give both exactly: {len(fits)} ({implied}); this rule gives {got} changed: {match}"
        )
    say("- Alternatives for the 90-changed rule:")
    say(f"  - blank cells counted as ND: {count('changed_blank_as_nd')} changed")
    say(
        f"  - no own-study control: mean of per-study control means instead of all control rows: {count('changed_study_means_ref')} changed"
    )
    say(f"  - reference always the assay's mean control: {count('changed_assay_mean_ref')} changed")
    say()

    say("## Marks against Knight's own counts")
    say(
        f"- Knight's P1 is the second written primer site on {n_swapped} of {n} rows (read from each row's lengths)"
    )
    agree = [r for r in table if r["marks_match_knight_counts"]]
    say(
        f"- Templates whose marks give Knight's substitution and deletion counts for all three sites: {_frac(len(agree), n)}"
    )
    for r in table:
        if not r["marks_match_knight_counts"]:
            say(
                f"  - {r['assay']} / {r['template_id']}: marked subs {r['subs_fwd_probe_rev']} dels "
                f"{r['dels_fwd_probe_rev']}; Knight subs {r['knight_subs_fwd_probe_rev']} dels "
                f"{r['knight_dels_fwd_probe_rev']} (forward, probe, reverse)"
            )
    selfsub = [r for r in table if r["self_substitutions"]]
    say(f"- Templates that mark a substitution but write the oligo's own base there: {len(selfsub)}")
    for r in selfsub:
        say(f"  - {r['assay']} / {r['template_id']} ({'changed' if r['changed'] else 'not changed'})")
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
            f"  - {r['assay']} / {r['template_id']} ({'changed' if r['changed'] else 'not changed'}; "
            f"{'deletion' if r['has_deletion'] else 'substitutions only'}): {r['n_choices']} oligo choices; "
            f"outcomes {r['outcomes'] or 'not enumerated'}"
        )
    say()

    say("### How the screen treated the deletion templates")
    kinds = Counter((*_deletion_kind(r), r["call"]) for r in del_set)
    for where in ("probe", "primer"):
        tot = sum(v for k, v in kinds.items() if k[0] == where)
        parts = ", ".join(f"{k[1]} {k[2]} {v}" for k, v in sorted(kinds.items()) if k[0] == where)
        say(f"- deletion in the {where} site: {tot} templates; {parts}")
    for r in sorted(del_set, key=lambda x: (_deletion_kind(x), x["assay"], x["template_id"])):
        where, what = _deletion_kind(r)
        say(
            f"  - {r['assay']} / {r['template_id']}: deleted bases (forward, probe, reverse) {r['dels_fwd_probe_rev']}; "
            f"{where}, {what}; {r['call']} {r['penalty'] if r['penalty'] is not None else ''} {r['exclusion']}".rstrip()
        )
    say(
        f"- Most bases deleted from one site: {max(max(int(x) for x in r['dels_fwd_probe_rev'].split(',')) for r in table)}"
    )
    say()

    calls = ["detect", "reduced", "fail", "no_amplicon", "indeterminate"]
    readings = (
        ("not detected = reduced, fail or no_amplicon (this entry's reading)", _NOT_DETECTED),
        ("not detected = fail or no_amplicon", _FAIL_ONLY),
    )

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
        say(_md_table(["AssayWatch call", "Changed", "Not changed", "Total"], body))
        say()
        for name, positive in readings:
            c = _confusion(rows, positive)
            se, sp = _sens_spec(c)
            say(
                f"- {name}: TP {c['TP']}, FN {c['FN']}, FP {c['FP']}, TN {c['TN']}; sensitivity {se}, specificity {sp}"
            )
        say()

    say("## Confusion tables")
    call_table(main_set, "Substitution-only templates")
    call_table(del_set, "Templates with a deletion in a binding site")
    call_table(scored, "All scored templates")

    clean = [r for r in main_set if not r["self_substitutions"]]
    for name, positive in readings:
        c = _confusion(clean, positive)
        se, sp = _sens_spec(c)
        say(
            f"- Substitution-only without the {len(main_set) - len(clean)} self-substitution templates "
            f"(n = {len(clean)}), {name}: sensitivity {se}, specificity {sp}"
        )
    say()

    say("### Where the errors sit, substitution-only, reduced, fail or no_amplicon as not detected")
    fn = [r for r in main_set if r["call"] not in _NOT_DETECTED and r["changed"]]
    fp = [r for r in main_set if r["call"] in _NOT_DETECTED and not r["changed"]]
    say(f"- False negatives: {len(fn)}")
    for r in fn:
        say(
            f"  - {r['assay']} / {r['template_id']} ({r['study']}): {r['call']} at {r['penalty']:g}; "
            f"penalised {_penalised_oligos(r)}; forward mispairs {r['fwd_mispairs'] or '-'}, reverse "
            f"{r['rev_mispairs'] or '-'}, probe {r['probe_mispairs'] or '-'}; largest Ct change {r['max_delta_ct']:.2f}"
        )
    split = Counter((r["call"], _penalised_oligos(r)) for r in fp)
    say(
        f"- False positives: {len(fp)}; by call and penalised oligos: "
        + ", ".join(f"{c} {o} {v}" for (c, o), v in sorted(split.items()))
    )
    for a in sorted({r["assay"] for r in fp}):
        k = [r for r in fp if r["assay"] == a]
        shared = {
            name: _shared_mismatches(k, key)
            for name, key in (
                ("forward", "fwd_mm_from_3prime"),
                ("reverse", "rev_mm_from_3prime"),
                ("probe", "probe_mm_from_3prime"),
            )
        }
        common = "; ".join(
            f"{name} at {','.join(map(str, v))} from the 3' end" for name, v in shared.items() if v
        )
        say(f"  - {a}: {len(k)} false positives; mismatches all of them carry: {common or 'none'}")
    say()

    say("### Undetermined templates under each reading")
    for name, positive in readings:
        base = _confusion(main_set, positive)
        fixed = [(r, _binary_outcome(r["outcome_calls"], positive)) for r in undet if not r["has_deletion"]]
        known = [(r, b) for r, b in fixed if b is not None]
        open_ = [r for r, b in fixed if b is None]
        tp = base["TP"] + sum(1 for r, b in known if b and r["changed"])
        fn_ = base["FN"] + sum(1 for r, b in known if not b and r["changed"])
        fp_ = base["FP"] + sum(1 for r, b in known if b and not r["changed"])
        tn = base["TN"] + sum(1 for r, b in known if not b and not r["changed"])
        oc = sum(r["changed"] for r in open_)
        on = len(open_) - oc
        say(
            f"- {name}: {len(known)} substitution-only undetermined templates have one binary outcome under every "
            f"choice; with them, sensitivity {_frac(tp, tp + fn_)}, specificity {_frac(tn, tn + fp_)}. The other "
            f"{len(open_)} ({oc} changed, {on} not) put sensitivity between {tp}/{tp + fn_ + oc} and "
            f"{tp + oc}/{tp + fn_ + oc}, specificity between {tn}/{tn + fp_ + on} and {tn + on}/{tn + fp_ + on}"
        )
    say()

    say("### Per assay, substitution-only templates, reduced, fail or no_amplicon as not detected")
    body = []
    for a in sorted(by_assay):
        rows = [r for r in main_set if r["assay"] == a]
        rest = sum(1 for r in table if r["assay"] == a and r not in main_set)
        if not rows:
            body.append([a, 0, "", "", "", "", "", "", rest])
            continue
        c = _confusion(rows, _NOT_DETECTED)
        se, sp = _sens_spec(c)
        body.append([a, len(rows), c["TP"], c["FN"], c["FP"], c["TN"], se, sp, rest])
    say(
        _md_table(
            ["Assay", "n", "TP", "FN", "FP", "TN", "Sensitivity", "Specificity", "Not in this table"], body
        )
    )
    say()
    per = Counter(r["assay"] for r in main_set)
    few = sorted(a for a in by_assay if per[a] <= 1)
    top3 = per.most_common(3)
    say(f"- Assays with 0 or 1 substitution-only template: {len(few)} of {len(by_assay)} ({', '.join(few)})")
    say(
        f"- The three largest ({', '.join(f'{a} {k}' for a, k in top3)}) hold "
        f"{sum(k for _, k in top3)} of {len(main_set)}"
    )
    say()

    say(
        "### By copy number and label rule, substitution-only templates, reduced, fail or no_amplicon as not detected"
    )
    body = []
    for lab, name in (
        [("changed", "two or more of four (the paper's rule)")]
        + [(f"changed_{c}", f"{c} copies alone") for c in _COPIES]
        + [
            ("changed_blank_as_nd", "two or more, blank cells as ND"),
            ("changed_study_means_ref", "two or more, no own control: mean of study means"),
            ("changed_assay_mean_ref", "two or more, reference always the assay mean"),
            ("changed_gt5", "threshold 5, two or more"),
        ]
    ):
        c = _confusion(main_set, _NOT_DETECTED, lab)
        se, sp = _sens_spec(c)
        body.append([name, sum(r[lab] for r in main_set), se, sp])
    say(_md_table(["Label", "Changed", "Sensitivity", "Specificity"], body))
    say()

    # ---- Ct change against total penalty ---------------------------------------
    def rho(rows: list[dict], penalty_of, keep_nd: bool) -> tuple[float, float, int, int]:
        pts = []
        for r in rows:
            p = penalty_of(r)
            if p is None:
                continue
            if r["any_nd"]:
                if keep_nd:
                    pts.append((p, float("inf")))  # ND ranks above every number
            elif r["max_delta_ct"] is not None:
                pts.append((p, r["max_delta_ct"]))
        res = spearmanr([a for a, _ in pts], [b for _, b in pts])
        return float(res[0]), float(res[1]), len(pts), len(rows) - len(pts)

    def plain(r: dict) -> float | None:
        return r["penalty"]

    def no_amp_top(r: dict) -> float:
        return float("inf") if r["penalty"] is None else r["penalty"]

    rho_pvalues: list[float] = []
    say("## Ct change against total penalty")
    say("Bands are reporting bins for this table, with no scoring meaning.")
    say()
    for rows, title in ((main_set, "Substitution-only templates"), (scored, "All scored templates")):
        say(f"### {title} (n = {len(rows)})")
        body = []
        for b in _BANDS:
            k = [r for r in rows if _band(r["penalty"]) == b]
            if not k:
                continue
            num = [r["max_delta_ct"] for r in k if r["max_delta_ct"] is not None]
            med = f"{statistics.median(num):.2f}" if num else "n/a"
            body.append(
                [b, len(k), _frac(sum(r["changed"] for r in k), len(k)), sum(r["any_nd"] for r in k), med]
            )
        say(
            _md_table(
                ["Total penalty", "n", "Changed", "With any ND", "Median of largest numeric Ct change"], body
            )
        )
        say()
        variants = [
            ("no_amplicon left out, ND ranked highest", plain, True),
            ("no_amplicon left out, ND templates left out", plain, False),
        ]
        if any(r["penalty"] is None for r in rows):
            variants.append(
                ("no_amplicon ranked as the highest penalty, ND ranked highest", no_amp_top, True)
            )
        for name, pen, keep in variants:
            rh, p, k, left = rho(rows, pen, keep)
            rho_pvalues.append(p)
            say(
                f"- Spearman rho, total penalty against largest Ct change, {name}: {rh:.3f} (n = {k}, {left} left out, p = {p:.2g})"
            )
        probe_del_zero = _probe_fails_at_zero(rows)
        say(
            f"- Templates in band 0 that are probe-deletion fails with no probe scored: {len(probe_del_zero)}, "
            f"of which changed: {sum(r['changed'] for r in probe_del_zero)}"
        )
        say()

    # ---- Figures the journal entry quotes in words rather than as table cells ----
    say("## Figures the journal entry quotes")
    for line in _quoted_figures(main_set, del_set, cfg, rho_pvalues):
        say(line)
    say()

    args.out.mkdir(parents=True, exist_ok=True)
    cols = list(dict.fromkeys(k for r in table for k in r))
    with (args.out / "templates.tsv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, delimiter="\t", extrasaction="ignore")
        w.writeheader()
        for r in table:
            w.writerow({**r, "outcome_calls": ",".join(sorted(r.get("outcome_calls", ())))})
    (args.out / "summary.md").write_text("\n".join(out) + "\n")
    print("\n".join(out))
    print(f"\nwrote {args.out / 'templates.tsv'} and {args.out / 'summary.md'}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
