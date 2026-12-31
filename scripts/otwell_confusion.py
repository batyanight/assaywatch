#!/usr/bin/env python3
"""AssayWatch's call beside Otwell 2025's measured Ct, template by template (#38).

    python scripts/otwell_confusion.py local/otwell2025-supplement/files
    python scripts/otwell_confusion.py local/otwell2025-supplement/files \\
        --knight local/knight2025-supplement --out local/otwell2025-confusion

Read-only. The same comparison as `scripts/knight_confusion.py` (#36), made on Otwell T et
al., "Reality check: testing the in silico predictions of false negative results due to
mutations in SARS-CoV-2 PCR assays using templates with mismatches in vitro", Front Cell
Infect Microbiol 2025, doi:10.3389/fcimb.2025.1524025 (PMC12615454,
CC BY 4.0), Supplementary Files 1 (`Table1.xlsx`) and 2 (`Table2.xlsx`). Every template is
scored with `score.screen_record` exactly as it ships (config.yaml untouched), and the
call is set beside a label computed from the paper's Ct values. The two files are inputs
only and stay out of git; the per-template table this writes goes to `--out`, which
defaults to the gitignored `local/`. Every number in
docs/journal/2026-12-31-otwell-2025-templates.md is printed by this script.

THE OLIGOS ARE THE PRINTED ONES. Unlike Knight's files, File 1 prints every assay's
primers and probe (sheet `oligos`), so nothing is read back from the templates. The
script still reads them back with `knight_confusion._read_oligos` and prints how many
positions the two readings disagree at, as a check on both.

THE RECORD is the template string with its marks removed: upper-cased, `-` (a deleted
base) dropped. `knight_confusion._parse_template` does this, and fails on any template
that does not mark two primer sites and one probe site.

THE LABEL is #36's: a template is "changed" when its Ct is more than 3 above the
reference, or not detected (`ND`), at two or more of the four copy numbers (50, 500,
5,000 and 50,000 per reaction). THE REFERENCE differs, because File 2 gives no study or
plate for a row: it is the mean, per copy number, of the assay's reference rows of the
same template type (an ID containing `RNA` is an RNA template), else of either type. A
reference row is one the screen finds a perfect match for (call `detect`, penalty 0, no
mispair on any oligo) and whose marks show no substitution or deletion. An assay with no
such row (Japan_N and Japan_N2 here) uses its rows whose ID starts `PC`. A reference row
is not scored against itself. Knight's rule preferred the control run in the same study;
on the rows the two papers share, the script prints how often the two references give
the same label.

THE OVERLAP WITH KNIGHT. Otwell's File 2 is the wet-lab data Knight's models were trained
on, so most templates are in Knight's files too. A template is "held by Knight" when its
three marked binding sites and its template type equal a Knight template's of the same
assay (`_sites_key`; the flanks differ between the two files for some assays). The
script prints how many carry the same Ct values, and scores separately the ones that do
not, which are the only data here that #36 did not already see.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import knight_confusion as kc  # noqa: E402

from assaywatch.iupac import base_matches, reverse_complement  # noqa: E402

_FILE1 = "Table1.xlsx"
_FILE2 = "Table2.xlsx"
#: SHA-256 of each file as extracted on 2026-12-31 from Europe PMC's supplementary bundle.
_SHA256 = {
    _FILE1: "25815a55ebb8525e86da6d4f98af901e3e5bcec80cdb5f23dfc6ef02f3cfd556",
    _FILE2: "d059ea8811a70e28ea0f0ef496b40f4ea2ef1f9638ee4b5a7c7b5e0b8bf41fc3",
}
_COPIES = kc._COPIES
#: File 2's assay name -> the prefix of its oligos' names in File 1's `oligos` sheet.
_OLIGO_PREFIX = {
    "BVP 501Y": "BVP 501Y_",
    "BVP 501Y-omi": "BVP 501Y_omi_",
    "C3 ORF3a": "C3_COV_ORF3a_",
    "C4 ORF8": "C4_COV_ORF8_",
    "CDC_N2": "cdc_n2_",
    "Chan-S": "Chan-S_",
    "China_N": "China_N_",
    "France_nCoV_IP2": "France_nCoV_IP2_",
    "HKU-ORF1b-nsp14": "HKU-ORF1b-nsp14_",
    "Japan_N": "Japan_NIID_2019-nCOV_N_",
    "Japan_N2": "Japan_NIID_2019-nCOV_N2_",
    "ncov_n_gene": "ncov_n_gene_",
    "Noblis.40": "Noblis.40_",
    "Yale 69/70 del": "Yale_69-70del_",
    "Young-ORF1ab": "Young-ORF1ab_",
    "Young-S": "Young-S_",
}
#: File 2's assay name -> Knight's (Supplementary File 1, `Template Details`), where they differ.
_KNIGHT_NAME = {
    "CDC_N2": "CDC-N2",
    "Chan-S": "CHAN S",
    "China_N": "China N",
    "France_nCoV_IP2": "France_IP2",
    "HKU-ORF1b-nsp14": "HKU ORF1b",
    "ncov_n_gene": "NCOV-N-GENE",
}
_NOT_DETECTED = kc._NOT_DETECTED
_FAIL_ONLY = kc._FAIL_ONLY


# --- reading the files ---------------------------------------------------------------


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _oligos_by_assay(rows: list[tuple]) -> dict[str, tuple[str, str, str]]:
    """{File 2 assay: (forward, reverse, probe)} from File 1's `oligos` rows (name, type, sequence)."""
    by_name = {str(r[0]).strip(): str(r[2]).strip().upper() for r in rows if r and r[0] and r[2]}
    out = {}
    for assay, prefix in _OLIGO_PREFIX.items():
        try:
            out[assay] = (by_name[prefix + "for"], by_name[prefix + "rev"], by_name[prefix + "IO"])
        except KeyError as e:
            raise SystemExit(f"File 1 has no oligo {e} for {assay!r}") from None
    return out


