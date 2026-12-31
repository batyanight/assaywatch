# AssayWatch's call against Knight 2025's measured Ct change (#36)

2026-12-30. Follow-up to `2026-12-15-fda-mismatch-calibration-comparison.md` (section 6) and
`2026-12-28-knight-2025-supplement.md`. Journal entry, history not a plan. Read-only: no change
to scoring, `config.yaml`, the registry or any output. Scored at origin/main b36601f.

Source: Knight B et al., "Using machine learning models to predict the impact of template
mismatches on polymerase chain reaction assay performance", Sci Rep 2025,
[doi:10.1038/s41598-025-98444-8](https://doi.org/10.1038/s41598-025-98444-8) (PMC12064694,
CC BY), Supplementary Files 1 and 2. Every count about the templates and Ct values below is
derived from those files. The files stay out of git (`local/knight2025-supplement/`,
SHA-256 prefixes f9f917c27c3a5462 and c6ee6434301bd9d3, both checked by the script).

Regenerate everything here with:

    python scripts/knight_confusion.py local/knight2025-supplement

It prints these tables and writes a per-template table to `local/knight2025-confusion/`
(gitignored, because it carries the paper's sequences and Ct values).

## Where the label's definition comes from

One fetch of the paper's full text from Europe PMC
(`https://www.ebi.ac.uk/europepmc/webservices/rest/PMC12064694/fullTextXML`) returned HTTP 500,
so the paper was not re-read today. The definition is the one the 2026-12-15 entry read from
the PMC full text: the Ct change is mutant Ct minus perfect-match Ct at each of 50, 500, 5,000
and 50,000 copies per reaction, and a template is "Significantly Changed" when more than one of
the four copy numbers is changed (here: over 3, or not detected). That reading is confirmed
against the files: it gives 90 changed and 138 not changed of 228, and Supplementary File 2's
random-forest sensitivity and specificity at "CT > 3 or ND" (77/90 and 123/138) are reproduced
by exactly one split of 228, which is 90 and 138. The same rule gives 68 changed at threshold 5,
which also matches File 2 (43/68), and 144 at threshold 1, where File 2 implies 148; the
threshold-1 label is not used below.

## The four points settled before the join

1. Fifteen designs, sixteen names. Japan_N (2 templates) and Japan_N2 (14 templates) have binding
   sites of the same lengths, and their oligos read from the templates agree at all 58 of 60
   positions both show, with no disagreement. They are one primer and probe design under two
   names. The script pools their templates to read the oligos and keeps the names apart in the
   tables.
2. Template IDs. "Template Details" has 228 rows, 221 distinct IDs and 223 distinct (assay, ID)
   pairs. Five IDs repeat within one assay (one in CDC-N1, four in CDC-N2), each twice with
   identical sequences: the same template run in two studies. Two IDs ("BA.1 Twist RNA 1" and
   "2") are used by both BVP 501Y and Yale 69/70 del, with different marked sequences, so they
   are the same material read by two assays. "Full Experiment Result" has 266 rows: 228 template
   rows and 38 rows of "Positive Control (Perfect Match)". Its 222 distinct IDs are the 221
   template IDs plus the control ID. Every (assay, ID) pair occurs as often in one sheet as in
   the other, so the join is by (assay, ID), the k-th row with the k-th; where an ID repeats its
   sequences are identical, so the pairing order cannot change a score.
3. The reference. The 38 control rows sit in 37 (study, assay) pairs (one study ran two), and
   every assay has at least one. 146 of 228 template rows have a control in their own study and
   use it (two averaged where there are two); the other 82 use the mean of their assay's
   controls. Using the assay mean for every row instead gives 89 changed, not 90.
4. Cells that are not numbers. Of 912 template Ct cells, 60 are `ND` and 9 are blank; no control
   cell is either. By copy number: 27 ND and 6 blank at 50 copies, 17 and 3 at 500, 8 and 0 at
   5,000, 8 and 0 at 50,000. ND counts as changed. A blank counts neither way; counting blanks
   as ND instead leaves the 90 unchanged.

## Method

The oligos are read from the templates, which is what "the bundled primer and probe sets"
means here: no Knight assay is in `registry/`. An upper-case base inside a site is one the
oligo matches, so each oligo position is taken from any template of the assay that shows it
upper case. A position no template shows, or that two templates show differently, is unknown.
The forward primer is the first `[]` site as written, the reverse primer the reverse
complement of the second, and the probe the `()` site.

Each template becomes one record (upper case, deleted bases removed) and is scored by
`assaywatch.score.screen_record` with the shipped `config.yaml`, as an assay of chemistry
`hydrolysis_probe` with no declared product size. Where an oligo base is unknown, every base
the files allow is tried. A template counts as scored only when every choice gives the same
call and the same total penalty.

As a check on the reading, the marks give Knight's own substitution and deletion counts
(Template Details' `% MM` and `# Del` columns, both fractions of oligo length) for all three
sites on 224 of 228 templates. Knight's P1 is the second written primer on 97 rows, read from
each row's length columns. The four that disagree are three BVP 501Y templates (omi_ForMms 1,
omi_RevMms 1, BA.1 Twist RNA 2), where the case marks and the counts contradict each other,
and HKU ORF1b FN4753, where Knight counts a probe substitution that is not marked.

"Not detected" for the binary tables is `reduced`, `fail` or `no_amplicon`, because
`config.yaml` `drift.reduced_not_detected_for` lists `hydrolysis_probe` and `mgb`: for a probe
assay the repo itself counts only `detect` as detection. The stricter reading (`fail` or
`no_amplicon` only) is given beside it.

## What could be scored

| Group | Templates |
|---|---|
| Scored, substitutions only | 175 |
| Scored, a deletion in a binding site | 41 |
| Not determined by the files | 12 |
| Total | 228 |

The 12 not determined, with the outcomes the files allow:

| Assay / template | Label | Outcomes over the oligo choices |
|---|---|---|
| BVP 501Y / Mut | changed | detect 1.0 or fail 4.0 |
| BVP 501Y / omi_ForMms 1 | not changed | detect, reduced or fail (0.0 to 4.0) |
| BVP 501Y / omi_ForMms 2 | changed | detect 1.0 or fail 4.0 |
| BVP 501Y / omi_ForMms_RNA | changed | detect 1.0 or fail 4.0 |
| BVP 501Y / omi_RevMms 1 | changed | detect 1.0 or fail 4.0 |
| BVP 501Y / omi_RevMms 2 | not changed | reduced 3.0 or fail 3.5 to 4.0 |
| BVP 501Y / omi_RevMms_RNA | not changed | reduced 3.0 or fail 3.5 to 4.0 |
| BVP 501Y / BA.1 Twist RNA 2 | not changed | detect, reduced or fail (0.0 to 4.0) |
| C3 ORF3a / FN4331 | changed | fail, 3.0 to 9.0 |
| France_IP2 / FN5140 | changed | detect 0.0 to fail 9.0 |
| Noblis.40 / FN4752 | changed | detect 1.0 or reduced 2.0 |
| Young-ORF1ab / FN4739 | changed | reduced 3.0 or fail 4.0 to 7.0 |

BVP 501Y's templates disagree with each other on three oligo positions (two templates mark
the same base upper case and lower case), so its oligos cannot be read. The other four come
from single-template assays whose substituted positions hide the oligo base, and the score
depends on which base it is (the G:T and T:G entries of `scoring.mispair_penalty` price some
choices at zero).

