# Resume point

Last updated: 2026-12-31, 7:44 PM (`origin/main` at `892f0bb`; v0.3.0 is the latest tag, `main` is 117 commits past it).

## Current state

Done when: the weekly run scores every set of the current `tier-export.tsv` whose taxon is under
the record cap, in a separate tier, and the report labels them unreviewed (Batya, 2026-12-31,
home#636; it replaces the line of 2026-12-28, which named 2,806 sets).

One pull request is open and waits on Batya: #88, the rebuilt taxonomy cache (#76). It changes a
status a run reports, so it is hers to merge. `main` holds everything below.

- The tier is built and labelled: `import-tier`, the `literature_mined` flag, the report label,
  `weekly_run.sh --tier`, `validate --tier registry|unreviewed`, and Crossref retries that count
  what outlasts them as `transient` (issues #42, #43, #48; PRs #45, #46, #49, #50). Tier files and results
  stay local and gitignored (`local/tier/`, `results-tier/`, `data/retrieved-tier/`), never on the
  site. The pilot (#44) is closed: 16 of its 20 groups were screened and labelled, and four
  skipped at the record cap have no result.
- 2026-12-31 merged #69, #71 to #75, #79, #81 to #86:
  - Journal and index checks: `check_journal_numbers` reads a ratio in brackets against its
    fraction (#69), `import-tier` shows a set's earlier paper from the new export columns (#72),
    `verify_oligos` asks PMC for an image-only or empty-text local PDF (#82, #86).
  - Retrospective: the registry rules reach rows under a pre-rename assay id (#75, #84), and a
    pending entry with no rows prints `pending` (#79).
  - Entry page and `lineage.md` say why an entry with no design year has no new-since-design
    marks (#81, #83).
  - Knight 2025 and Otwell 2025 per-template results are in the journal (#73).
  - The E. coli malB diagnosis, `docs/journal/2026-12-31-asm-taxid-effect.md` (#74): missing
    `asm` taxids made malB `declining` on 2026-11-10. #30 is closed.
- The development set on the 2026-10-31 calls now prints failures caught 7/11 (7 of the 8 failures it
  judged), precision of `declining` 4/10 against a base rate of 11 of 43, and false alarms 4/32.
  The 7/11 was 6/11 in v0.1.0 (the Hellgren entry gained taxid 31272 on 2026-11-01); the wording is
  in the `Unreleased` entry of `CHANGELOG.md`. The target for `declining` is still unmet
  (`docs/state-of-the-project.md`).

Open issues:

- #76: the sizing run over all assays is posted there (2026-12-31). The rule already counts
  strain-level taxids with their species. The taxonomy cache of 2026-11-06 lacked 283 of the
  130,474 called taxids, and #88 rebuilds it. What a run does when a called taxid is missing
  from the cache is decided (it stops and names them, home#635) and needs a spec before any code.
- #66: a gene search misses records the primers match, so 537 sets on large taxa stay unscored.
  Settling the method waits on downloading the under-cap taxa, which gives more whole downloads to
  test on. Those sets are outside the "Done when" line above and are a phase of their own.
- #41: spec of the unreviewed tier. #28: spec, every routine run goes start to finish on the Air.
- #37: indels in a binding site, parked.

Open work is in `ROADMAP.md`, not here. The `asm` taxid item is ticked there. The older items
("PRD decisions and candidate features", Architecture 6b-6e, the post-release list) are as
`ROADMAP.md` has them.

## Standing facts

- The merge target is `main`. The review packets from the v0.3.0 release are in
  `local/release-work-2026-11-06/` and `local/release-work-2026-11-10/`, gitignored.
- The NCBI key is set in one place. `$NCBI_API_KEY` wins, then `.secrets/ncbi.key` (gitignored).
  `python -m assaywatch.credentials` says whether it took without printing it, and `--check` asks
  NCBI. Without a key, E-utilities allow 3 requests a second, and 10 with one.
- Every handoff section before 2026-12-31 was removed from this file on 2026-12-31 under the
  one-section rule. Git keeps it: `git show a21b8a4:docs/RESUME-HERE.md`. Two of its lists, both
  from 2026-10, were not checked again and went with the rest: "Already known, do not re-litigate"
  (curation questions already settled) and "Two things waiting on someone else". Read them in
  that commit before reopening a curation question they may cover.