def _template_rows(rows: list[tuple]) -> list[dict[str, Any]]:
    """File 2's `v2 summary table` rows (header first) as dicts; the assay name stripped."""
    head = [str(h).strip() if h is not None else "" for h in rows[0]]
    want = {
        "assay": "Assay",
        "template_id": "Template ID",
        "issue": "Primary issue (primer or probe)",
        "marked": "Template sequence, aligned to positive control",
        "fwd_mm_otwell": "Forward Primer Mismatches",
        "rev_mm_otwell": "Reverse Primer Mismatches",
        "probe_mm_otwell": "Probe mismatches",
    }
    idx = {k: head.index(v) for k, v in want.items()}
    cts = [head.index(f"{c:,} copies") for c in _COPIES]
    out = []
    for n, r in enumerate(rows[1:], start=2):
        if not r[idx["assay"]]:
            continue
        d = {k: r[i] for k, i in idx.items()}
        d["assay"] = str(d["assay"]).strip()
        d["template_id"] = str(d["template_id"]).strip()
        d["ct"] = [r[i] for i in cts]
        d["sheet_row"] = n
        out.append(d)
    return out


def _template_type(template_id: str) -> str:
    return "RNA" if "RNA" in template_id.upper() else "DNA"


# --- scoring --------------------------------------------------------------------------


def _make_assay(name: str, fwd: str, rev: str, probe: str):
    from assaywatch.schema import Assay

    return Assay.model_validate(
        {
            "id": "OTWELL2025_" + "".join(c if c.isalnum() or c in "_.-" else "_" for c in name),
            "name": f"{name} (Otwell 2025 template set)",
            "target": {"taxid": 2697049, "taxon_name": "Severe acute respiratory syndrome coronavirus 2"},
            "chemistry": "hydrolysis_probe",
            "oligos": {"forward": {"seq": fwd}, "reverse": {"seq": rev}, "probe": {"seq": probe}},
            "citation": {"doi": "10.3389/fcimb.2025.1524025"},
            "status": "draft",
        }
    )


def _score(name: str, oligos: tuple[str, str, str], record: str, cfg: dict) -> dict[str, Any]:
    from assaywatch.score import screen_record

    call = screen_record(_make_assay(name, *oligos), "template", record, cfg)
    row = call.as_row()
    keys = (
        "fwd_penalty",
        "rev_penalty",
        "probe_penalty",
        "fwd_mispairs",
        "rev_mispairs",
        "probe_mispairs",
        "fwd_mm_from_3prime",
        "rev_mm_from_3prime",
        "probe_mm_from_3prime",
        "exclusion",
    )
    return {"call": call.call, "penalty": call.penalty, "reason": call.reason, **{k: row[k] for k in keys}}


