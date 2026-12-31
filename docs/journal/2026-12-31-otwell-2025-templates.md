# AssayWatch's call against Otwell 2025's measured Ct, template by template (#38)

2026-12-31. Follow-up to `2026-12-15-fda-mismatch-calibration-comparison.md` (section 6) and
`2026-12-30-knight-2025-confusion-table.md` (#36). Journal entry, history not a plan. Read-only:
no change to scoring, `config.yaml`, the registry or any output.

Every number in this entry is printed by one command:

    python scripts/otwell_confusion.py local/otwell2025-supplement/files --knight local/knight2025-supplement

It also writes a per-template table to `local/otwell2025-confusion/` (gitignored, because it
carries the paper's sequences and Ct values). The check of ten values is a second command (see
"The check of ten values").

## The answer first

The same comparison as #36 can be made, and it is mostly the same data. Otwell's File 2 is the
wet-lab side of the experiments Knight's models were trained on (the paper says so in its
introduction). Of the 161 templates scored here, 131 have the same three marked binding sites
and template type as a Knight template; 101 of those carry Ct values equal to a Knight
measurement to 0.01, and 10 more agree within 0.5 at every copy number, which I read as the same
run rounded. So this is not an independent test of the scoring model. What is new is small. There
are 30 templates Knight's files do not hold and 20 Knight templates measured again, and File 1
prints the oligos #36 had to read back, which makes some of #36's undetermined templates
scorable.

On the 108 substitution-only templates, with `reduced`, `fail` and `no_amplicon` read as "not
detected", sensitivity is 32/38 (0.84) and specificity 29/70 (0.41). Read with only `fail` and
`no_amplicon` as not detected, they are 11/38 (0.29) and 64/70 (0.91).

Those headline rates are mostly one assay. China_N holds 53 of the 108, and there AssayWatch
calls every template not detected, so sensitivity is 25/25 and specificity 0/28. Over every other
assay together it is 7/13 (0.54) and 29/42 (0.69). So the specificity outside China_N is near
#36's, but the sensitivity is not. Outside China_N AssayWatch called 6 changed templates
`detect` (FN 6) and caught 7. That does not contradict #36: none of the six was in #36's
substitution-only table. Three are BVP 501Y and Noblis.40 templates #36 listed as "not
determined by the files" (it had to read the oligos back from the templates, and could not
settle these), two are new here, and Japan_N FN5357 was in #36's deletion group. File 1's printed
oligos are what make them scorable. Thirteen positives are too few to read a rate from.

Read by mismatch pattern rather than by template, both kinds of error are narrow. The misses are
templates with two or three mismatches in one primer, away from its 3' end, that the screen
prices at a total penalty of 1.0 (`detect`) and the bench shows changed. The China_N false
positives all carry the same three mismatches at the forward primer's 5' end (one with a variant
of the three), most with one more mismatch elsewhere; the screen calls them `reduced` or `fail`
and the bench tolerates them. Each is a question for how the penalty model prices those
patterns, to test against more data than these few designs. This entry does not conclude the
calls or the scoring should change.

## What the files hold

- File 1 (`Table1.xlsx`): sheet `oligos` prints the primers and probe of every assay the paper
  tracked, including the 16 that File 2 tests. Sheet `amplicons and references` gives each assay's
  amplicon and source.
- File 2 (`Table2.xlsx`): one sheet, `v2 summary table`, 200 template rows over 16 assays. Each row
  has the assay, a template ID, the "primary issue" (primer or probe), efficiency, R2, y-intercept,
  the average Ct at four copy numbers, the template marked as Knight marks it (square brackets for
  primer sites, round for the probe site, lower case for a substitution, `-` for a deleted base),
  and File 2's own mismatch counts per oligo. Of the 800 Ct cells, 83 are ND and 0 are blank.
- What File 2 does not hold: a study, plate or run for a row. Knight's files tie each template to
  the control run in the same study; Otwell's do not, and in several assays the rows run in order of
  their 50-copy Ct rather than grouped by run.

SHA-256 of the two files as extracted from Europe PMC's supplementary bundle on 2026-12-31
(`local/otwell2025-supplement/files/`, kept out of git; the script checks both):

- `Table1.xlsx`: 25815a55ebb8525e86da6d4f98af901e3e5bcec80cdb5f23dfc6ef02f3cfd556
- `Table2.xlsx`: d059ea8811a70e28ea0f0ef496b40f4ea2ef1f9638ee4b5a7c7b5e0b8bf41fc3

## How the comparison was made

- Oligos: the ones File 1 prints, not read back from the templates as #36 had to. As a check, the
  script reads them back from the templates anyway (`knight_confusion._read_oligos`). With a
  printed degenerate base taken to agree with any base it stands for, the two readings differ at no
  position in any of the 16 assays. One Japan_N2 template marks a site at another length and was
  left out of that check only.
