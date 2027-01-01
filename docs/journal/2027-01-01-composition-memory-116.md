# Narrowing the record ids for collection years does not bring composition under 4.8 GB on the Air

2027-01-01, ticket #116 (part of #28, decision 4). The change asked for, `read_collection_years` is given only the record ids of assays that draw from `asm` when `report.collection_sidecar` is null, is built and tested. The Done-when is not met: `composition` on the 2026-11-15 calls was again OOM-killed on the Air, at 6.09 GB.

## Result (measured)

- Run on the Air from the `composition-memory` worktree (commit e85023b), started 16:54:36, with `/usr/bin/time -v`. The kernel killed it at 17:15:46 (`journalctl -k`: "Out of memory: Killed process 1192075 (python) total-vm:8675748kB, anon-rss:6092328kB"), during assay 38 of 215 (Chordopoxvirinae_POL_Bracht_2006, 28,301 records). The last progress line was 17:15:03.
- Resident size sampled with `ps`: 3.61 GB at 3 min 19 s and 3.86 GB at 13 min 4 s, both before the first kill. So the stage sits near 3.6 to 3.9 GB before the per-assay loop has done much, and the loop adds to it. The 2026-11-17 run died at 6.61 GB in the same stage, so the narrowing is not what separates 4.8 GB from the real peak.
- Other tmux jobs (`dry2215`, `tier-*`) were on the Air at the time; the machine had 7.3 GB of RAM and the 4 GB swap was partly in use (2.2 GB at 17:27).

## What was not done

- The Done-when run did not finish, so there is no `composition.json` from the Air and no byte-for-byte comparison with a pre-change run on the Air. A pre-change run cannot finish there (2026-11-17).
- The byte-identity claim for this change rests on the fixture test (`tests/test_composition_build.py`, `tests/test_composition.py` pass) and on the argument that with a null sidecar `read_collection_years` can only date accessions that sit in an `asm` archive.
- What else holds the memory was not profiled. That needs a decision on #116 because the next step may change `build`'s inputs or the stage's structure.

## Two blockers found on the way, not caused by this change

- Current `main` cannot run `composition` on the Air's `data/retrieved` at all. The taxid sidecar (`.meta.taxid.backfill.tsv.gz`, the tracked one) lacks 81 accessions of four `asm` archives (1763/2026-11-15: 53, 28901/2026-11-16: 4, 562/2026-11-15: 9, 77643/2026-11-16: 15), and the guard from #30 stops the run. `datasets` resolved 66 of the 81; the other 15 were given a placeholder taxid 0 in a scratch copy, for the measurement only. Nothing under `data/retrieved` was changed: the run used `~/runs/116/retrieved` on the Air, a directory of symlinks with its own sidecar.
- The Air never made the taxonomy top-up for 2026-11-15 (the rule came after that run), so 176 called taxids were "not yet fetched" and the stage refused to start. `assaywatch taxonomy-topup` into the scratch directory placed all 177.
