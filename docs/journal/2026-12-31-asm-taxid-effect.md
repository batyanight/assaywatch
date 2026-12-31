# The missing `asm` taxids moved one published status: E. coli malB (#30 item 1)

2026-12-31. Item 1 of #30 asks whether the missing taxids changed any scope, lineage or
status for the 13 `asm` assays. Journal entry, history not a plan. Read-only: no change to
scoring, `config.yaml`, the registry, any status or any file under `data/` or `results/`.

Every number in this entry is printed by one of two runs of one script, from the repository root
on the Mac, with the package on `PYTHONPATH`:

    taskpolicy -b python -u scripts/asm_taxid_effect.py --calls results/2026-11-10/calls.tsv.gz \
        --today 2026-11-10 > local/asm-taxid-effect.txt 2> local/asm-taxid-effect.log
    taskpolicy -b python -u scripts/asm_taxid_effect.py --calls results/2026-11-10/calls.tsv.gz \
        --today 2026-11-10 --assays asm --trace Escherichia_coli_malB_Candrian_1991 \
        > local/asm-taxid-effect-asm.txt 2> local/asm-taxid-effect-asm.log

The first assesses all 216 assays and compares the fields listed in its first version (status,
pooled status, counts, scope, lineage verdict, override, coverage, lineage and species tables).
The second assesses only the 13 `asm` assays, compares those fields plus the footprint fields,
clustered intervals, cluster failures and note, and prints malB's baseline year by year. On the
fields both compare, the two runs list the same differences. The first run was made before the
script gained `--assays`, `--trace` and the wider field set, so a few of its output labels differ
from the current script's ("assays assessed" is now "assays in the registry"). The run used the code, registry and
config of origin/main 645f622 and the taxid sidecar as it stands after the backfill of
2026-12-29.

## The answer

Yes, for one assay. `Escherichia_coli_malB_Candrian_1991` is `declining` without the `asm`
taxids and `low coverage` with them. The 2026-11-10 report, which ran before the backfill,
published it as declining. No other assay's status moved and no scope moved. Lineage tables
moved in 8 of the 13 assays and species tables in 11.

The `low coverage` reading WITH the taxids is not settled either. It rests on strain-level taxids
being kept apart from their species in the baseline; grouped with E. coli, they would bring
`declining` back (see "Why malB moved" and "Weak points"). So this entry does not say which
status malB should carry.

## How the two readings were made

`asm` records had no taxid before 2026-12-29, because the assembly writer wrote no `taxid`
column and the sidecar held no `GCA_` accession (#30). The script assesses the calls of the
2026-11-10 run twice with `drift.assess`, through the same `report.assessment_inputs` bundle
`report.md` uses, with the recent window anchored to 2026-11-10 as that report anchored it.

- WITH: the taxid map as it stands now. It covers all 1448 accessions listed in the `asm`
  archives' metadata.
- WITHOUT: the same map with the taxid of each of those accessions taken out, which is what every
  assessment before the backfill saw. It covers 0 of them.

Nothing else differs. The calls, dates, registry, config, taxonomy and scope maps are the same.
An `asm` accession is one listed in a `<taxid>/asm/*.meta.tsv.gz`, not one recognised by its
prefix.

The calls hold 1395 `asm` accessions in 2992 call rows, spread over 13 assays, which are exactly
the 13 whose registry taxid is one of the 8 in `assemblies.taxa`. In the first run 30 fields
differ, all of them in those 13 assays. In the second, with the wider set of fields, 38 differ.
The `hierarchical` fit is not compared, because nothing reads it for a status.

## What moved

### Status, one assay

`Escherichia_coli_malB_Candrian_1991`: `declining` WITHOUT, `low coverage` WITH. The pooled
status is `low coverage` both ways, so the difference is whether the lineage check overrides it.
The cluster failures printed beside the status move too, from `too_few` and `change` to
`too_few`.

### Why malB moved

`AssayDrift._lineage_check` runs a chain of gates before a failing lineage may override the
pooled status. A year counts as measured for a lineage when it holds at least 10 evaluable
baseline records, and as cleared when its detected share reaches the threshold (0.9). The second
run prints malB's baseline per lineage and year under both maps.

- WITHOUT, every `asm` record is in one lineage, `unresolved`, which holds all 44 recent records
  (27 detected). One lineage holding the whole pool stops the check only when the assay never
  worked (`_pool_is_one_lineage`), and malB's pooled baseline did. In 2010 `unresolved` holds 12
  evaluable records with 11 detected, which clears the threshold; it is the only measured year
  that does. So `unresolved` is not "never covered" (`_never_covered_gate` lets it through), it
  counts as having worked (`_weak_pooled_gate`, through `lineage.lineages_ever_covered`, lets it
  through), and the override fires. The published note says the same: "lineage unresolved (44
  records) detects 61.4% ..., down from 73.3% on 281 earlier records; lineage verdict overrides
  to declining".