- Record: the template with its marks removed. Each is scored with `score.screen_record` as it
  ships, as a hydrolysis-probe assay.
- File 2's own mismatch counts agree with the screen's mispairs on every oligo for 107/108
  substitution-only templates. The exception is CDC_N2 C29200G: File 2 counts one probe mismatch,
  but the template writes the probe's own base at the marked position, so the screen sees none.
- Label: #36's. Changed when the Ct is more than 3 above the reference, or ND, at 2 or more of the
  4 copy numbers (50, 500, 5,000 and 50,000 per reaction).
- Reference: here this entry departs from #36, because File 2 has no run to tie a template to its
  own control. The reference is the mean Ct, per copy number, of the assay's rows that the screen
  finds a perfect match for and whose marks show no change, of the same template type (DNA or RNA)
  where there is one. That gives 39 reference rows. Two assays have no such row, Japan_N and
  Japan_N2, and their PC rows are the reference instead (16 templates). Japan_N2's four PC rows
  score as perfect matches, but each marks a substitution against the wild type, so none counts as
  an unmarked perfect match. Two Yale 69/70 del DNA
  templates take the RNA wild type as reference, the only one that assay has.
- Why not "every row named PC": the 501Y-omi row named PC carries two forward and one reverse
  mismatch against the 501Y-omi primers. Its Ct values and mismatch counts are those of the row the
  paper's Table 2 calls the B.1.1.7 PC for that assay, and that table treats the Omicron template
  as the assay's perfect match. Japan_N's two PC rows carry one reverse
  mismatch against Japan_N's printed primer (see below).

What the reference choice costs is measured on the 101 templates whose Ct values equal a Knight
measurement. Labelled once with this entry's reference and once with Knight's own-study control,
they agree on 94 of 101. The 7 that differ are all China_N, each changed with Knight's control and
not changed with the mean of China_N's DNA PC rows. All 7 are among the false positives below.
With Knight's own-study label wherever the same measurement is in Knight's files, the
substitution-only rates become 39/45 (0.87) and 29/63 (0.46). So the pooled reference makes
AssayWatch look worse, not better, by those 7 templates in one assay.

72/161 (0.45) templates are changed under this label.

## Confusion tables

Substitution-only templates (n = 108):

| AssayWatch call | Changed | Not changed | Total |
|---|---|---|---|
| detect | 6 | 29 | 35 |
| reduced | 21 | 35 | 56 |
| fail | 11 | 6 | 17 |
| total | 38 | 70 | 108 |

- reduced, fail or no_amplicon as not detected: TP 32, FN 6, FP 41, TN 29; sensitivity 32/38,
  specificity 29/70.
- fail or no_amplicon as not detected: TP 11, FN 27, FP 6, TN 64; sensitivity 11/38, specificity
  64/70.

