# Resume point

Last updated: 2027-01-01, 12:54 PM (`origin/main` at `c0be6b4`; v0.3.0 is the latest tag, `main` is 145 commits past it).

## Current state

Done when: the weekly run scores every set of the current `tier-export.tsv` whose taxon is under
the record cap, in a separate tier, and the report labels them unreviewed (Batya, 2026-12-31,
home#636; it replaces the line of 2026-12-28, which named 2,806 sets).

No pull request is open. `main` holds everything below. The leftover worktrees were removed on 2027-01-01.
The unreviewed-tier pilot outputs of 2026-12-28 and 12-30 are in `local/tier-pilot-air-2026-12-28/`
(gitignored).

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
- Merged since the update of 2026-12-31, 7:44 PM: #88 (the taxonomy cache rebuilt from NCBI as of 2026-12-31, #76), #95 (a merge
  recorded for a requested taxid NCBI returns under a new id, #90) and the taxonomy top-up chain of
  spec #94 (tickets #97 to #102 closed, PRs #104 to #108):
  - `Taxonomy.holds` and `check_placed` raise `UnplacedTaxids`, so `assaywatch report` and every other
    assessing stage stop with exit 3 and name the taxids a called record carries that the cache
    cannot place.
  - `assaywatch taxonomy-topup` places the missing taxids from NCBI into a gitignored top-up file.
    The Snakefile rule `taxonomy_topup` runs it after `retrieve`, and the report prints a
    "Taxonomy top-up:" line. Home#653 chose to accept the wider taxid set for it.
  - Pilot (#94, comment 8274977013) on the 2026-11-10 calls and the pre-#88 cache: the report stopped
    with exit 3 naming 283 called taxids not in the cache. The top-up asked 284 and placed 284. After
    it the report exited 0, with E. coli malB under Declining.
  - #109 (readers of the retrieved folder did not follow symlinked folders) is fixed by PR #110.
- The development set on the 2026-10-31 calls now prints failures caught 7/11 (7 of the 8 failures it
  judged), precision of `declining` 4/10 against a base rate of 11 of 43, and false alarms 4/32.
  The 7/11 was 6/11 in v0.1.0 (the Hellgren entry gained taxid 31272 on 2026-11-01); the wording is
  in the `Unreleased` entry of `CHANGELOG.md`. The target for `declining` is still unmet
  (`docs/state-of-the-project.md`).

Open issues:

- #76: both things it left open are done. The cache is rebuilt (#88), and a run that meets an
  unplaced taxid stops and says so (#94 chain). The issue is still open and waits on Batya to close
  it or name what remains.
- #103: `import-tier` writes inosine as N instead of skipping the set, and counts a validation
  failure apart from an incomplete row. Not started.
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
