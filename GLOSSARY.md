# Glossary

The project's own vocabulary. Use these words, exactly, in function and variable names,
comments, commit messages and conversation. Definitions are taken from `config.yaml`,
`assaywatch/schema.py` and module docstrings; the location is given where the repo defines
the term precisely. PCR basics are not defined here. Add a term here before inventing a new
word for a concept.

## Registry and assays

**assay** — one registry entry: one published primer set (plus optional probe) with its target, chemistry and citation, stored as one YAML in `registry/` (`schema.py` `Assay`).

**oligo** — any single oligonucleotide of an assay: forward primer, reverse primer, probe or an alternate (`schema.py` `Oligo`).

**primer** — a forward or reverse oligo; scored by its distance from the 3' end.

**probe** — the internal oligo of a `hydrolysis_probe`, `mgb` or `lna` assay; absent in `conventional`, `sybr` and `rpa` assays, so 156 of 216 entries have none (`assaywatch validate registry` prints the split; `config.yaml scoring:` for how a probe is scored).

**chemistry** — the assay's detection format, one of `conventional`, `sybr`, `hydrolysis_probe`, `mgb`, `lna`, `rpa`; scoring overrides are keyed on it (`schema.py` `Chemistry`, `config.yaml scoring: by_chemistry`).

**amplicon** — the product between the facing forward and reverse sites in a record.

**amplicon_bp** — the amplicon length in bp, measured from where the primers sit on real GenBank records, never copied from the paper (`CLAUDE.md` "Measure, never quote").

**amplicon_bp_range** — `[min, max]` declared for an assay whose product length genuinely varies by species; mutually exclusive with `amplicon_bp` (`schema.py`).

**species_sizes** — measured product length per species, only valid alongside `amplicon_bp_range` (`schema.py` `SpeciesSize`).

**amplicon_disagrees_with_paper** — review flag: the measured amplicon length differs from the published one, and the registry keeps the measured value (`CLAUDE.md`, `review.py`).

**target** — what the assay is for: `taxid`, `taxon_name`, `gene`, `genome_type`, optional `query` (`schema.py` `Target`).

**gene name** — `target.gene`: `symbol (product)`, or a bare name where there is no separate symbol, each virus keeping its own true symbol (influenza NP, paramyxovirus N). Coordinates, accessions and ortholog lists go in `notes_curator`, unless a position is the locus's only identity.

**scope_taxids** — taxa the assay is meant to detect; a record counts toward the drift denominator when its taxid or any ancestor is listed (`schema.py` `Target`, `config.yaml drift: scope_taxonomy`).

**exclusivity** — a published claim that the assay does not amplify certain off-target taxa; those taxa are listed in `target.exclusivity_taxids`, retrieved on purpose, and reported as predicted cross-reactivity, never scored (`schema.py` `Target`).

**citation** — the paper an entry rests on (`schema.py` `Citation`); every live entry cites its own paper.

**doi_verified** — `true` only after `scripts/resolve_citations.py` and `scripts/check_citations.py` have confirmed the DOI against Crossref; a DOI is always entered as `false` first (`CLAUDE.md`).

**status (active, draft, deprecated)** — registry lifecycle; only a maintainer sets `active`, and an entry in `registry/` must also carry `doi_verified: true` (`schema.py` `Status`).

**pending entry** — an assay YAML waiting for a verified DOI; it sits in `pending/`, is never screened, and is checked with `python -m assaywatch.validate pending --pending` (`CLAUDE.md`).

**literature_mined** — open review flag on a draft entry written by `assaywatch import-tier` from a LitWatch tier export: a script read the oligos and size from a paper's text and a person has not yet checked them against its table. Open, so it keeps the entry out of `registry/`, but it does not withhold a status: an unreviewed-tier report scores the entry and labels its row (`report._SCORED_THOUGH_OPEN`; Batya, 2026-12-28, #41) (`review.py`, `import_tier.py`).

**earlier paper** — the paper a set's oligos were taken from when the designer paper did not design them (LitWatch's term). `assaywatch import-tier` reads four optional tier-export columns: `reviewed_designed_here` (`yes`, `no`, `unclear` or blank; `no` writes `citation.oligos_designed_here: false` and `citation.design_year: null`, every other value leaves both as they were), `earlier_doi`, `earlier_doi_trace` and `earlier_by`. The DOIs go into the `literature_mined` flag's note, labelled review, trace or hand file. `citation.doi` stays the designer's DOI (`import_tier.py`).