How score.py treats a deletion, from the 41 scored templates that carry one:

- A deletion in the probe site: 18 templates. In 15 the ungapped search finds no probe site,
  and the call is `fail` with reason "no probe site inside amplicon" and a total penalty of 0.0
  (the primers alone). The other 3, each a one-base deletion in C4 ORF8's probe, are found
  shifted and the shifted bases scored as mismatches (2 `fail`, 1 `reduced`).
- A deletion in a primer site: 23 templates. In 15 the site is found shifted and scored as
  mismatches (9 `reduced`, 5 `fail`, and 1 `detect` at 0.5 for Japan_N FN5357's one-base
  deletion near the 5' end). In 8 no site is found within 6 mismatches and the call is
  `no_amplicon`, labelled `truncated` because a synthetic template ends about 20 bases past the
  primer.

## Confusion tables

Substitution-only templates (n = 175):

| AssayWatch call | Changed | Not changed | Total |
|---|---|---|---|
| detect | 4 | 85 | 89 |
| reduced | 35 | 33 | 68 |
| fail | 17 | 1 | 18 |
| Total | 56 | 119 | 175 |

- Not detected = reduced, fail or no_amplicon: TP 52, FN 4, FP 34, TN 85. Sensitivity 52/56
  (0.93), specificity 85/119 (0.71).
- Not detected = fail or no_amplicon: TP 17, FN 39, FP 1, TN 118. Sensitivity 17/56 (0.30),
  specificity 118/119 (0.99).

Templates with a deletion in a binding site (n = 41):

| AssayWatch call | Changed | Not changed | Total |
|---|---|---|---|
| detect | 1 | 0 | 1 |
| reduced | 2 | 8 | 10 |
| fail | 15 | 7 | 22 |
| no_amplicon | 8 | 0 | 8 |
| Total | 26 | 15 | 41 |

- Reduced, fail or no_amplicon: sensitivity 25/26 (0.96), specificity 0/15 (0.00).
- Fail or no_amplicon: sensitivity 23/26 (0.88), specificity 8/15 (0.53).

All 216 scored templates together: sensitivity 77/82 (0.94) and specificity 85/134 (0.63) under
the first reading; 40/82 (0.49) and 126/134 (0.94) under the second.

Per assay, substitution-only templates, first reading. The last column counts the assay's
templates that are in the deletion group or not determined.

| Assay | n | TP | FN | FP | TN | Sensitivity | Specificity | Not in this table |
|---|---|---|---|---|---|---|---|---|
| BVP 501Y | 2 | 2 | 0 | 0 | 0 | 2/2 | 0/0 | 8 |
| C3 ORF3a | 0 | | | | | | | 1 |
| C4 ORF8 | 5 | 0 | 0 | 3 | 2 | 0/0 | 2/5 | 13 |
| CDC-N1 | 51 | 3 | 1 | 11 | 36 | 3/4 | 36/47 | 0 |
| CDC-N2 | 57 | 14 | 3 | 3 | 37 | 14/17 | 37/40 | 0 |
| CHAN S | 1 | 1 | 0 | 0 | 0 | 1/1 | 0/0 | 0 |
| China N | 44 | 31 | 0 | 13 | 0 | 31/31 | 0/13 | 11 |
| France_IP2 | 0 | | | | | | | 1 |
| HKU ORF1b | 0 | | | | | | | 1 |
| Japan_N | 0 | | | | | | | 2 |
| Japan_N2 | 14 | 0 | 0 | 4 | 10 | 0/0 | 10/14 | 0 |
| NCOV-N-GENE | 0 | | | | | | | 1 |
| Noblis.40 | 0 | | | | | | | 1 |
| Yale 69/70 del | 0 | | | | | | | 4 |
| Young-ORF1ab | 0 | | | | | | | 1 |
| Young-S | 1 | 1 | 0 | 0 | 0 | 1/1 | 0/0 | 9 |

Where the errors sit, substitution-only, first reading:

- The 4 false negatives are all `detect` on a single forward-primer substitution: CDC-N1
  T28306C at the 3'-terminal base (penalty 0.0, because the T:G mispair is priced at zero by
  `scoring.mispair_penalty`; largest Ct change 4.49), CDC-N2 C29177T at 7 nt from the 3' end
  (1.0; 6.04), and CDC-N2 C29171T at 13 nt (0.5; run twice, 6.15 and 8.68).
