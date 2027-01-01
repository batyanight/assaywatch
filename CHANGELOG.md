# Changelog

What changed between releases, and what each release's output is worth.
`ROADMAP.md`'s `# Done` section is organised by phase rather than by version and
is the fuller history; this file is the short version a reader needs before
citing a release. `docs/state-of-the-project.md` is the companion page on what
the output is worth.

Dates are the release date. Figures carry the date of the run that produced them,
because none of them can be recomputed without the archives.

## Unreleased

- **The pipeline tops the taxonomy cache up itself, and the report and the weekly log say how much (#101, spec #94).** A local Snakefile rule `taxonomy_topup` runs after `retrieve` and writes the run record `results/DATE/taxonomy-topup.json` (`run_date`, `cache`, `topup`, `asked`, `placed`, `merged`, `deleted`). `site_drift`, `figures`, `composition`, `report` and `lineage_analysis` take it as an input, so none can assess before the top-up; `site_drift` and `lineage_analysis` also declare the cache, which they lacked. `report.md` and `report.html` each gain one line, "Taxonomy top-up: N of M taxids the tracked cache lacked were placed by the top-up", read from the record (no line when the run has none). `N` counts every taxid the cache lacked from the archives and the registry, not only called ones. `scripts/weekly_run.sh` prints the top-up's size after the run (`scripts/topup_line.py`). The record's `run_date` is now the date of the folder it is written into, where before it was the clock's. The four golden report fixtures gain that one line. No new config key.

- **`assaywatch taxonomy-topup` places the taxids the tracked taxonomy cache lacks (#100, spec #94).** It asks NCBI only for the retrieved-archive and registry taxids the cache cannot place and writes them to `<retrieved>/.taxonomy.topup.json.gz` (gitignored run state; the cache's keys plus `base`, the cache's path and SHA-1), and with `--record` a run record. A taxid NCBI answers under a new current id is recorded as a merge (the reading #90 gave the builder); one NCBI has no record of goes under `missing` and stays named as such by the stop message. `--dry-run` lists the taxids and asks nothing; exit 1 is NCBI unreachable. `load_taxonomy(path, topup)` and `taxonomy_from_config(cfg, retrieved)` read the top-up, which fills gaps only: a node the cache holds keeps the cache's placement. Every assessing stage now passes its retrieved directory, so a stage that stopped on an unplaced taxid runs once the top-up has placed it. The Snakefile rule and the report line are #101.

- **Every other stage that assesses a status stops on an unplaced taxid the way `assaywatch report` does: exit 3 and a message naming the stage (#99, spec #94).** The stages are `composition`, `sitedrift`, `figures`, `scope-check` (with `--calls`), `lineage-report`, and the scripts `retrospective.py` and `lineage_override_audit.py`. Before, `composition`, `sitedrift`, `figures` and `scope-check` reached the check through the report's code and ended in a traceback with exit 1, and `lineage-report`, `retrospective.py` and `lineage_override_audit.py` did not check, so a taxid the tree could not place was matched only as itself with nothing said. With every called taxid placed the output is unchanged.

- **`assaywatch report` stops with exit 3 before assessing any status when a called taxid is not in the taxonomy cache (#98, spec #94).** The message names each unplaced taxid with its call-row count (20 at most, then "and N more"), lists taxids NCBI has no record of apart, and names the `taxonomy-topup` command. Before, such a taxid was matched only as itself and a status could move with a standard-error warning to say so (#76). The warning and `Taxonomy.unknown` are gone. With every called taxid placed the report is byte-identical. `taxonomy-topup` itself is #100 and not yet built.

- **`scripts/build_taxonomy_cache.py` now records a merge for a requested taxid that NCBI
  returns under a new taxid (#90).** Before, such an id counted as resolved but got no
  parent link and no merge, so `Taxonomy.canonical` returned it unchanged. The committed
  `docs/taxonomy-cache.json.gz` is not rebuilt and still holds `merged: {}`. No result is
  affected: in the 2026-12-31 build (#88) every one of the 130,474 taxids on the
  2026-11-10 run's called records has a parent link.

- **The taxonomy cache is rebuilt from NCBI as of 2026-12-31, so a run on the taxids
  backfilled on 2026-12-29 reads `Escherichia_coli_malB_Candrian_1991` as `declining`, the
  status the 2026-11-10 run published.** The cache of 2026-11-06 did not hold 283 of the
  130,474 taxids on called records, and the 269 of them below species rank were not rolled up
  to their species. With the backfilled taxids and that cache, the 2026-11-10 calls read
  `low coverage` for that entry. With the rebuilt cache they read `declining`, now through the
  lineage Escherichia coli (562) where the published run had an `unresolved` lineage. No other
  status differs on those calls. Without a status change, seven records of three species under
  unclassified Rhabdoviridae that the old cache lacked come into scope for both
  `Rhabdoviridae_L_Bourhy_2005` rounds (out of scope 697 to 690), and 8 records join the
  Salmonella enterica row of `Salmonella_enterica_invA_Rahn_1992`. The rebuild also brings two
  NCBI reclassifications (taxids 1027468 and 877883), neither on an evaluable record. The
  figures come from a read-only run on the 2026-11-10 calls, recorded on #76. Its scripts are
  not in the repository.

- **The development-set figure for the 2026-10-31 run is now 7 of 11 documented failures
  caught (was 6 of 11), and 7 of the 8 it judged (was 6 of 8).** The run's calls did not
  change. On 2026-11-01 the scope of `Haemosporida_cytb_Hellgren_2004_HaemNFI` gained taxid
  31272 (`Plasmodium sp.`, which NCBI files under no subgenus and which holds many avian
  lineages), and `scripts/retrospective.py` applies scope over stored calls, so that entry's
  case as of 2016-12-31 now reads `low coverage` on the 2026-10-31 calls where v0.1.0 read
  `stable`. With taxid 31272 taken out of the scope, the same command prints 6/11 again.
  The 2026-11-02 rename then lost the catch of influenza A M1 (Spackman 2002), because the
  script's registry rules no longer reached rows under the old id, so the tree printed 6/11
  and a precision of 3/9 until #75 restored it. Precision of `declining` (4/10) and false
  alarms (4/32) are the same as in v0.1.0. The scope change came after the v0.1.0 run, so
  the v0.1.0 entry below keeps the 6/11 that run printed.

## v0.3.0 — 2026-11-11

Archived at Zenodo: [10.5281/zenodo.24143615](https://doi.org/10.5281/zenodo.24143615)
(this version), under the same concept DOI as v0.1.0 and v0.2.0. The run these figures come
from is `results/2026-11-10/`, committed as the site's data.

- **A case row's `scope_taxid` had never been honoured, and now is.** The column says which
  lineage a validation paper actually tested, so a pan-family assay is scored on the clade
  its paper reported rather than on every deposit for the family. It matched on a lineage
  taxid that was only ever parsed from one of two label forms, and the relabelling step runs
  first, so the field was empty in every run and every scoped row fell back silently to the
  pooled status. Fixed at the root, and a scope naming a rank above the one records are filed
  at is now summed over its clade. **No tier-2 figure moves**: the four rows that now score on
  a named clade all agree with the pooled verdict.
- **Ten stored amplicon sizes corrected against the records**, by one rule: the measured mode
  where one dominates, the measured median where none does, the flag saying whether the cited
  paper publishes a size at all, and no value moved unless the new window still admits every
  product measured. Six of the papers publish no size for the pair in question. One
  consequence: Bourhy round 2 drops three products of 7,165, all already `fail`.
- **Three curator notes corrected against their papers.** Lozano's list of "amplified" viruses
  was the alignment set, not the panel; Li 2010's Table 1 does place Leporipoxvirus as low-GC,
  which the note denied. `Plasmodium_18S_Li_1995` is read and is not a nest.
- **Assay pages reordered**, and the verdict is one line of the metadata table carrying its
  status chip, said once instead of twice. The mismatch section opens on its chart with the
  explanation underneath. The composition panel moves to the foot.
- **46 assay pages say what the assay is**, from the papers reread for this release, and three
  say what the verdict cannot: the two *E. coli* plasmid-borne targets whose recent evaluable
  records are almost nil for reasons of deposition, and G2R WA_F, which is meant to miss
  clade I.
- **The composition stage makes no network call while a run is in flight.** Its GenBank
  REFERENCE lookups now come from a cache warmed beforehand, and whatever the cache lacks is
  written out so a dropped study clause is visible rather than silent.
- **The placeholder count goes nineteen to twenty-seven.** The eight new numbers decide what a
  page says about a deposit year, not what a verdict is; they are declared because the standard
  is about a number set by eye, not about where it lands.
- The Zimmermann round 2 corrected primer and the Francisella tul4 FT443 probe are scored for
  the first time. Expected status moves from the fixes alone: the two *V. coralliilyticus* vcpA
  assays and `Orthobunyavirus_S_Briese_2007_BUNS_5_U_6` read `insufficient data`.
- **The run of 2026-11-10, counted as `report.md` counts: 92 stable, 31 declining, 21 low coverage,
  32 insufficient data, 15 no recent data, 6 watch**, against 95 / 34 / 26 / 26 / 16 / 5 on
  2026-11-01. The site's home page counts the same run over `run.json`, where withheld entries are
  a row of their own, and reads 70 / 41 / 27 / 36 / 17 / 6 with 18 withheld. Ten assays moved,
  every one attributed in `docs/journal/2026-11-11-frozen-run-check.md`: seven from the fixes
  above, two from a scope broadened on rereading, and one from new data.
- **The one from new data is a catch.** `Morbillivirus_P_Barrett_1993_Grosh_F` reads
  `declining` because the *Morbillivirus caprinae* (PPRV) lineage fell to 55.6% detected in the
  recent window: 43 genomes from the 2024-2025 European PPRV incursion, deposited 2026-10-31 as
  one batch (PZ271096-PZ271138), all carry the same six forward-primer mismatches and none is
  detected. The pooled share is still 96.8%. Nothing on the entry changed that could screen
  differently; the previous run had the same 235 detections.

- Assay pages open on the primer graph, then the line graph, then the bar graph. Assembly records now
  reach the lineage groups, and a species is no longer split across names by the strains in its titles.
  Fixes from the security and code reviews. No status moved.
- Every assay page shows what was deposited by lineage, with a same-mix line on the detection
  chart and the change split into mix and detection within. Report-only: no status moves. These
  are sequence groups at a fixed cut, and in 17 of 199 assays the largest holds several species,
  which the page says (2026-11-01 run).
- 21 scopes broadened on rereading their papers, 2 more by a host-checked list of 1,269 bird
  lineages, and 3 Uccellini entries narrowed to the one virus they were written for, moving 2 from
  `low coverage` to `insufficient data`. No other status moved.
- Withheld pages show the mismatch map unless the oligo is in doubt or the readout isn't an amplicon.
  Scope sections say what an assay is meant to detect, what it is scored against and where it was
  retrieved from; 66 entries carry the paper's claim.
- Four entries moved to `pending/` because one of their primers is printed in no
  paper: `Sarcocystis_18S_5_8S_Kutkiene_2010_ShortITS1R`, the two
  `Mycoplasma_16S23S_ITS_Rebelo_2011_16_23_*` pairs, and
  `Mycoplasma_16S_vanKuppeveld_1992`. 216 assays are live.
- Assay pages show the measured size range, and the size by species, where the
  product length varies, instead of a dash.

## v0.2.0 — 2026-11-02

Archived at Zenodo: [10.5281/zenodo.23891547](https://doi.org/10.5281/zenodo.23891547)
(this version), under the same concept DOI as v0.1.0.

- **Assay ids, names and genes rebuilt on one scheme**,
  `<Taxon>_<gene>_<FirstAuthor>_<Year>[_qualifier][_roundN]`, from each entry's
  own taxon, gene and citation. Every id changed, and with it every site URL. Four
  ids that named an author other than the cited paper's are corrected. Gene
  fields name the locus only, in American spelling. See
  `docs/journal/2026-11-02-one-id-scheme.md`.
- **Gene corrected** on the three Hellgren et al. 2004 entries: cytochrome b,
  as the paper states, not cytochrome c.
- `citation.as_written` removed from the schema; `citation.reference` is the
  citation.
- The validator refuses an entry whose text names a source list.
- **Protocol pages** measure each round on the protocol's own records, scope and
  recent window, so a round's figure and the protocol's are directly comparable.
  This showed the Messmer genus round 1 detecting 0 of 39 recent *C. trachomatis*
  records (open in `ROADMAP.md`).
- The `cross_reactive` flag is no longer printed on the site.
- The repository history restarts at one commit; `docs/journal/` is the record.

**What the output is worth.** No scoring rule, threshold or verdict changed. The
2026-11-01 run, remapped to the new ids, gives the same statuses as before the
rename; `docs/example-run-2026-11-01/` is that run.

## v0.1.0 — 2026-10-31

Archived at Zenodo: [10.5281/zenodo.23841794](https://doi.org/10.5281/zenodo.23841794)
(this version) under the concept DOI
[10.5281/zenodo.23841793](https://doi.org/10.5281/zenodo.23841793), which always
resolves to the newest release and is what `CITATION.cff` carries.

The first release. Nothing was tagged before it, so everything here is "new" in
the sense that nothing was ever published; what follows is what the artifact is
rather than what changed.

**What it is.** A version-controlled registry of 218 published PCR and qPCR
pathogen assays, a screening engine that predicts detection per (assay, GenBank
record), and a pipeline that reports predicted detection indexed by year of
deposit so that decay reads as a trend. The registry and that time axis are the
contribution; the engine is the means.

**What its output is worth.** A status is worth reading, not quoting. `declining`
means "worth looking at", not "this assay has failed". Nineteen thresholds decide
every verdict and all but one were set by eye; the exception, `drift.min_decline`
0.05, has independent regulatory precedent. See `docs/state-of-the-project.md`.

**The premise has one confirming case.** On 2026-10-30 the tool caught its first
documented failure through the drift flag itself rather than through `low
coverage`: the influenza A M1 assay of Ward 2004 reads `declining` as of
2013-09-06, agreeing with Yang 2014, while the degenerate redesign Yang built to
fix it reads `stable` on the same records. The two entries differ in nothing but
their oligos, which is what makes the row worth more than the verdict.

**Validation, stated plainly.** Against the 50-case development set on the
2026-10-31 release run: documented failures caught **6/11**, precision of
`declining` **4/10 = 40% (95% CrI 15%-70%)**, false alarms 4/32. Of the 11
documented failures 10 are coverage gaps and one is drift, and that one is caught.
All three held-out sets are spent and all three are worse than the development
set: set 1 caught 3/9 with 0 false alarms in 17, set 2 caught 2/3 but put 4 of 10
working assays in `declining`, set 3 caught 1 of its 2 drift rows. Three held-out sets have been read and spent.
Held-out set 2 put five of ten working assays in `declining`, four of them
pan-family consensus nests — a mismatch between what their papers claim and what
the status measures, not only a scoring error.

**Known limitations** are in `ROADMAP.md` and summarised in the state-of-the-project
page. The one most likely to be challenged: the denominator is drift-correlated,
65.7% of 2.72M rows never reach the statistics, and that bias may not be fixable
without a different estimand.

**One defect found while preparing this release, worth naming because it was
live.** NCBI has stopped assigning influenza subtype taxids to new deposits, so
four entries whose retrieval query named those taxids had archives that ended
years earlier — H5's newest deposit was 2021, H7's was 2020. Neither assay could
show recent drift by construction. No wrong verdict was published: both committed
example runs report these assays as "no evaluable records deposited since Oct
2021", so the tool declined to judge them and named the cutoff. The defect is that
the message reads as a fact about the taxon when it was a fact about the query, so
four live assays sat unjudgeable while the report looked correct. Fixed: those
entries now share a broad hemagglutinin
query and restrict their own population by the subtype stated in each record's
description (`target.title_requires`).

**Reproducibility.** `examples/` screens one assay offline in under a second and
documents its expected output verbatim; that is the one result a stranger can
reproduce from a clone. The GenBank archives are about 9 GB and are not
recoverable on request, because retrieval is incremental on modification date, so
they are not distributed. Two committed example runs under `docs/` are outputs for
reading, not inputs for regenerating.

**History.** This repository begins at a single commit. It was recreated from a clean
tree on 2026-10-31, before this release, because the development history contained an
institutional name that should not be in a published artifact; the tree had been clean
of it since 2026-10-23. The history is retained privately. `docs/ai-involvement.md`
carries the co-authorship figures read from it, and
`docs/journal/2026-10-31-repository-recreated.md` records what was measured and kept.

**The release run.** The 2026-10-31 run is the one this release describes (its
committed copy is in the Zenodo archive; the repository now carries the 2026-11-01
run as `docs/example-run-2026-11-01/`), and it is also the confirming rescreen `scoring.mispair_window: 10`
(S7b) owed: because `scoring` is in the screen hash, all 580-odd archives
rescreened. Against the previous run 11 assays changed status, every one of them
an improvement or an unblocking: `stable` 60 -> 72, `watch` 8 -> 5, `low coverage`
34 -> 31, `no recent data` 20 -> 18, `declining` unchanged at 42. S7b's one
pre-registered prediction landed — `Monkeypox_virus_G2R_Li_2010_G2R_G_F`,
held-out set 2's single false alarm, moved `declining -> stable`. The two
Tsukamoto influenza assays moved off `no recent data` for the first time, to
`stable` (H5) and `declining` (H7).

**Licensing.** Code MIT (`LICENSE`); the registry and the derived tables CC BY 4.0
(`LICENSE-registry`).
