# AssayWatch report — 2026-11-01 (Unreviewed: literature-mined, not checked by a curator)

3 assays screened: 1 declining, 1 watch, 1 no recent data.

**In one line:** of 3 published assays re-checked against GenBank records deposited up to 2026-11-01, 1 appear to be detecting measurably less of their target than they once did, and 0 have never covered much of the taxon they are screened against. 1 are listed under Start here as worth looking at first.

**What cannot be said at all:** 1 of 3 screened assays carry no usable verdict -- 0 with too few recent records, 1 with nothing newly deposited, and 0 not scoreable at all. Sparsely sequenced targets are exactly the ones this tool is for, and they are the ones it can say least about.

**What this is not.** Every number here is a prediction from sequence alone: whether each oligo still matches what has been deposited, never whether the reaction still works at the bench. No assay was run in a laboratory. There is no thermodynamic model and no limit of detection, so this cannot tell a missed cycle-threshold cutoff from a faint band. A flag is a reason to pull an assay's records and look, never a result.

**The verdicts.** `declining` -- detection has fallen from a level that previously cleared the threshold. `low coverage` -- detection is below the threshold but was never measurably higher, usually an assay screened against more diversity than it was designed for. `watch` -- below the threshold, but the interval still reaches it, so there are too few records to be sure. `insufficient data` -- too few recent evaluable records to judge; never flagged. `no recent data` -- nothing new deposited in the window. `stable` -- no evidence of loss. `not scoreable` -- a registry problem, such as an unresolved product size, rather than anything about the assay.

Registry status: 2 active, 1 draft. `draft` is a maintainer sign-off, not a data check: 0 of the 1 drafts here already carry a verified DOI, a taxid and a design year with no open review question. What does vary between entries is oligo provenance, flagged in the note column of every row below.

**Duplication check:** 1 of 1 flagged assays still hold when duplicated records are discounted (each distinct binding-site footprint counted once, and the sample size cut to the number of footprints).

Taxonomy top-up: 2 of 2 taxids the tracked cache lacked were placed by the top-up.

Recent window: 24 months; earliest shown Nov 2024; threshold 90% detected; at least 15 recent evaluable records to flag. Deprecated assays are not screened.

## Start here (1)

Of 1 flagged assays, these are ordered by how much can be acted
on: a measured fall before a scope gap, entries whose oligo provenance is not in
doubt first, then the largest shortfall below the threshold on the most records.

| assay | status | detected (recent) | 95% CI | evaluable | baseline (n) |
|---|---|---|---|---|---|
| `Encephalitozoon_cuniculi_PTP_Xiao_2001` (Unreviewed: literature-mined, not checked by a curator) | declining | 20.0% | 10%-37% | 30 | 100% (20) |

`detected` means predicted to amplify (`detect` or `reduced`). The denominator is
evaluable records only: those where both primers landed in the right orientation and
size range. Records with no amplicon, or too many undetermined bases to judge, are
counted separately and excluded, so a bad sequencing year cannot look like drift.
Intervals are Wilson 95%, pooled and per lineage alike. A **pooled** flag needs the
upper bound of the recent interval to fall below the threshold. **Declining** means the
share has also fallen from the baseline (the interval for the change excludes zero):
that is drift. **Low coverage** means below threshold without a measurable fall: usually
an assay screened against more diversity than it was designed for.

A **lineage** can also flag an assay whose pooled share clears the threshold, and that
is the point of measuring per lineage: a pan-family assay can miss one clade entirely
while detecting most of what is deposited. Such a row is marked `pooled: <status>` and
its note names the lineage, its share and its own earlier share. The lineage rule is
not the pooled one: it is an exact binomial test against the threshold,
Holm-adjusted across that assay's lineages, so it is the looser of
the two and nothing controls error across assays. Read a lineage override as a reason to look at
that clade, not as a measurement of the assay.

## Declining (1)