Templates with a deletion in a binding site (n = 53): with `reduced` as not detected every one is
called not detected, so sensitivity is 34/34 and specificity 0/19. With only `fail` and
`no_amplicon`, 30/34 and 9/19. The screen does not model indels (#36), so a deletion is either
found shifted and scored as mismatches or loses the site.

All 161 templates with a reference: 66/72 and 29/89 with `reduced` as not detected; 41/72 and 73/89
without.

## Other label rules, and Ct change against penalty

#36 also scored the substitution-only templates under other label rules and ranked total penalty
against the largest Ct change. The same, here (reduced, fail or no_amplicon as not detected):

| Label | Changed | Sensitivity | Specificity |
|---|---|---|---|
| two or more of four (the paper's rule) | 38 | 32/38 (0.84) | 29/70 (0.41) |
| 50 copies alone | 38 | 32/38 (0.84) | 29/70 (0.41) |
| 500 copies alone | 35 | 29/35 (0.83) | 29/73 (0.40) |
| 5,000 copies alone | 35 | 29/35 (0.83) | 29/73 (0.40) |
| 50,000 copies alone | 37 | 31/37 (0.84) | 29/71 (0.41) |
| threshold 5, two or more | 17 | 13/17 (0.76) | 31/91 (0.34) |

The rate barely moves with the copy number, and a stricter threshold lowers both. #36's two other
rules have no counterpart here, because File 2 has no blank Ct cells and no study column.

Spearman rho between total penalty and the largest Ct change, `no_amplicon` left out, is 0.495
over the 108 substitution-only templates with ND ranked highest (p = 5.3e-08), and 0.543 with the
10 ND templates left out (n = 98). Over all 161 templates with a reference it is 0.253 (n = 146)
and 0.398 (n = 121). Both substitution-only figures are lower than #36's; the data overlap too
much for the difference to mean much.

## What is new against Knight

- 30 templates Knight's files do not hold: 17 in China_N (RNA templates), 6 in Young-S, 3 in BVP
  501Y-omi, 2 in Japan_N, and one each in CDC_N2 and Japan_N2. Japan_N's two are in Knight under the
  same IDs (FN5357 and FN5358), but Knight marks a deleted forward base that File 2 does not, so the
  sites differ and they are counted as not held.
- On the 17 of those that are substitution-only: sensitivity 2/5 and specificity 3/12 with
  `reduced` as not detected; 1/5 and 10/12 without. Five changed templates are too few to read a
  rate from.
- 20 Knight templates measured again (no Knight measurement within 0.5): 18 CDC_N2 templates,
  each with one marked substitution, in the probe; one China_N; one Japan_N2. 1 is changed, 19
  not. AssayWatch calls 16 of the 19 unchanged ones `detect` and 3 `reduced`. The label here equals the label of every
  Knight measurement of the same template on 19 of 20. The exception is CDC_N2 C29197G: changed in
  Knight's run, not changed in this one. It is the template the Knight paper cites for identity
  mattering at one position (as read in the 2026-12-15 entry), so the second run weakens that single example.

## The errors, substitution-only, `reduced` counted as not detected

- 6 false negatives, all called `detect` at total penalty 1.0. In five the penalty is on the forward
  primer: BVP 501Y omi_ForMms and omi_ForMms_RNA (largest Ct change 11.74 and 11.03), BVP 501Y-omi
  omi_RevMms and PC (4.70 and 6.00), and Noblis.40 FN4752 (8.30). In Japan_N FN5357 it is on the
  reverse primer (7.30), and one of its reverse mismatches is also in Japan_N's PC rows, its
  reference. Each carries two or three mismatches in one primer, 8 to 16 bases from its
  3' end, that together cost 1.0. The 501Y-omi PC also has a G:T mispair 2 bases from the reverse
  primer's 3' end, which costs nothing because `scoring.mispair_penalty` prices G:T at zero (#36
  found the same for T:G). #36's four false negatives were single substitutions, so most of these
  are a second kind: several mismatches that each cost little.
- 41 false positives: 35 `reduced` and 6 `fail`. China_N holds 28 of them (22 `reduced`, 6 `fail`),
  where the forward primer carries mismatches at its 5' end that the bench tolerates. The paper
  makes the same point about China_N FN4754 in its text.

## File 1 settles #36's Japan_N reading

#36 read Japan_N's and Japan_N2's oligos from Knight's templates and pooled them as one design.
File 1 prints them with different reverse primers: Japan_N's is TGGCAGCTGTGTAGGTCAAC, Japan_N2's
TGGCACCTGTGTAGGTCAAC. #36's pooled reading equals Japan_N2's. Scoring Knight's templates of the two
assays with File 1's oligos changes the penalty of 2 of 16, both Japan_N (FN5357 0.5 to 1.0,
FN5358 3.5 to 4.0), and no call. #36 had already said the pooling touched only those two templates.
The wild-type template itself mismatches Japan_N's printed reverse primer at one base, so Japan_N's
PC rows are not perfect matches to it.

## The check of ten values

A second script, written apart from the first and sharing no code with it, opens `Table2.xlsx` as
the zip of XML it is (standard library only, no openpyxl), finds each cell by its address from the
header row, and compares ten cells of the per-template table, picked with a fixed seed, to the
source:

    python scripts/otwell_check_ten.py local/otwell2025-supplement/files/Table2.xlsx local/otwell2025-confusion/otwell2025-templates.tsv

It also checks that each picked row holds the same template ID in the sheet as in the table, which
it does in 10 of 10, and finds 10 of 10 values the same. All ten picks happened to be Ct cells.

## Weak points

- The reference is a mean over runs, not the template's own run. The 7 China_N label differences
  above are what that costs on the rows where both can be computed.
- The 0.5 tolerance that reads 10 templates as "the same run, rounded" is a judgement. Counted
  strictly, those 10 are re-measurements.
- Most of the data is #36's data. The 17 new substitution-only templates are too few to confirm or
  contradict #36.

## Sources

- Otwell T et al., "Reality check: testing the in silico predictions of false negative results due
  to mutations in SARS-CoV-2 PCR assays using templates with mismatches in vitro", Front Cell
  Infect Microbiol 2025,
  [doi:10.3389/fcimb.2025.1524025](https://doi.org/10.3389/fcimb.2025.1524025) (PMC12615454,
  CC BY 4.0), Supplementary Files 1 and 2, from
  `https://www.ebi.ac.uk/europepmc/webservices/rest/PMC12615454/supplementaryFiles`. The statement
  that the Knight 2025 models were trained on these data is from the paper's introduction, read
  in Europe PMC's full-text XML on 2026-12-31.
- Knight B et al., Sci Rep 2025,
  [doi:10.1038/s41598-025-98444-8](https://doi.org/10.1038/s41598-025-98444-8), Supplementary File 1,
  as used by #36.