- WITH, the same records split. 43 of the 44 recent ones are `Escherichia coli (562)` and 1 is
  taxid 991910. In the baseline, E. coli (562) has 2 records in 2010, too few for a measured
  year, and none of its measured years clears the threshold. So `_never_covered_gate` finds it
  never covered and stops the chain: the lineage verdict is `failing (never covered)`, there is
  no override, and the note calls it a coverage gap. The rest of 2010's records sit in lineages
  named `taxid_N`, one per strain-level taxid.

The pooled status is `low coverage` both ways. The output lists `status_pooled` as differing
only because the field is filled in when an override fires, so the two status lines it counts
are one assay.

So the published `declining` was produced by pooling every assembly record into one lineage, in
which one baseline year cleared the threshold. With the taxids, that year's E. coli records are
spread over strain-level lineages and the year no longer counts.

### Scope, none

Out-of-scope counts are 0 both ways for all 13. None of the 13 registry entries sets
`target.scope_taxids` or `target.exclusivity_taxids` (checked with `grep` over the 13 YAML
files, whose only hits are two comments in the lipL32 entry explaining why no scope list is set),
so the scope filter never applied to them and could not move.

### Lineages and footprints, without a status change

- The three M. tuberculosis complex assays and Mycobacterium 16S. The 38 `asm` records left
  `unresolved`. In IS1081 `Mycobacterium tuberculosis (1773)` goes from 168 to 206, in IS6110
  from 129 to 167, and in the helicase assay it appears with 38. In 16S, M. tuberculosis goes
  from 41 to 69 and `Mycobacterium avium (1764)` from 40 to 48; lineage coverage moves from
  0.825046 to 0.821363.
- `Salmonella_enterica_invA_Rahn_1992`: an `unresolved` lineage of 41 became `Salmonella enterica
  (28901)` with 45; lineage coverage 0.773585 to 0.849057.
- `Leptospira_flaB_Hsu_2013` and `Shigella_ipaH_Sethabutr_1993`. WITHOUT, an `unresolved`
  lineage (32 and 38 records) was the one assessable lineage and read `detecting`. WITH, the
  records spread over several species, the largest with 29 (flaB) and 24 (Shigella) records,
  below `lineage.min_records_per_lineage`. So no lineage is listed, there is no lineage verdict,
  and lineage coverage is 0.0. Both stay `stable`.
- `Mycobacterium_tuberculosis_complex_IS6110_Boniotti_2014`: its footprint counts are unknown
  WITHOUT and known WITH (2 recent, 12 baseline), so its clustered intervals become real ones.
  These are reported beside the status and never scored, and it stays `stable`.

Per-species tables (shown in the report for assays declaring `amplicon_bp_range`) changed for 11
assays, every one from a taxid-less row to named species. Two assays did not move at all,
`Escherichia_coli_LT_Victor_1991` and `Leptospira_lipL32_Ahmed_2020`.

## Checks

- The WITHOUT reading reproduces the published one for malB. The 2026-11-10 `report.md` puts it
  under Declining with the same `unresolved` lineage of 44 records (quoted under Sources), and
  the WITHOUT note printed by the script is the same sentence.
- Leptospira flaB, Mycobacterium 16S and the M. tuberculosis complex helicase and IS1081 assays
  sit in the 2026-11-10 report's "Not scoreable" table rather than under a status. That table
  comes from `report.held_out_reasons`, which reads only the registry entry's review items, not
  taxids, so it cannot move with them.
- None of the 13 is a round of a nested protocol (`source.nested_round` is null in all 13), so
  `report.assess_nests` adds nothing the script missed.

## Weak points

- malB WITH rests on the lineage grouping. Its baseline holds strain-level taxids that the taxa
  cache does not name, and each becomes its own `taxid_N` lineage. The run's taxonomy cache
  cannot place them at a species either. The second run counts 78 such taxids in malB's baseline,
  and the taxonomy places none of the 78. A lookup in NCBI
  Taxonomy, made by hand and not by the script, puts every strain taxid of 2010 under E. coli.
  Grouped with E. coli, 2010 would hold the same 12 records with 11 detected that `unresolved`
  held WITHOUT, so E. coli would count as having worked and the override would fire WITH the
  taxids too, as it did on 2026-11-10. Which status is right for malB therefore
  depends on a lineage-grouping question this entry does not settle.
- The script assesses with today's code, registry and config, not those of 2026-11-10. For malB
  the WITHOUT reading matches what was published, but the other 12 were not checked line by line
  against that report.
- The calls are those of 2026-11-10. A later run with more `asm` archives could move a different
  assay. The guard from #40 now makes a run without these taxids fail rather than proceed.
- The full run took about a quarter of an hour per assessment under `taskpolicy -b` (its stage
  timings read 1114.8 s after the first and 2034.9 s after the second), so it is not a check to
  put in CI. `--assays asm` takes minutes.

## Not changed

The registry, `config.yaml` and every status are untouched. malB's published status, and how
strain-level taxids should be grouped, are maintainer calls.

## Sources

- `results/2026-11-10/report.md`, under "Declining (41)", "`Escherichia_coli_malB_Candrian_1991`
  (pooled: low coverage) ... lineage unresolved (44 records) detects 61.4% (46.6%-74.3%), down
  from 73.3% on 281 earlier records; lineage verdict overrides to declining."