**review flag (needs_review)** — a controlled-vocabulary tag on an entry that can be filtered on, e.g. `oligos_read_from_figure`, `not_screenable`, `thin_evidence`; the specifics of one case go in prose, not the flag (`review.py`).

**nested protocol** — a nested or semi-nested protocol, stored as one entry per round, each screened as an independent assay and then cross-warned (`nested.py`).

**conditions** — the thermal and reagent protocol exactly as the paper prints it (annealing temperature, salts, oligo concentrations, `master_mix`); nothing in it is screened (`schema.py` `Conditions`).

**master mix** — the commercial reaction mix named in the paper, stored as the free-text `Conditions.master_mix` field; keep the term, it is the reagent's name.

**performance** — what the paper measured (LOD, efficiency, R squared, dynamic range); reported, not scored (`schema.py` `Performance`).

**panel** — one inclusivity or exclusivity validation panel the paper ran, as counts `n_tested` and `n_detected` (`schema.py` `Panel`).

**use_context** — free-text list of the settings an assay is used in; the intended use that the `drift.detect_fraction_threshold` comment says the right threshold depends on.

## Screening and scoring

**screen** — match every oligo of an assay against every record of an archive and write one call per (assay, record) (`screen.py`).

**call** — the per-record outcome of a screen for one assay, one of `detect`, `reduced`, `fail`, `indeterminate`, `no_amplicon` (`score.py` `Call`).

**detect** — a call: the summed penalty is at most `scoring.detect_max` (`config.yaml scoring:`).

**reduced** — a call: amplifies but with penalty above `detect_max` and at most `reduced_max`; drift counts it as detected unless the assay's chemistry is in `drift.reduced_not_detected_for` (`config.yaml`).

**fail** — a call: both primers land but the penalty exceeds `reduced_max`, or a terminal mismatch fails it (`terminal_mismatch_fails`).

**no_amplicon** — a call: no facing primer pair in the right orientation within the amplicon size range; kept out of the drift fraction (`drift.py`, `score.py`).

**indeterminate** — a call: too many undetermined record bases (ambiguity codes, N) under an oligo to score; kept out of the drift fraction (`score.py`).

**detection** — the predicted outcome that a record would amplify, i.e. a `detect` or (unless excluded) `reduced` call; drift's numerator is the detected share.

**not detected** — a `reduced` call counted as not detected for the chemistries in `drift.reduced_not_detected_for` (currently `hydrolysis_probe`, `mgb`), where a reduced probe call stops counting as a find (`config.yaml drift:`).

**evaluable record** — a record with a `detect`, `reduced` or `fail` call; the only records in the drift denominator (`drift.py`).

**exclusion** — the reason a record yielded no amplicon: `no_site`, `truncated`, `diverged`, `no_pair`, or `chance_only` (`score.py classify_exclusion`).

**site** — a position in a record where an oligo binds with at most `max_mismatches_searched` mismatches, found on both strands (`match.py`).

**penalty** — the position-weighted mismatch cost of one oligo; forward, reverse and probe penalties are summed into one budget under the shipped `engine: budget` (`config.yaml scoring:`).

**3' window** — the last `primer_3prime_window` (5) nt at a primer's 3' end, penalized by `primer_3prime_penalty` per mismatch (`config.yaml scoring:`).

**mid window** — positions 6 to 10 from the 3' end, penalized by `primer_mid_penalty` per mismatch (`config.yaml scoring:`).

**5' region** — the rest of a primer, penalized by `primer_5prime_penalty` (`config.yaml scoring:`).

**terminal mismatch** — a mismatch at the 3'-most base of a primer; with `terminal_mismatch_fails: true` it makes the call `fail` regardless of identity (`config.yaml scoring:`).

**mispair** — the identity of a mismatch (template base : primer base, e.g. `G:T`), as opposed to its position; `mispair_penalty` overrides the cost of named mispairs such as G:T wobble (`config.yaml scoring:`, `score.py`).

**mispair window** — how many bases from the 3' end `mispair_penalty` applies; null means `primer_3prime_window` (`scoring.mispair_window`).

**engine (budget, serial)** — how oligo penalties combine: `budget` sums them against `detect_max`/`reduced_max`; `serial` judges each oligo alone and the worst decides (`scoring.engine`).