- Of the 34 false positives, 33 are `reduced`: 17 from forward-primer mismatches only, 4 from
  reverse only, 11 from the probe only, 1 from both primers. All 13 China N false positives carry
  the same three substitutions at the forward primer's 5'-most bases (0.5 each, 1.5 in all).

## The label at other copy numbers

Substitution-only templates, first reading:

| Label | Changed | Sensitivity | Specificity |
|---|---|---|---|
| Two or more of four copy numbers (the paper's rule) | 56 | 52/56 (0.93) | 85/119 (0.71) |
| 50 copies alone | 50 | 47/50 (0.94) | 86/125 (0.69) |
| 500 copies alone | 50 | 47/50 (0.94) | 86/125 (0.69) |
| 5,000 copies alone | 54 | 50/54 (0.93) | 85/121 (0.70) |
| 50,000 copies alone | 53 | 49/53 (0.92) | 85/122 (0.70) |
| Two or more, blank cells as ND | 56 | 52/56 (0.93) | 85/119 (0.71) |
| Two or more, reference always the assay mean | 55 | 52/55 (0.95) | 86/120 (0.72) |
| Threshold 5, two or more | 40 | 37/40 (0.93) | 86/135 (0.64) |

## Ct change against total penalty

For each template, the largest numeric Ct change over the four copy numbers. For the rank
correlation an ND at any copy number ranks the template above every numeric value (ND is the
largest change there is); the correlation without those templates is given too.

Substitution-only templates (n = 175):

| Total penalty | n | Changed | With any ND | Median largest Ct change |
|---|---|---|---|---|
| 0 | 14 | 1/14 (0.07) | 0 | 1.21 |
| Over 0, to 1 | 75 | 3/75 (0.04) | 0 | 0.94 |
| Over 1, to 3 | 74 | 41/74 (0.55) | 4 | 4.26 |
| Over 3, to 6 | 12 | 11/12 (0.92) | 2 | 5.47 |

Spearman rho 0.610 (n = 175); without the 6 templates that had any ND, 0.593 (n = 169).

All scored templates (n = 216):

| Total penalty | n | Changed | With any ND | Median largest Ct change |
|---|---|---|---|---|
| 0 | 29 | 12/29 (0.41) | 7 | 1.55 |
| Over 0, to 1 | 76 | 4/76 (0.05) | 0 | 0.95 |
| Over 1, to 3 | 84 | 43/84 (0.51) | 5 | 3.64 |
| Over 3, to 6 | 15 | 12/15 (0.80) | 2 | 5.09 |
| Over 6 | 4 | 3/4 (0.75) | 3 | 9.97 |
| No penalty (no_amplicon) | 8 | 8/8 (1.00) | 6 | 11.82 |

Spearman rho 0.405 (n = 208, the 8 `no_amplicon` templates have no penalty); without the 17
with any ND, 0.492 (n = 191). The penalty-0 band here holds the 15 probe-deletion `fail` calls,
whose total is 0.0 because the probe never scored, which is why the all-template rho is lower.

The p-values the script prints (below 1e-8 for all four) treat templates as independent. They
are not: most share an assay, a study and a run, so the p-values are not reported as evidence.

## Choices that could move a number, and by how much

- Binary reading of the call. `reduced` as not detected (the repo's rule for probe assays)
  against `fail` only: sensitivity 52/56 against 17/56, specificity 85/119 against 118/119
  (substitution-only).
- Deletion templates kept apart. Adding them gives 77/82 and 85/134 (first reading).
- The undetermined rule. Four of the twelve have a binary outcome that is the same under every
  choice (C3 ORF3a and Young-ORF1ab are not detected and changed; omi_RevMms 2 and
  omi_RevMms_RNA are not detected and not changed). Counting them gives sensitivity 54/58 and
  specificity 85/121. The other seven substitution-only ones could go either way: sensitivity
  54/63 to 59/63, specificity 85/123 to 87/123. France_IP2 FN5140 has a deletion and moves the
  deletion table by at most one.
- The reference control. Assay mean throughout instead of the own-study control: one template
  changes label (90 to 89 changed overall); substitution-only 52/55 and 86/120.
- Copy number. Single copy numbers give sensitivity 0.92 to 0.94 and specificity 0.69 to 0.70
  (table above).
- Blank Ct cells. As ND instead of neither: no change.
- Chemistry. `hydrolysis_probe`; `mgb` would score identically because `scoring.by_chemistry`
  overrides only `conventional`. Read from `config.yaml`, not rerun.
- No declared product size. The global 50 to 3,000 bp window applies. A declared size from the
  perfect-match amplicon with the 25% `declared_tolerance` would admit the same pairs, since the
  largest deletion here is 11 bases. Reasoned, not rerun.
- Japan_N pooled with Japan_N2. Touches only Japan_N's two templates, both in the deletion
  group.
- The Ct-change summary. Largest numeric change, ND ranked highest; dropping ND templates moves
  rho from 0.610 to 0.593 (substitution-only).

## The two questions are different

Knight's label asks whether a template's Ct rose by more than 3 cycles, or it went undetected,
at two of four copy numbers, on synthetic templates under one permissive protocol (TaqPath
master mix, 55 C anneal and extend). AssayWatch's call asks whether an assay still detects the
target in a real sample at the assay's own conditions. A 3-cycle shift with detection intact is
a "changed" template that a sample with ample target would still call positive, and a protocol
that tolerates mismatches makes fewer templates "changed" than a stricter published protocol
would. The agreement and disagreement above are measured against Knight's question, not ours.

## Limits

- Three assays carry 152 of the 175 substitution-only templates (CDC-N1 51, CDC-N2 57, China N
  44), so the pooled numbers are mostly theirs. Seven assays contribute 0 or 1 such templates.
- Cells are small: 4 false negatives, 1 `fail` among the not-changed, 12 templates in the
  penalty band over 3.
- China N contributes 13 not-changed templates and AssayWatch calls all 13 `reduced`; its
  specificity of 0/13 comes from one repeated 5'-end triple substitution.
- All templates are SARS-CoV-2 RNA-virus targets on one protocol. None of this speaks to the
  bacterial or structural loci most of the registry holds.
- Five templates run twice are counted twice, once per run, as Knight's 228 rows do.
- The 9 blank Ct cells and the threshold-1 label's 144 against Knight's implied 148 are not
  explained by the files.

## What this says and does not say about the scoring model

It says that on these templates the total penalty ranks Ct change in the expected direction
(rho 0.61 on 175 substitution-only templates), that the `reduced` band is where the two
labels part (35 changed against 33 not), and that `fail` on substitutions is almost always a
changed template (17 of 18). It shows two behaviours worth knowing: a deletion in the probe
site usually gives `fail` at penalty 0.0 (15 of 18), and a deletion in a primer site is scored
as shifted mismatches (15 of 23) or becomes `no_amplicon` (8 of 23).

It does not say the weights or the thresholds are wrong or right for AssayWatch's own question,
for the reason in the section above, and it does not test anything outside one virus, one
protocol and fifteen designs. No change to the model is proposed here; deletion handling is
#37, which is parked.
