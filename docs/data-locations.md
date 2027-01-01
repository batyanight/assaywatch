# Where the untracked data lives

Two machines hold assaywatch's inputs and run state that git does not track: the Mac (the maintainer's laptop, where most sessions run) and the Air (an Ubuntu MacBook Air, the one-node SLURM cluster of `docs/running-the-pipeline.md`, "Running on the Air"). A checkout on one machine says nothing about the other. Before writing that something is or is not there, read the machine that holds it.

Read on 2026-12-31 (the Air at 8:14 PM by its own clock, the Mac the same evening). Sizes and counts change with every run; the machine column is what this page is for.

| What | Path (from the repo root) | Machine | State on 2026-12-31 |
|---|---|---|---|
| Retrieved archives, reviewed registry | `data/retrieved/` | both, separately | Air 8.3 GB, Mac 10 GB. The Air's copy is the one its runs use. |
| The Air's archives, copied for the Mac half | `data/retrieved-air/` | Mac | 7.9 GB |
| Retrieved archives, unreviewed tier | `data/retrieved-tier/` | Air | 4.5 GB; absent on the Mac |
| The tier's draft entries | `local/tier/` | Air | 2,014 drafts; absent on the Mac |
| Tier drafts held out of the tier | `local/tier-held-2026-12-31/` | Air | 181 drafts |
| The tier list the drafts came from | `local/tier-export.tsv` | Air (copy) | 2,032 sets. The list itself is made in LitWatch on the Mac (its `local/tier-export.tsv`) and copied here by hand for `assaywatch import-tier`. |
| Run results, reviewed registry | `results/` | both, separately | Air: runs up to 2026-11-17. Mac: runs up to 2026-11-10, plus audits and scratch tables. |
| The Air's results, copied for the Mac half | `results-air/` | Mac | 2026-11-15 |
| Run results, unreviewed tier | `results-tier/` | Air | runs up to 2026-12-30; absent on the Mac |
| Running tier downloads | tmux sessions `tier-full` and `tier-floor` | Air | both running |

Two inputs under those folders are tracked and are the same on both machines once pulled: the taxid sidecar `data/retrieved/.meta.taxid.backfill.tsv.gz` (see `CLAUDE.md`) and the taxonomy cache `docs/taxonomy-cache.json.gz`.

## Reading the state

On the Mac, from the repo root:

```bash
du -sh data/retrieved data/retrieved-air results results-air
ls results results-air
```

On the Air, over ssh. Write the commands into a script on the Mac, copy it with `scp`, and run it there, so nothing is quoted through ssh. The script should only read: the commit of the checkout and `git status --short`, a count and a size for each folder in the table, the line count and header of `local/tier-export.tsv`, `tmux ls` and `squeue`. For example:

```bash
scp air-state.sh air:/tmp/air-state.sh
ssh air 'bash /tmp/air-state.sh'
```

`air` is the ssh name set up in `docs/running-the-pipeline.md`. Over ssh the environment is not on `PATH`: any `assaywatch` command there runs as `~/.local/bin/micromamba run -n assaywatch assaywatch ...`.

The Air's checkout is not kept in step with `main` by anything. Compare `git -C ~/projects/assaywatch rev-parse --short HEAD` there with `origin/main` before running code on it (on 2026-12-31 it was at b36601f).