**degeneracy** — the pool size of a degenerate oligo (product of its ambiguity-code multiplicities); reported with `tiers` negligible, moderate, high, never penalized (`degeneracy.py`, `config.yaml degeneracy:`).

**report tier** — `tier: registry | unreviewed` in `config.yaml`: which kind of registry a run screens. With `unreviewed`, the title and every status in the report and the site-drift output, and the title of each figure, read "Unreviewed: literature-mined, not checked by a curator" (`scripts/weekly_run.sh --tier`). Not the degeneracy tier, which grades an oligo's pool size (`degeneracy.tiers`), and not tier-2 validation.

**degenerate base** — an IUPAC ambiguity code written in an oligo, synthesised as a mixture; inosine is kept in `seq_as_written` (`iupac.py`, `schema.py`).

**ambiguous (record base)** — a record position whose true base is undetermined; reported separately and never scored as a mismatch (`match.py`).

**chance pair** — a forward and reverse site that face each other in amplicon range by chance in a long record, with nothing to do with the target (`chance.py`).

**E-value (site, pair)** — expected number of such sites or pairs by chance in a record of that length and composition; `max_site_evalue` and `max_pair_evalue` set the credibility cut (`chance.py`, `config.yaml scoring:`).

**locus identity** — whether an amplicon's interior resembles the interiors of the amplicons the assay actually works on, the chemistry-independent form of the probe-site test; shipped off (`locus_identity_min: null`) (`locus_identity.py`, `config.yaml scoring:`).

**thermo** — optional nearest-neighbor duplex Tm and delta Tm columns per oligo; shown, never scored, shipped `thermo: false` (`thermo.py`, `config.yaml`).

**footprint** — one record's mismatch pattern for an assay (positions from the 3' end and ambiguity counts per oligo), interned to a single string; millions of records share a few thousand footprints (`drift.py FOOTPRINT_COLUMNS`, `calls.py`).

**strategy** — a pre-registered candidate scoring change, one YAML in `strategies/` overriding `config.yaml` values and carrying its own kill criterion, replayed against frozen sets.

**S-ladder (S0, S3b, S7, ...)** — the numbered ladder of candidate scoring strategies; `S0` is the shipped rule, names are reserved in `docs/journal/2026-10-24-scoring-strategy-test-plan.md` (S5 is C2, the gated Bayesian per-record model) (`ROADMAP.md`).

## Drift and verdicts

**drift** — a fall over time in the share of GenBank records for a taxon in which an assay's oligos still match; not the same as loss of infections detected (`config.yaml` "WHAT DRIFT IS AND IS NOT").

**base rate** — the share of a validation set's documented cases (`fails` plus `works`; `partial` cases are neither) that were real failures, counting `fails` cases the tool declined to judge. A `declining` flag carries information only if its precision interval's lower bound exceeds it (`scripts/retrospective.py`, `ROADMAP.md` decision 1).

**baseline** — the pooled earlier records an assay's recent window is contrasted with (`drift.py`).