def _perfect_match(scored: dict[str, Any]) -> bool:
    """Called detect at penalty 0 with no mispair on any oligo."""
    return (
        scored["call"] == "detect"
        and scored["penalty"] == 0
        and not any(scored[k] for k in ("fwd_mispairs", "rev_mispairs", "probe_mispairs"))
    )


def _mispair_count(cell: str) -> int:
    return len([x for x in str(cell).split(",") if x])


def _reference(rows: list[dict[str, Any]], ttype: str) -> tuple[list[float] | None, int, str]:
    """(mean Ct per copy number, rows used, basis) over one assay's reference rows.

    The reference rows are the assay's unmarked perfect matches (`reference` set by the
    caller); an assay with none falls back to its rows whose ID starts `PC`. Same template
    type when there is one, else either type. A reference cell that is not a number is
    left out of the mean at that copy number only.
    """
    refs = [r for r in rows if r["reference"]]
    if not refs:
        # No perfect match in the assay: its wild-type positive controls, as the paper reads them.
        refs = [r for r in rows if r["template_id"].upper().startswith("PC")]
        kind = "PC rows, no unmarked perfect match"
    else:
        kind = "perfect matches"
    same = [r for r in refs if r["template_type"] == ttype]
    pool, basis = (same, f"{kind}, same type") if same else (refs, f"{kind}, either type")
    if not pool:
        return None, 0, "none"
    ref = []
    for i in range(len(_COPIES)):
        vals = [r["ct"][i] for r in pool if r["ct"][i] is not None and not kc._is_nd(r["ct"][i])]
        if not vals:
            return None, len(pool), basis
        ref.append(statistics.mean(float(v) for v in vals))
    return ref, len(pool), basis


def _oligo_disagreements(oligos: tuple[str, str, str], read: list[str]) -> int:
    """Positions where the printed oligos and the template reading both name a base and differ.

    A printed degenerate base (Y, R, W and so on) agrees with any base it stands for.
    `read` is `kc._read_oligos` in template sense, in written order (first primer, probe,
    second primer). The probe is compared on whichever strand gives fewer differences.
    """
    fwd, rev, probe = oligos
    first, probe_read, second = read

    def diff(a: str, b: str) -> int | None:
        if len(a) != len(b):
            return None
        return sum(1 for x, y in zip(a, b, strict=True) if y != "?" and not base_matches(x, y))

    d_f = diff(fwd, first)
    d_r = diff(reverse_complement(rev), second)
    probes = [
        x for x in (diff(probe, probe_read), diff(reverse_complement(probe), probe_read)) if x is not None
    ]
    if d_f is None or d_r is None or not probes:
        return -1
    return d_f + d_r + min(probes)


def _site_lengths(marked: str) -> tuple[int, ...]:
    return tuple(len(s.text) for s in kc._parse_template(marked).sites)


def _sites_key(assay: str, marked: str, ttype: str) -> tuple[str, tuple[str, ...], str]:
    """(Knight's assay name, the three marked binding sites, DNA or RNA): one template in both papers."""
    tpl = kc._parse_template(marked)
    return _KNIGHT_NAME.get(assay, assay), tuple(s.text for s in tpl.sites), ttype


def _same_cts(a: list[Any], b: list[Any], tol: float = 0.01) -> bool:
    for x, y in zip(a, b, strict=True):
        if kc._is_nd(x) or kc._is_nd(y) or x is None or y is None:
            if str(x) != str(y):
                return False
        elif abs(float(x) - float(y)) > tol:
            return False
    return True


def _spearman_points(rows: list[dict], keep_nd: bool) -> list[tuple[float, float]]:
    """(total penalty, largest Ct change) per template, as #36 ranked them.

    A template with any ND cell ranks above every number (`keep_nd`) or is left out;
    a `no_amplicon` template has no penalty and is left out.
    """
    pts = []
    for r in rows:
        if r["penalty"] is None:
            continue
        if any(kc._is_nd(c) for c in r["ct"]):
            if keep_nd:
                pts.append((r["penalty"], float("inf")))
        elif r["max_delta_ct"] is not None:
            pts.append((r["penalty"], r["max_delta_ct"]))
    return pts


def _alternative_labels(ct: list[Any], ref: list[float]) -> dict[str, bool]:
    """#36's alternative label rules that need only this template's Ct and its reference.

    #36's other two alternatives (blank cells as ND, and a reference built another way
    from the study means) have no counterpart here: File 2 has no blank Ct cells and
    no study column.
    """
    out = {"two or more of four (the paper's rule)": kc._significantly_changed(ct, ref)}
    for i, c in enumerate(_COPIES):
        out[f"{c:,} copies alone"] = kc._significantly_changed([ct[i]], [ref[i]], min_changed=1)
    out["threshold 5, two or more"] = kc._significantly_changed(ct, ref, threshold=5.0)
    return out