| assay | entry | detected (recent) | 95% CI | evaluable | baseline (n) | degeneracy | duplication | note |
|---|---|---|---|---|---|---|---|---|
| `Encephalitozoon_cuniculi_PTP_Xiao_2001` | active | 20.0% | 10%-37% | 30 | 100% (20) | 1x negligible | holds | Unreviewed: literature-mined, not checked by a curator. detected share 20.0% (10%-37%) since Nov 2024, upper bound below the 90% threshold; change from baseline -90% to -56%. Entry flags: amplicon_multimodal, thin_evidence. |

## Watch (1)

| assay | entry | detected (recent) | 95% CI | evaluable | baseline (n) | degeneracy | duplication | note |
|---|---|---|---|---|---|---|---|---|
| `Aparavirus_apisacutum_capsid_Rossi_2024` | active | 85.0% | 64%-95% | 20 | 100% (18) | 4608x severe | - | Unreviewed: literature-mined, not checked by a curator. detected share 85.0% is below the 90% threshold, but its interval (64%-95%) still reaches it. |

## No Recent Data (1)

| assay | entry | detected (recent) | 95% CI | evaluable | baseline (n) | degeneracy | duplication | note |
|---|---|---|---|---|---|---|---|---|
| `Enterovirus_5UTR_VP4_VP2_Wray_2016_round1` | draft | - | - | 0 | 100% (3) | 16x moderate | - | Unreviewed: literature-mined, not checked by a curator. no evaluable records deposited since Nov 2024. Entry flags: orientation_inferred. |

## Detail for flagged assays

**Duplication check:** 1 of 1 flagged assays still hold when duplicated records are discounted (each distinct binding-site footprint counted once, and the sample size cut to the number of footprints).

### `Encephalitozoon_cuniculi_PTP_Xiao_2001`

Encephalitozoon cuniculi — polar tube protein (Xiao 2001)  
Designed 2001, doi:10.1128/JCM.39.6.2248-2253.2001  

| deposit year | detected | evaluable | share |
|---|---|---|---|
| 2018 | 20 | 20 | 100% |
| 2025 | 6 | 30 | 20% |

*trend over deposit year: not tested (fewer than 3 years with evaluable records, or no variation); by distinct footprint: not tested (fewer than 3 years with footprints, or no variation). Read the by-record figure as an upper bound on the evidence and the by-footprint figure as nearer a lower bound: duplicated deposits inflate the first, sequencing errors in a primer site inflate the second*

*hierarchical fit over 1 lineages: mu = 20.0%, lineages no more spread than binomial sampling predicts, so no shrinkage was applied and each posterior is the lineage alone*

**Per species** (product size names the species here, 275-373 bp, so the share above pools readouts that mean different things; Nov 2024 on, no assessability floor):

| species | product bp | detected | evaluable | share |
|---|---|---|---|---|
| unresolved (no taxid) | - | 6 | 30 | 20% |

**Duplication check:** 30 recent records share 30 distinct footprints (1.0 per footprint). Both reductions leave the flag in place: with only 30 independent observations (one per footprint) the interval around the 20% detected share is 10%-37%, and counting each footprint once, 6 of 30 footprints amplify (20%; interval 10%-37%); each is below the 90% threshold, and the fall from baseline (-90% to -56%) still excludes zero. So the flag does not rest on identical footprints deposited repeatedly.

**Denominator:** 50 of 50 screened records are evaluable (100.0%); 0 are not. Every share above is taken over the evaluable ones.

## Coverage gaps

These assays cannot be validated against sequence data because the sequence data
does not exist. For wildlife pathogens this is usually the finding, not a caveat.
An assay with no taxid was never searched: that is a registry gap, not a data gap.

| assay | taxon | taxid | evaluable | screened |
|---|---|---|---|---|
| `Enterovirus_5UTR_VP4_VP2_Wray_2016_round1` | Enterovirus | 12059 | 3 | 5 |