**deposit date** — the day a record first appeared in GenBank (`created` in the metadata; esummary `CreateDate`, or an assembly's `release_date`); the clock every verdict, window and trend runs on (`calls.read_dates`).

**collection date** — the day the isolate behind a record was collected, as BioSample gives it (a full date, a year-month, a bare year, a range or "missing"); carried for assembly records only, in the `collected` metadata column and, for older archives, in the title (`assemblies.py`, `metadata.collection_year`).

**collection-year lens** — the report section that re-dates each record by its collection YEAR and recomputes the recent share beside the deposit-clock one; a lens on sequencing backlog that moves no status (`report.collection_lens_rows`; decided 2026-10-30, `docs/journal/2026-10-30-design-grilled.md` Q1-Q3). Assembly records only until `report.collection_sidecar` names the file `scripts/backfill_collection_dates.py` fetched; then every record.

**recent window** — the latest `recent_window_months` (24) of deposit dates, widened a year at a time up to `max_window_months` (60) when records are scarce (`config.yaml drift:`).

**status** — the per-assay drift verdict: `stable`, `watch`, `declining`, `low coverage`, `insufficient data` (`drift.py`, `README.md` "The drift call").

**declining** — status: recent share is below `detect_fraction_threshold`, the fall is at least `min_decline` with a Newcombe interval wholly below zero, and the assay cleared the threshold in some earlier year (`drift.require_working_baseline`) (`README.md`, `config.yaml drift:`).

**low coverage** — status: below threshold but not measurably lower than before, or never working; an assay used beyond its design, or one that was always poor (`README.md`).

**watch** — status: below threshold with an interval that still covers it (`README.md`).

**insufficient data** — status: fewer than `min_records_for_drift` evaluable records; reported, never flagged (`config.yaml drift:`).

**flag** — in drift, an assay whose recent upper Wilson bound falls below the threshold (`flag_rule: wilson`) or whose posterior probability of being below it exceeds `flag_posterior_credibility` (`posterior`). Not a review flag.

**detect_fraction_threshold** — share below which an assay is called failing, 0.90; a judgement about tolerable surveillance loss (`config.yaml drift:`).

**lineage** — a group of records of one assay's target defined by NCBI taxid (grouped at `group_at_rank: species`), so a miss on one clade is not averaged away (`lineage.py`, `config.yaml lineage:`).

**sublineage** — a finer split within one taxid, resolved from titles or by sequence-homology clustering (`cluster`, Mode C) where the taxid carries no label (`subcluster.py`, `clustermaps.py`, `config.yaml lineage: sublineage`).

**lineage-conditional verdict** — the assay-level verdict overridden when any one lineage is significantly below threshold after Holm correction (`lineage.multiple_testing`), so the worst lineage drives the call (`lineage.py`, `config.yaml lineage:`).

**site drift** — which oligo positions are failing and in which footprint groups of accessions, for assays the main report calls declining (`sitedrift.py`).

**trend** — a Cochran-Armitage test for a monotone slide in the detected share by deposit year, reported beside the verdict, never folded into it (`trend.py`, `config.yaml drift: trend_min_years`). Printed twice since 2026-10-30: by record (an upper bound on the evidence, since duplicated deposits count as independent) and **by footprint** (each distinct footprint counted once per year; nearer a lower bound, since a sequencing error in a primer site mints a footprint). When they disagree on direction the report says so.

**hierarchical layer (C1)** — Beta-binomial partial pooling of an assay's lineages; reported, never a verdict unless `verdict_from: posterior` (`hierarchical.py`).

**Wilson / Newcombe interval** — Wilson score interval for a proportion; Newcombe hybrid-score interval for a difference of two, built from the two Wilson intervals (`interval.py`, `drift.py`).

## Pipeline and runs

**RefSeq twin** — a non-RefSeq record whose whole sequence equals a curated RefSeq record's (`NC_`, `AC_`, `NG_`, `NR_`, `NW_`). The RefSeq row is dropped when its twin is in the same assay's calls, so a copy doesn't count as a deposit (`refseq_twins.py`). Identical sequence doesn't strictly prove a copy. `NZ_` needs no map, because its accession names its source.

**retrieve** — fetch nucleotide records for a retrieval group from NCBI and archive them, incrementally (`retrieve.py`).

**retrieval group** — a (taxid, `target.query`) pair; assays sharing both share one archive, on disk at `data/retrieved/<taxid>/<slug>/` (`retrieve.py`, `groups.py`).

**archive** — the gzipped FASTA plus `*.meta.tsv.gz` for one retrieval group, keeping whole records so rescreening at any setting is free (`windows.py`, `retrieve.py`).

**taxonomy cache** — `docs/taxonomy-cache.json.gz` (`drift.scope_taxonomy`): NCBI's tree as parent links, ranks, names, merged taxids and the taxids NCBI has no record of (`missing`), built by `scripts/build_taxonomy_cache.py` and changed only by pull request (`taxonomy.py`).

**taxonomy top-up** — the small NCBI lookup, kept as gitignored run state beside the archives, that fills taxids the taxonomy cache lacks, so a routine run places new taxids unattended; it never re-places a node the cache holds (assaywatch#94; built in #99 and #100).

**called taxid** — the taxid of any call row, whatever its assay, window or date, read from the same taxid map the assessing stages use. A row with no taxid is outside it (`report.called_taxids`).

**placed / unplaced taxid** — a called taxid is placed when its current id (merges followed) has a parent link in the tree. An unplaced one is not rolled up to its species and matches `scope_taxids` and `exclusivity_taxids` only as itself, so `assaywatch report` stops with exit 3 and names it (`taxonomy.check_placed`, `UnplacedTaxids`).

**assembly (`asm` group)** — a retrieval group of sampled bacterial genome assemblies (`assemblies.taxa`, `per_year`) cut down to the loci the oligos could build an amplicon in, used where gene-level deposits stopped (`assemblies.py`).

**window archive** — an archive cut down to a `buffer_bp` window around the sites a screen found, for distribution (`windows.py`).

**composition window** — one record's amplicon plus up to `flank_bp` of flank each side, every primer/probe site masked to N, cut by `subcluster.flanked_region` and returned as a `Region` with the flank actually used. What composition clusters; not a window archive, which is cut around sites for distribution and keeps them.

**title token** — a word a cluster's record titles carry and the other clusters' do not, shown in the composition panel's tooltip: what the cluster's name leaves out (`composition.title_tokens`). Record qualifiers (`strain`, `isolate`, `clone`) are never tokens.

**same-mix line** — an assay's per-year detected share recomputed on the whole period's lineage mix, by direct standardisation (`composition.same_mix_series`). Drawn beside the observed line: where the two diverge, the mix of lineages being deposited moved rather than detection within them.

**mix part / within part** — the two numbers Kitagawa's decomposition splits a change in detected share into: how much the lineage mix moved, and how much detection moved within the lineages (`composition.split_change`). They add to the change exactly. A lineage deposited in only one of the two periods has no within part, so its whole effect is mix.

**new since design** — of a species under an assay's target taxon: first deposited in this assay's archive after the year its paper designed it (`composition.species_years`), so the designers could not have had it. Unset where the entry carries no `citation.design_year`.

**spike** — a deposit year at least `composition.spike_min_fold` times an assay's own median year, with what its records show: the largest batch of consecutive accessions, title tokens, collection years, and the batch's first GenBank REFERENCE (`composition.lineage_narrative`). A year with none of these gets no sentence, and the page words all of it "may".

**page note** — `source.page_note`: the curator's free text shown near the status on an assay page, labelled as a note. Moves no status.

**failure reason** — the calls table's `reason` on a `fail` row, a failure with no position for the mismatch chart to draw; counted one per record (`site.failure_reasons`). A blank `reason` is a penalty over budget, which the chart does draw.

**diverged stratum** — in the composition panel, the records whose primers both landed past the mismatch budget: they have no amplicon and so no composition window, and are drawn and counted as a lineage of their own rather than placed by guesswork (`composition.DIVERGED`). Under `drift.count_diverged_as_fail` they are in the denominator, which is why the panel must show them.

**split run** — one run date run in two halves: the Air runs everything except `composition`, `lineage_analysis` and `report` (`--omit-from composition`), the Mac runs those three from copies of the Air's archives and results. Until the report exists, a launch with no `run_date` is refused a new date unless given `new_run=1` (`timing.unfinished_run`, `docs/running-the-pipeline.md`).

**manifest** — the retrieve stage's run state: per-group last-run dates and counts, kept as state not as a Snakemake output (`retrieve.py`, `timing.py`).

**run record** — what `retrieve` returns for one fetched group (`TaxonRun`), written to the manifest (`retrieve.py`).

**screen signature** — the record, written beside a cached screen, of what it was produced under, so `collect` can detect a stale screen whatever Snakemake remembers (`signature.py`).

**rescreen** — re-run `screen_archive` over the archives after a scoring or code change; the shipped scoring hash forces one (`config.yaml scoring:`, `signature.py`).

**collect** — gather the cached per-archive screens into one calls table, `calls.tsv.gz` (`collect.py`).

**calls table** — `results/<date>/calls.tsv.gz`, one row per (assay, record) (`calls.py`).

**taxa cache** — `docs/taxa-cache.json`, the lineage analysis's taxid-to-name map (`config.yaml lineage.taxa_cache`); not the taxon records.

**taxon record** — an entry in `docs/taxon-records.cache.json`: NCBI scientific name, common name and rank for a taxid, used by the assay sheet (`docs/assay-sheet.md`).

**pipeline stages** — Snakefile rules `validate`, `retrieve`, `screen_archive`, `collect_calls`, `report`, `site_drift`, `lineage_analysis`, `degeneracy_table`, `figures`; `all` requests the outputs (`Snakefile`).

## Evidence and curation

**retrospective case** — a row in `docs/validation-cases*.tsv`: a published follow-up where an assay worked or failed, with its mechanism (`coverage` or `drift`); the evidence the thresholds are checked against (`config.yaml` header).

**development set** — `docs/validation-cases.tsv`, the cases thresholds were tuned against, so figures on it are in-sample (`docs/INDEX.md`).

**held-out set** — validation cases reserved for one decision and not consulted for any threshold; `validation-cases-heldout.tsv` is spent, `-heldout-2.tsv` is current (`docs/INDEX.md`).

**bench panel** — a per-strain wet-lab result table read from a paper into `docs/bench-panels/*.tsv`, used as sensitivity and specificity evidence for scoring changes (`docs/INDEX.md`, `config.yaml scoring:`).

**design era** — how much sequence existed when an assay was designed versus now (`records_before_design`, `records_now`, fold increase), from `scripts/design_era.py` into `docs/design-era.tsv` (`docs/INDEX.md`).

**predict protocol** — `source.predict_protocol`, the `P-0nn` protocol under which an entry's oligos were extracted (`schema.py` `Source`).

## Resolved from the repo on 2026-10-29

**tier-2 (validation)** — retrospective validation: assays with published follow-up (a paper, erratum or redesign reporting the assay failing or still working on particular lineages), asked whether AssayWatch flags what the literature found using only records deposited before that paper; scored as a confusion matrix with Jeffreys intervals by `scripts/retrospective.py` (`ROADMAP.md` "Tier 2: retrospective validation"). No tier-1 is named anywhere; the word survives from the original plan's numbering.

**ground truth** — a documented outcome for an (assay, lineage) pair from a tier-2 case or a bench panel row; a flag with "no ground truth either way" is one no paper or panel has judged (`config.yaml scoring:`).

**evaluable / assessable / coverage gap** — three thresholds on one count. A record is *evaluable* when both primers anchored in range so it received an amplicon (`config.yaml` under `chance_pair_fdr`). A lineage is *assessable* when it has at least `lineage.min_records_per_lineage` evaluable records. A *coverage gap* is an assay-level shortfall below `drift.min_records_for_coverage`. Same denominator, three places it is tested.

**undecided** — the set of drift statuses that are not a verdict: `insufficient data`, `no recent data`, `no data` (`scripts/retrospective.py UNDECIDED`). `drift.py STATUS_ORDER` carries the first two and `NO_DATA` the third; the report grays all three. `no recent data` means nothing new was deposited in the window; `insufficient data` means too few evaluable records; `no data` means no archive at all.

**C1 / C2 / C3** — the three layers of `docs/bayesian-scoring-plan.md`: C1 the drift proportion (replaces Wilson/Newcombe and the flag rule), C2 the per-record call (replaces the additive penalty table), C3 the validation matrix intervals (replaces point sensitivity). The **S ladder** (`docs/journal/2026-10-24-scoring-strategy-test-plan.md`, S0 baseline, S3b, S7, S7b…) is a sequence of candidate *scoring rules* inside C2's territory, each pre-registered with kill criteria. C-numbers name what is modeled; S-numbers name one tested change to the penalty rule.

**retrospective families** — the phrase families that `scripts/find_retrospective_cases.py` uses to find citing papers (`docs/journal/2026-10-26-retrospective-case-search.md`): `miss`, a paper reporting the assay missing samples (the scarce `fails` kind, or a clinical sensitivity report); `weakened`, reduced or partial detection; `mismatch`, a paper locating primer mismatches against a lineage (the best route to a `drift` case); `redesign`, a group redesigning the assay, which usually says why; `use`, opt-in, a paper that simply uses the assay and so may test our oligos on new material (`docs/journal/2026-10-29-use-family-cases.md`); `late_redesign`, opt-in and pre-registered, a redesign published five or more years after the design paper, the first source tried for a `drift` case (`docs/journal/2026-10-30-redesign-family.md`).

**lineage Modes A, B, C** — the three ways a record is assigned to a sublineage (`assaywatch/lineage.py` docstrings). Mode A: by taxid, when NCBI already distinguishes the sublineages below the query taxon (Avipoxvirus: fowlpox vs canarypox). Mode B: by a title token regex (influenza subtype `(H5N1)`). Mode C: by a sequence cluster label from `assaywatch/subcluster.py` (Bd BdGPL vs BdCAPE). Each returns None to defer to the next.
