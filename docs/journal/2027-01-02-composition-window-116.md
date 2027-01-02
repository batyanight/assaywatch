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
