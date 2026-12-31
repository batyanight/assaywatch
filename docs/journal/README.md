# docs/journal/ — the session record

148 dated files, one per working session, from 2026-10-03 onward. Each says what was
measured that day, what was decided, and why. They are **history, not documentation and
not a plan**:

- **Not a to-do list.** Several end in "Next steps" or "Still open". Those sections were
  true on the date in the filename and each carries a line saying so. Open work lives in
  `../../ROADMAP.md`, which is the only to-do list in the repository.
- **Not superseded by date alone.** A later journal does not overrule an earlier one
  unless it says it does. `../INDEX.md` has a `Superseded` section for the ones that are.
- **Not corrected after the fact.** Where a journal recorded a prediction that turned out
  wrong, the prediction stays and the correction is written beside or after it. That is
  deliberate, and it is the most useful property of this directory: it is possible to see
  which of this project's conclusions were arrived at and which were walked back.
  `2026-10-27-thermo-vs-penalty-paired.md` is the clearest example — a result reported at
  p = 0.019 in the morning and corrected to p = 0.071 the same day, once the confound the
  write-up itself had named was fixed.

**Reviewing an entry that reports an analysis.** Run
`python scripts/check_journal_numbers.py ENTRY OUTPUT...` on the entry and the files its
script wrote. It lists each number the outputs do not print. A number quoted from a paper
belongs under a "Sources" heading, which it skips. A silent run means every figure in the
entry appears somewhere in the outputs. It does not show that the figure is the right one
for its sentence, so a figure copied from the wrong row or subset passes, and the reviewer
still reads each figure against its row. A bare four-digit integer in the range of years
is read as a year, so a count that size is not looked up. A decimal or percentage in
brackets straight after a fraction (`52/56 (0.93)`, `52/56 (93%)`) is checked against that
fraction and needs no output: it passes when it is the fraction's value rounded to the
places the entry shows. The rounding is half up or half even, so an exact tie such as
`1/8 (0.12)` or `(0.13)` passes either way. Truncation does not pass (`52/56 (0.92)` is
reported). A wrong ratio is reported even when its value is printed elsewhere.

**Where to start instead.** `../INDEX.md` indexes everything here, grouped by what you
want rather than by date; `../RESUME-HERE.md` is where work actually stopped, newest
first; `../pipeline-architecture.md` is the best single overview of how the tool works.
Open a journal when one of those points at it, or when you want the reasoning behind a
specific number.

Filed here on 2026-10-27. Before that they sat in `docs/` beside the nine reference
documents, so a newcomer met the journals first.
