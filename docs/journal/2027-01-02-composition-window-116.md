# Windowed archive records let composition finish on the Air, but it still peaks over 4.8 GB

2027-01-02, ticket #116 (part of #28, decision 4), PR 122. With `_archive` keeping only `2 * flank_bp` either side of each amplicon, `composition` on the 2026-11-15 calls finished on the Air for the first time. The Done-when is not met: the peak was 5.35 GB, over 4.8 GB, and there is no valid pre-change `composition.json` to compare with.

## Result (measured)

- Run on the Air from the `issue-116-archive-window` worktree (commit 1ab916f), tmux `w116`, `run116w.sh`, started 2027-01-01 19:11:59 and ended 23:42:26 (`~/runs/116/window-run.log`). Inputs as in `2027-01-01-composition-memory-116.md`: `~/runs/116/retrieved` (symlinks with its own sidecar) and the scratch taxonomy top-up.
- From `/usr/bin/time -v` in `~/runs/116/window-time-v.log`:
  - `Elapsed (wall clock) time (h:mm:ss or m:ss): 4:30:26`
  - `Maximum resident set size (kbytes): 5349828`
  - `Exit status: 0`
- 5,349,828 kB is 5.35 GB in this journal's convention (kB / 10^6, as the 6.09 GB of 2027-01-01). In binary units it is 5.10 GiB. Either way it is over the 4.8 GB threshold.
- The log reached `composition 215/215`. The run read 3.1 to 3.7 GB resident for assays 38 to 118 (PR 122 body); where the peak came later was not sampled.
- The two earlier runs were killed at 6.61 GB (2026-11-17) and 6.09 GB (2027-01-01), so the window cut the peak by about 0.7 GB and let the run finish, but not enough.

## composition.json comparison

- `~/runs/116/out-window/composition.json` (5,989,706 bytes, sha256 `eb74369ce3a08798f9cb1d6118bd3f5f44f919f2c69ef90de8dbbc868c3999ba`) against `results-air/2026-11-15/composition.json` on the Mac (6,016,209 bytes, 2026-11-17, sha256 `8aab5c503643148c641aeb2a7ed2837599fd464600346aa6119bbafc591620ff`): `cmp` reports "differ: char 153123, line 8526".
- That older file is not a valid pre-change baseline. It was made on 2026-11-17 with that day's code and taxonomy, before the taxonomy top-up rule and without the scratch sidecar's placeholders. The first differences are of that kind: a `Babesia sp.` count split into `Babesia sp.` and `Babesia sp. ST-2026-Qinghai`, and a record named `Babesia sp. MA-2026` in the new file, plus small changes in two numeric values.
- A pre-change run on the same inputs cannot finish on the Air (2026-11-17, 2027-01-01). So the byte-identity claim still rests on the fixture test in `tests/test_composition_build.py`.

## What this leaves

- Part 1 of the Done-when (peak at or under 4.8 GB) fails. Part 2 (identical `composition.json` to a pre-change run) cannot be shown on the Air.
- PR 122's body names the next step when the peak is over 4.8 GB: the private child-process split. Whether to take it, or to compare against a pre-change run made on the Mac on the same inputs, is a decision on #116.

## Child-process split (3af589c): peak 4.47 GB on the Air (measured)

- Run: tmux `s116` on the Air, commit 3af589c, the same inputs and config as the window run, output `~/runs/116/out-split`. Start 2027-01-02 00:53:02 and end 05:23:44 (Air `date`, `split-run.log`). `power-events.sh` showed no sleep gap and no switch to battery.
- `/usr/bin/time -v` (`~/runs/116/split-time-v.log`):
  - `Elapsed (wall clock) time (h:mm:ss or m:ss): 4:30:42`
  - `Maximum resident set size (kbytes): 4469792`
  - `Exit status: 0`
- 4,469,792 kB is 4.47 GB in this journal's convention (4.26 GiB), under the 4.8 GB threshold. GNU time reports the larger of the parent and the child, not their sum. The child holds the calls table and exits before the assay loop. During the child's run the parent was at 24,700 kB (VmHWM at 00:55:11, the agent's sample).
- The log reached `composition 215/215`.

### composition.json

- On the Air: `cmp ~/runs/116/out-split/composition.json ~/runs/116/out-window/composition.json` gave exit 0 with no output, and so did the same for `composition.tsv`. Both json files have sha256 `eb74369ce3a08798f9cb1d6118bd3f5f44f919f2c69ef90de8dbbc868c3999ba`.
- On the Mac, with the Air run's own inputs (437 files, sha256 list identical to the Air's): the pre-change code 9306e3f and 3af589c wrote byte-identical `composition.json` (sha256 `c472db18ab789d77ba17cf647127c9605eb6a40439e5fdc543cfbbd2abadc313`) and `composition.tsv`. The logs are `local/run116-base.log` and `local/run116-head.log`.
- The Mac and the Air files differ only in seeded bootstrap intervals (`mix_ci` in 40 places, `within_ci` in 35). Both machines run Python 3.12, numpy 2.5.4 and scipy 1.18.1; the Mac is arm64 and the Air x86-64. So a Mac file is not a byte reference for an Air run.
- A pre-change run cannot finish on the Air. The identity claim therefore rests on two links: on the Mac, the pre-change code equals the split; on the Air, the window run equals the split.
- Whether that satisfies "identical `composition.json` to the pre-change run" is Batya's call on #116.
