# 2026-12-15: AssayWatch scoring against the FDA-led mismatch papers (issue #32)

Journal entry, history not a plan. No change to scoring, registry or outputs.
The papers are FDA-led work with MRIGlobal and the DoD JPEO-CBRND, not CDC.
Sources: PubMed, full text via PMC. Knight B et al., Sci Rep 2025,
[doi:10.1038/s41598-025-98444-8](https://doi.org/10.1038/s41598-025-98444-8)
(PMID 40346302, PMC12064694). Otwell T et al., Front Cell Infect Microbiol 2025,
[doi:10.3389/fcimb.2025.1524025](https://doi.org/10.3389/fcimb.2025.1524025)
(PMID 41245249, PMC12615454).

Every statement about AssayWatch is read from `assaywatch/score.py` and `config.yaml`
at origin/main 295f148. Every statement about the papers is read from the PMC full text
(measured, 2026-12-15). Not read: the supplementary files, and Otwell's results tables
(only its abstract and discussion were read closely). Items that depend on them are marked.

## 1. What each paper's predictor takes and gives

**Knight 2025 (a trained classifier).**
- Data: 228 mutated synthetic DNA templates over 15 SARS-CoV-2 assays, 4 template
  concentrations (50 to 50,000 copies), 3 replicates, one universal protocol (TaqPath
  master mix, 55 C anneal/extend, 900 nM primers, 250 nM probe, Bio-Rad CFX96).
- Output: binary "Significantly Changed" label per template. Best threshold was
  delta Ct > 3 or no detection. delta Ct is mutant Ct minus wild-type Ct, per concentration.
  A template is Significantly Changed if more than one of the four concentrations is.
- Inputs: 13 features listed in Table 4 (the text also says 16): percent substitutions in
  first primer, second primer and probe; deletions in each; distance from the 3' end to the
  nearest mismatch, per primer; count of mismatches within 5 nt of the 3' end, per primer;
  difference between each oligo's Tm_GC (Biopython) and 55 C.
- Models: seven classifiers; random forest best. Tenfold CV: AUROC 0.93, sensitivity 85.5%,
  specificity 89.1% at the delta Ct > 3 threshold (abstract quotes 82% and 87%, averaged
  differently). Leave-one-assay-out CV: sensitivity 73.3%, specificity 72.4%. Per assay, leave-one-out
  results swing widely (CDC-N2 sensitivity 0.06 left out versus 0.76 when its own templates
  are in training).
- Top features: nearest-3'-mismatch distance and Tm change. Authors state the model is
  unlikely to generalise to primer/probe designs not in training, and that nucleotide
  identity at a position matters (same position, C29197G shifts Ct by more than 3 and
  C29197T by less than 1) and is not in their features.
- Probe handling: only percent substitution, deletions and Tm. No positional probe feature.

**Otwell 2025 (a wet-lab test of predictions, not a second predictor).**
- The in silico side is PSET (PCR Signature Erosion Tool), a percent-identity tool over
  primer, probe and amplicon. Otwell tested over 200 templates it, or the literature,
  flagged as likely false negatives.
- Outputs measured: PCR efficiency, y-intercept, Ct shift.
- Findings (abstract and discussion): most assays kept working despite mismatches. Some
  predicted failures were real, many were not, and some templates not flagged did
  fail or amplify late. deltaTm was a reliable correlate of performance. The authors say
  results are specific to a universal protocol, not clinical performance.
- Not read: per-assay tables. Todo 1 is complete for Knight and partial for Otwell.

## 2. AssayWatch's model, from the code

- Engine `budget` (default): sum penalties over forward, reverse and probe; call
  `detect` at total <= 1.0, `reduced` at <= 3.0, otherwise `fail`. Any mismatch at a
  primer's 3'-terminal base fails regardless of total (`terminal_mismatch_fails: true`).
  Engine `serial` (per-oligo ok/weak/blocked, combined as gates) exists, with
  uncalibrated thresholds.
- Primer position: 3.0 per mismatch in the last 5 nt, 1.0 for the next 5, 0.5 for the rest.
  Weights are described in config as "a plausible shape, not a measured one".
- Probe position: central third of the oligo costs `probe_center_penalty`, outer thirds
  `probe_outer_penalty`; a probe has no 3' rule and no terminal fail.
- Mismatch count: penalties add linearly. Adjacent mismatches are not penalised extra
  (stated in the `score_primer` docstring).
- Identity: `mispair_penalty` multiplies a 3'-window mismatch's penalty by the
  primer:template mispair. The table ships empty, so identity is not scored.
- Deletions and insertions: not modelled. `match.py` searches ungapped positions only and
  says a primer site with an indel "is not a working primer site" (read at its header),
  so an indel hides the site rather than scoring it.
- Degeneracy and ambiguity: never penalised. Ambiguous record bases are `unknown`.
- Temperature, concentrations, chemistry: `--thermo` computes a duplex deltaTm as an
  option; the default call does not use it. No term for protocol, master mix, MGB
  probes or anneal temperature.
- Output: a three-level call (detect, reduced, fail) plus `no_amplicon` and
  `indeterminate`, not a delta Ct.

## 3. Side by side

| Point | Knight 2025 | Otwell 2025 / PSET | AssayWatch |
|---|---|---|---|
| Output | Binary, delta Ct > 3 or no detection | Efficiency, Ct shift, read against PSET calls | detect / reduced / fail |
| Fitted to data | Yes, 228 templates | No (a test) | No, weights set by hand and by bench-panel checks |
| 3' proximity | Distance to nearest mismatch, count within 5 nt | Position noted as important | Three tiers (5, 5, rest), 3.0 / 1.0 / 0.5 |
| 3'-terminal | Not a rule; a feature | Not read | Hard fail |
| Mismatch count | Percent of oligo mismatched, count near 3' | Percent identity | Linear sum, no clustering term |
| Probe | Percent substitution, deletions, Tm | Included in identity | Central-third weight, no Tm in default |
| Indels | Deletions are features; non-SNP worse than SNP (mean delta Ct 4.4 vs 2.0 on primers) | Included | Not modelled; ungapped search only |
| Identity of the mispair | Absent, authors flag it as missing | Reported as important | Coded, table empty |
| Tm / thermodynamics | Tm_GC difference, top-3 feature | deltaTm reliable | Optional `--thermo`, off by default |
| Protocol dependence | Declared, one protocol | Declared | None modelled |
| Generalisation | Drops to 73% / 72% on unseen assays | Not claimed | Not tested outside bench panels |

Where they disagree on the same input:
- A single 3'-terminal mismatch of a near-neutral mispair (G:T, T:T): AssayWatch fails it
  (identity table empty, so the terminal rule fires). Knight's feature set cannot tell it
  from a lethal one either, but Otwell and Knight both report many mismatches tolerated.
- Mismatches spread one per oligo (for example one outer-probe and one 5' primer mismatch,
  total 1.5, `reduced`): `budget` sums across oligos, which the code itself calls wrong
  for serial gates.
- A probe-only SNP: Knight measured mean delta Ct 0.73 and 0/48 Probe-SNP templates above
  delta Ct 5 (1/48 above 3). a single probe mismatch costs 1.0 (outer) or 2.0 (central) in config, so a central
  one lands in `reduced`. Knight's measured probe SNPs rarely shift Ct by more than 3,
  so `reduced` is conservative there.
- A multi-nucleotide or deletion mutation: Knight finds these much worse; AssayWatch's
  model has no separate term.

## 4. Could the published model replace or calibrate AssayWatch's

Replace: no. It was trained on SARS-CoV-2 RNA virus assays at one protocol, loses
about 12 points of sensitivity and 17 of specificity on unseen assays, and the authors say it
probably does not transfer. AssayWatch targets bacterial and structural loci (SCCmec
junctions) that neither paper covers.

Calibrate against it: partly. The Knight data are the right shape to test AssayWatch's
position weights and the terminal rule, because they give measured delta Ct per mismatch set per
assay. The paper cites Supplementary File 1 (sequences, features, Ct values) and
Supplementary File 2 (CV numbers). I did not download them, so availability and licence
are unconfirmed beyond the paper naming them. Needed: the per-template sequences to run
`score.py` on each template with the bundled primer/probe sets, then compare the call to
the delta Ct > 3 label (a confusion table, and delta Ct against total penalty).

Caveat for that comparison: Knight's delta Ct threshold of 3 is a different question from
AssayWatch's "does the assay still detect the target in a real sample". One synthetic-template
protocol at 55 C with permissive reagents is more tolerant of mismatches than many
published assays.

## 5. Is the current scoring defensible

As a ranking of likely-risky mismatches, yes: the qualitative ordering (3' end worse than
5', non-SNP worse than SNP, primer worse than probe SNP) agrees with Knight's measured
means and with the Kwok and Stadhouders citations in the code. As a quantitative call, not
yet. The assumptions with no evidence behind them in the repo or in these papers:

1. The numeric weights 3.0 / 1.0 / 0.5 and the 5-nt window width (config says shape, not measurement).
2. `detect_max` 1.0 and `reduced_max` 3.0 as the boundaries of "detects" and "reduced".
3. A hard fail for any 3'-terminal mismatch regardless of identity (Otwell and Knight both
   show many mismatches are tolerated; identity is the missing piece).
4. Linear addition across forward, reverse and probe under `budget`.
5. Probe weights by thirds, with no length or MGB term.
6. No term for deletions or multi-nucleotide changes, which Knight finds worst.

None of these has been checked against measured Ct. The 2026-10-28 S7 result (journal
`2026-10-28-s7-mid-window-killed.md`) shows the bench panels cannot separate the mid-window
weight, so only an external Ct dataset like Knight's can.

## 6. Follow-ups (each its own ticket, unstarted)

- Obtain Knight Supplementary Files 1 and 2 and confirm they are downloadable and usable.
- Run score.py on the 228 templates and report a confusion table and delta Ct against
  penalty. Read-only, no scoring change.
- Decide whether indels in a binding site should be scored rather than hidden, given Knight's
  finding that non-SNP changes are the worst class (a design question, not a code change here).
- Read Otwell's results tables and extract per-template results for the same comparison.
