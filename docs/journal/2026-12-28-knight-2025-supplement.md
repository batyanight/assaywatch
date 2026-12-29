# Knight 2025's supplementary files: what they hold (#35)

2026-12-28. Follow-up to `2026-12-15-fda-mismatch-calibration-comparison.md`, section 6.

## Where they came from

Knight B et al., "Using machine learning models to predict the impact of template mismatches on polymerase chain
reaction assay performance", Sci Rep 2025, doi:10.1038/s41598-025-98444-8, PMC12064694. Europe PMC lists the article
as open access under CC BY.

The two files were saved by hand from the PMC article page, because automated fetches failed: Europe PMC's
supplementary-files bundle broke off at 81 KB and then returned an HTTP error, and PMC served a block page instead of
the files. They are kept outside git, in `local/knight2025-supplement/`:

| File | Size | SHA-256 (first 16) |
|---|---|---|
| `41598_2025_98444_MOESM1_ESM.xlsx` | 48,555 bytes | `f9f917c27c3a5462` |
| `41598_2025_98444_MOESM2_ESM.xlsx` | 13,432 bytes | `c6ee6434301bd9d3` |

## Supplementary File 1: templates and Ct values

Sheet "Template Details": 228 data rows, 16 assays, 221 distinct template IDs. One row per template, with columns:
Assay; Template ID; the template sequence, with `[]` around primer binding regions, `()` around the probe binding
region, substitutions in lower case and `-` for deletions; percent mismatch for primer 1, primer 2 and the probe;
number of deletions in each; length of each; nearest mismatch to the 3' end of each primer; mismatches or deletions
at the 3' end of each primer; melting temperature difference for each.

Sheet "Full Experiment Result": 266 data rows, 16 assays, 222 distinct template IDs. Columns: Study ID, Assay,
Template ID, and the average Ct at 50, 500, 5,000 and 50,000 copies per reaction. 60 Ct cells are not numbers (not
detected, or a similar mark).

## Supplementary File 2: classifier results

Four sheets of 8 rows each, one row per classifier: sensitivity and specificity under 10-fold, leave-one-out and
leave-one-assay-out cross-validation, and AUROC, for each of the three labels (Ct change over 1, 3 and 5, or not
detected), plus a sheet of AUROC by label.

## What this means for #36

The binding sites are marked inside each template sequence, so the primer and probe sequences of each assay can be
read from the templates, and the mismatches AssayWatch would score are the lower-case letters and dashes. Points to
settle when #36 starts:

- The paper describes 15 assay designs; the files name 16 assays. Which is the extra one, and whether it is a
  control, has to be read from the paper before any comparison.
- Template IDs: 228 rows but 221 distinct IDs in "Template Details", and 222 in the results sheet. Duplicates and the
  one unmatched ID need explaining before templates are joined to results.
- The label for #36 is "Ct change over 3, or not detected" (the issue's delta Ct > 3). The change is measured from
  each assay's perfect-match template; which template is the reference per assay has to be identified.
- 60 not-detected cells: they count as failures under that label.

Licence: CC BY allows reuse with attribution. The files stay out of git anyway, as the repository keeps no
third-party data files; anything derived and committed cites the paper.