def _confusion_line(rows: list[dict], positive: frozenset[str], label: str = "changed") -> str:
    c = kc._confusion(rows, positive, label)
    se, sp = kc._sens_spec(c)
    return f"TP {c['TP']}, FN {c['FN']}, FP {c['FP']}, TN {c['TN']}; sensitivity {se}, specificity {sp}"


# --- main ------------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("indir", type=Path, help="folder holding Otwell 2025's Table1.xlsx and Table2.xlsx")
    ap.add_argument("--knight", type=Path, default=ROOT / "local" / "knight2025-supplement")
    ap.add_argument("--out", type=Path, default=ROOT / "local" / "otwell2025-confusion")
    ap.add_argument("--config", type=Path, default=None, help="config.yaml (default: the repo's)")
    args = ap.parse_args(argv)

    import openpyxl

    from assaywatch.score import load_config

    cfg = load_config(args.config)
    for name, want in _SHA256.items():
        got = _sha256(args.indir / name)
        if got != want:
            raise SystemExit(f"{name}: SHA-256 {got}, expected {want}")
    wb1 = openpyxl.load_workbook(args.indir / _FILE1, read_only=True, data_only=True)
    oligos = _oligos_by_assay(list(wb1["oligos"].iter_rows(values_only=True))[1:])
    wb2 = openpyxl.load_workbook(args.indir / _FILE2, read_only=True, data_only=True)
    sheet = wb2.worksheets[0]
    rows = _template_rows(list(sheet.iter_rows(values_only=True)))

    out: list[str] = []

    def say(s: str = "") -> None:
        out.append(s)

    say("## Inputs")
    for name in (_FILE1, _FILE2):
        say(f"- {name}: SHA-256 {_sha256(args.indir / name)}")
    say(
        f"- {_FILE2} sheet {sheet.title!r}: {len(rows)} template rows, {len({r['assay'] for r in rows})} assays"
    )
    say(f"- {_FILE1} sheet 'oligos': oligos for the {len(oligos)} assays File 2 tests")
    nd = sum(kc._is_nd(v) for r in rows for v in r["ct"])
    blank = sum(v is None for r in rows for v in r["ct"])
    say(f"- Ct cells: {nd} ND and {blank} blank, of {4 * len(rows)}")
    say()

    # ---- parse, score, perfect matches -------------------------------------------
    by_assay: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        tpl = kc._parse_template(r["marked"])
        r["template_type"] = _template_type(r["template_id"])
        r["has_deletion"] = any(s.deletions for s in tpl.sites)
        r["marked_subs"] = sum(len(s.substitutions) for s in tpl.sites)
        r.update(_score(r["assay"], oligos[r["assay"]], tpl.record, cfg))
        r["perfect_match"] = _perfect_match(r)
        # A perfect match whose marks show a substitution writes the oligo's own base at
        # a marked position: the file says it changed, the record says it did not. It is
        # scored, not used as a reference.
        r["reference"] = r["perfect_match"] and r["marked_subs"] == 0 and not r["has_deletion"]
        by_assay[r["assay"]].append(r)

    say("## The printed oligos against the templates")
    body = []
    for a in sorted(by_assay):
        # The reading needs one set of site lengths; templates marking a site at another
        # length (an insertion or a differently drawn site) are set aside and counted.
        lengths = Counter(_site_lengths(r["marked"]) for r in by_assay[a])
        common = lengths.most_common(1)[0][0]
        used = [r["marked"] for r in by_assay[a] if _site_lengths(r["marked"]) == common]
        read = kc._read_oligos(used)
        d = _oligo_disagreements(oligos[a], read)
        unread = sum(s.count("?") for s in read)
        body.append([a, len(by_assay[a]), len(by_assay[a]) - len(used), d, unread])
    say(
        kc._md_table(
            [
                "Assay",
                "Rows",
                "Set aside (other site lengths)",
                "Positions printed and read that differ",
                "Positions no template settles",
            ],
            body,
        )
    )
    say("- A difference of -1 means a site's printed length is not the marked length.")
    say(
        f"- Assays where the two readings differ somewhere: {sum(1 for b in body if b[3] != 0)} of {len(body)}"
    )
    say()

    # ---- the reference and the label --------------------------------------------
    pm = [r for r in rows if r["perfect_match"]]
    ids = Counter(r["template_id"].split("-")[0].split(" ")[0].split("_")[0] for r in pm)
    say("## The reference")
    say(
        f"- Label: Ct more than 3 above the reference, or ND, at 2 or more of the {len(_COPIES)} copy numbers "
        f"({', '.join(f'{c:,}' for c in _COPIES)} per reaction)"
    )
    say(f"- Rows the screen finds a perfect match for: {len(pm)} of {len(rows)}")
    say(f"  - by ID stem: {', '.join(f'{k} {v}' for k, v in sorted(ids.items()))}")
    pc_named = [r for r in rows if r["template_id"].upper().startswith("PC")]
    say(
        f"- Rows whose ID starts PC: {len(pc_named)}; of them perfect matches: {sum(r['perfect_match'] for r in pc_named)}"
    )
    for r in pc_named:
        if not r["perfect_match"]:
            say(
                f"  - {r['assay']} / {r['template_id']} (sheet row {r['sheet_row']}): {r['call']} at {r['penalty']}; "
                f"mispairs forward {r['fwd_mispairs'] or '-'}, reverse {r['rev_mispairs'] or '-'}, probe {r['probe_mispairs'] or '-'}"
            )
    selfsub = [r for r in pm if not r["reference"]]
    say(f"- Perfect matches whose marks show a change (scored, not a reference): {len(selfsub)}")
    for r in selfsub:
        say(
            f"  - {r['assay']} / {r['template_id']}: marked substitutions {r['marked_subs']}, deletion {r['has_deletion']}"
        )
    bases: Counter = Counter()
    for group in by_assay.values():
        fallback = not any(r["reference"] for r in group)
        for r in group:
            # In an assay with no perfect match, its PC rows are the reference instead.
            r["is_reference"] = r["reference"] or (fallback and r["template_id"].upper().startswith("PC"))
        for r in group:
            ref, n_ref, basis = _reference(group, r["template_type"])
            r["reference_rows"] = n_ref
            r["reference_basis"] = basis
            r["ref"] = ref
            r["max_delta_ct"] = None
            if r["is_reference"] or ref is None:
                r["changed"] = None
                continue
            bases[basis] += 1
            r["changed"] = kc._significantly_changed(r["ct"], ref)
            r["max_delta_ct"] = kc._max_delta_ct(r["ct"], ref)
    tests = [r for r in rows if r["changed"] is not None]
    refs = [r for r in rows if r["is_reference"]]
    say(f"- Reference rows: {len(refs)}; templates scored against a reference: {len(tests)}")
    for b, k in sorted(bases.items()):
        where = Counter(r["assay"] for r in tests if r["reference_basis"] == b)
        say(f"  - reference = {b}: {k} templates ({', '.join(f'{a} {n}' for a, n in sorted(where.items()))})")
    for a in sorted({r["assay"] for r in tests if r["reference_basis"].startswith("PC rows")}):
        say(f"  - assay with no unmarked perfect match, so its PC rows are the reference: {a}")
    say(
        f"- Changed (Ct up over 3, or ND, at two or more of four copy numbers): {kc._frac(sum(r['changed'] for r in tests), len(tests))}"
    )
    say()

    # ---- Otwell's own mismatch counts against the screen's -----------------------
    sub_only = [r for r in tests if not r["has_deletion"]]
    agree = [
        r
        for r in sub_only
        if (int(r["fwd_mm_otwell"] or 0), int(r["rev_mm_otwell"] or 0), int(r["probe_mm_otwell"] or 0))
        == tuple(_mispair_count(r[k]) for k in ("fwd_mispairs", "rev_mispairs", "probe_mispairs"))
    ]
    say("## File 2's mismatch counts against the screen's")
    say(
        f"- Substitution-only templates where File 2's forward, reverse and probe mismatch counts equal the "
        f"screen's mispairs per oligo: {kc._frac(len(agree), len(sub_only))}"
    )
    for r in sub_only:
        if r not in agree:
            say(
                f"  - {r['assay']} / {r['template_id']}: File 2 forward {r['fwd_mm_otwell']}, reverse "
                f"{r['rev_mm_otwell']}, probe {r['probe_mm_otwell']}; screen mispairs forward "
                f"{r['fwd_mispairs'] or '-'}, reverse {r['rev_mispairs'] or '-'}, probe {r['probe_mispairs'] or '-'}"
            )
    say()

    # ---- the rows Knight already holds -------------------------------------------
    say("## Overlap with Knight 2025")
    td, fr, _ = kc._load(args.knight)
    knight_keys: dict[tuple, list[str]] = defaultdict(list)
    for r in td:
        knight_keys[_sites_key(r[0], r[2], _template_type(str(r[1])))].append(r[1])
    controls: dict[tuple[str, str], list[list[float]]] = defaultdict(list)
    knight_ct: dict[tuple[str, str], list[tuple[str, list[Any]]]] = defaultdict(list)
    for r in fr:
        if r[2] == kc._CONTROL_ID:
            controls[(r[0], r[1])].append(list(r[3:7]))
        else:
            knight_ct[(r[1], r[2])].append((r[0], list(r[3:7])))
    non_pm = [r for r in rows if not r["is_reference"]]
    for r in non_pm:
        key = _sites_key(r["assay"], r["marked"], r["template_type"])
        r["in_knight"] = key in knight_keys
        measured = [
            (study, ct) for tid in knight_keys.get(key, []) for study, ct in knight_ct.get((key[0], tid), [])
        ]
        same = [(s, ct) for s, ct in measured if _same_cts(r["ct"], ct)]
        r["same_measurement"] = bool(same)
        r["rounded_measurement"] = not same and any(_same_cts(r["ct"], ct, 0.5) for _, ct in measured)
        r["knight_changed"] = None
        if same:
            study, ct = same[0]
            r["knight_changed"] = kc._significantly_changed(ct, kc._reference_ct(study, key[0], controls))
        # Every Knight measurement of this template, labelled with its own-study control.
        r["knight_labels"] = [
            kc._significantly_changed(ct, kc._reference_ct(study, key[0], controls)) for study, ct in measured
        ]
    shared = [r for r in non_pm if r["in_knight"]]
    same_m = [r for r in shared if r["same_measurement"]]
    rounded = [r for r in shared if r["rounded_measurement"]]
    repeat = [r for r in shared if not r["same_measurement"] and not r["rounded_measurement"]]
    new = [r for r in non_pm if not r["in_knight"]]
    say(f"- {kc._FILE1}: SHA-256 starts {kc._sha256_prefix(args.knight / kc._FILE1)}")
    say(
        f"- Non-reference templates whose three marked binding sites and template type (DNA or RNA) match a "
        f"Knight template of the same assay: {len(shared)} of {len(non_pm)}"
    )
    say(f"  - four Ct cells equal (to 0.01) to a Knight measurement of that template: {len(same_m)}")
    say(f"  - not to 0.01 but within 0.5 at every copy number (the same run, rounded): {len(rounded)}")
    say(f"  - no Knight measurement within 0.5: {len(repeat)}")
    same_lab = sum(
        bool(r["knight_labels"])
        and r["changed"] is not None
        and all(k == r["changed"] for k in r["knight_labels"])
        for r in repeat
    )
    say(f"    - label here equal to the label of every Knight measurement of it: {same_lab} of {len(repeat)}")
    for r in repeat:
        if not all(k == r["changed"] for k in r["knight_labels"]):
            say(
                f"      - {r['assay']} / {r['template_id']}: changed here {r['changed']}; Knight's measurements "
                f"{', '.join(str(k) for k in r['knight_labels'])}"
            )
    for a, k in sorted(Counter(r["assay"] for r in repeat).items()):
        one_probe = sum(
            r["assay"] == a and r["marked_subs"] == 1 and not r["has_deletion"] and bool(r["probe_mispairs"])
            for r in repeat
        )
        say(f"    - {a}: {k} ({one_probe} with one marked substitution, in the probe)")
    say(f"- Non-reference templates Knight does not hold: {len(new)}")
    for a, k in sorted(Counter(r["assay"] for r in new).items()):
        rna = sum(r["assay"] == a and r["template_type"] == "RNA" for r in new)
        say(f"  - {a}: {k} ({rna} RNA)")
    lab = [r for r in same_m if r["changed"] is not None and r["knight_changed"] is not None]
    agree_lab = sum(r["changed"] == r["knight_changed"] for r in lab)
    say(
        f"- Same measurement, labelled both ways: this entry's reference and Knight's own-study control give "
        f"the same label on {agree_lab} of {len(lab)}"
    )
    for r in lab:
        if r["changed"] != r["knight_changed"]:
            say(
                f"  - {r['assay']} / {r['template_id']}: changed here {r['changed']}, with Knight's control "
                f"{r['knight_changed']}"
            )
    say()

    # ---- File 1's Japan oligos against #36's reading ------------------------------
    # #36 read Japan_N's and Japan_N2's oligos from Knight's templates, pooled as one
    # design. File 1 prints them, with different reverse primers. Each Knight template of
    # the two assays is scored both ways here.
    say("## File 1's Japan_N and Japan_N2 oligos against #36's reading")
    pooled = [r for r in td if r[0] in kc._SAME_DESIGN or r[0] in kc._SAME_DESIGN.values()]
    read36 = kc._read_oligos([r[2] for r in pooled])
    f36, r36, p36 = kc._assay_oligos(read36)
    say(f"- #36's reading (forward, reverse, probe): {f36}, {r36}, {p36}")
    for a in sorted({r[0] for r in pooled}):
        f, rv, p = oligos[a]
        say(f"- File 1, {a}: {f}, {rv}, {p}")
    moved = 0
    for r in sorted(pooled, key=lambda x: (x[0], x[1])):
        tpl = kc._parse_template(r[2])
        then = kc._score_template(r[0], read36, tpl, cfg)
        now = _score(r[0], oligos[r[0]], tpl.record, cfg)
        then_s = f"{then.get('call', then['status'])} {then.get('penalty', '')}".strip()
        now_s = f"{now['call']} {now['penalty'] if now['penalty'] is not None else ''}".strip()
        moved += then_s != now_s
        say(f"  - {r[0]} / {r[1]}: #36 {then_s}; with File 1's oligos {now_s}")
    say(f"- Knight templates of the two assays whose call or penalty differs: {moved} of {len(pooled)}")
    say()

    # ---- confusion tables --------------------------------------------------------
    calls = ["detect", "reduced", "fail", "no_amplicon", "indeterminate"]
    readings = (
        ("not detected = reduced, fail or no_amplicon (#36's reading)", _NOT_DETECTED),
        ("not detected = fail or no_amplicon", _FAIL_ONLY),
    )

    def call_table(subset: list[dict], title: str) -> None:
        say(f"### {title} (n = {len(subset)})")
        body = []
        for c in calls:
            k = [r for r in subset if r["call"] == c]
            if k:
                body.append([c, sum(r["changed"] for r in k), sum(not r["changed"] for r in k), len(k)])
        body.append(
            ["total", sum(r["changed"] for r in subset), sum(not r["changed"] for r in subset), len(subset)]
        )
        say(kc._md_table(["AssayWatch call", "Changed", "Not changed", "Total"], body))
        say()
        for name, positive in readings:
            say(f"- {name}: {_confusion_line(subset, positive)}")
        say()

    say("## Confusion tables")
    call_table([r for r in tests if not r["has_deletion"]], "Substitution-only templates")
    call_table([r for r in tests if r["has_deletion"]], "Templates with a deletion in a binding site")
    call_table(tests, "All templates with a reference")
    new_t = [r for r in tests if not r["in_knight"]]
    call_table(
        [r for r in new_t if not r["has_deletion"]], "Substitution-only templates Knight does not hold"
    )
    rep_t = [
        r for r in tests if r["in_knight"] and not r["same_measurement"] and not r["rounded_measurement"]
    ]
    call_table(rep_t, "Templates Knight holds, measured again")

    say("### Errors, substitution-only, reduced, fail or no_amplicon as not detected")
    sub_t = [r for r in tests if not r["has_deletion"]]
    for kind, sel in (
        ("False negatives", lambda r: r["call"] not in _NOT_DETECTED and r["changed"]),
        ("False positives", lambda r: r["call"] in _NOT_DETECTED and not r["changed"]),
    ):
        k = [r for r in sub_t if sel(r)]
        say(f"- {kind}: {len(k)}")
        by = Counter((r["assay"], r["call"]) for r in k)
        say("  - by assay and call: " + ", ".join(f"{a} {c} {n}" for (a, c), n in sorted(by.items())))
        for r in k:
            d = r["max_delta_ct"]
            say(
                f"  - {r['assay']} / {r['template_id']} ({'in Knight' if r['in_knight'] else 'not in Knight'}): "
                f"{r['call']} at {r['penalty']}; penalised {kc._penalised_oligos(r)}; mispairs forward "
                f"{r['fwd_mispairs'] or '-'}, reverse {r['rev_mispairs'] or '-'}, probe {r['probe_mispairs'] or '-'}; largest Ct change "
                f"{'n/a' if d is None else f'{d:.2f}'}"
            )
    say()

    # ---- where the substitution-only result comes from ------------------------------
    say("## Where the substitution-only result comes from")
    say("Reduced, fail or no_amplicon as not detected throughout this section.")
    say()
    by_a = Counter(r["assay"] for r in sub_t)
    big, n_big = by_a.most_common(1)[0]
    say(f"- Largest assay: {big}, {n_big} of {len(sub_t)} substitution-only templates")
    say(f"  - {big} alone: {_confusion_line([r for r in sub_t if r['assay'] == big], _NOT_DETECTED)}")
    say(f"  - every other assay: {_confusion_line([r for r in sub_t if r['assay'] != big], _NOT_DETECTED)}")
    body = []
    for a in sorted(by_a):
        c = kc._confusion([r for r in sub_t if r["assay"] == a], _NOT_DETECTED)
        body.append([a, by_a[a], c["TP"], c["FN"], c["FP"], c["TN"]])
    say(kc._md_table(["Assay", "n", "TP", "FN", "FP", "TN"], body))
    say()
    for r in sub_t:
        r["changed_knight_where_held"] = r["changed"] if r["knight_changed"] is None else r["knight_changed"]
    moved_lab = [r for r in sub_t if r["changed_knight_where_held"] != r["changed"]]
    say(
        f"- With Knight's own-study label wherever the same measurement is in Knight's files: "
        f"{_confusion_line(sub_t, _NOT_DETECTED, 'changed_knight_where_held')}"
    )
    say(
        f"  - templates whose label differs: {len(moved_lab)}, changed under Knight's control and not here: "
        f"{sum(bool(r['knight_changed']) for r in moved_lab)}"
    )
    say()

    say("### By label rule, substitution-only templates")
    rule_rows = []
    for r in sub_t:
        rule_rows.append({"call": r["call"], **_alternative_labels(r["ct"], r["ref"])})
    body = []
    for name in rule_rows[0]:
        if name == "call":
            continue
        c = kc._confusion(rule_rows, _NOT_DETECTED, name)
        se, sp = kc._sens_spec(c)
        body.append([name, sum(r[name] for r in rule_rows), se, sp])
    say(kc._md_table(["Label", "Changed", "Sensitivity", "Specificity"], body))
    say()

    from scipy.stats import spearmanr

    say("## Ct change against total penalty")
    for subset, title in ((sub_t, "Substitution-only templates"), (tests, "All templates with a reference")):
        for keep, how in ((True, "ND ranked highest"), (False, "ND templates left out")):
            pts = _spearman_points(subset, keep)
            res = spearmanr([a for a, _ in pts], [b for _, b in pts])
            say(
                f"- {title}, no_amplicon left out, {how}: Spearman rho {float(res[0]):.3f} "
                f"(n = {len(pts)}, {len(subset) - len(pts)} left out, p = {float(res[1]):.2g})"
            )
    say()

    # ---- the per-template table ---------------------------------------------------
    args.out.mkdir(parents=True, exist_ok=True)
    cols = [
        "sheet_row", "assay", "template_id", "template_type", "issue", "marked", "has_deletion",
        "perfect_match", "is_reference", "call", "penalty", "fwd_penalty", "rev_penalty", "probe_penalty",
        "fwd_mispairs", "rev_mispairs", "probe_mispairs", "reference_basis", "reference_rows",
        "changed", "in_knight", "same_measurement", "rounded_measurement", "knight_changed",
        *[f"ct_{c}" for c in _COPIES], *[f"ref_{c}" for c in _COPIES],
    ]  # fmt: skip
    with (args.out / "otwell2025-templates.tsv").open("w", newline="") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(cols)
        for r in rows:
            flat = {
                **r,
                **{f"ct_{c}": r["ct"][i] for i, c in enumerate(_COPIES)},
                **{
                    f"ref_{c}": "" if r.get("ref") is None else round(r["ref"][i], 3)
                    for i, c in enumerate(_COPIES)
                },
            }
            w.writerow(["" if flat.get(c) is None else flat.get(c) for c in cols])
    text = "\n".join(out) + "\n"
    (args.out / "summary.md").write_text(text)
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
