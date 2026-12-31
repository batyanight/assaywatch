#!/usr/bin/env python3
"""List every number in a journal entry that its script's output does not print.

    python scripts/check_journal_numbers.py ENTRY OUTPUT [OUTPUT ...]

ENTRY is a Markdown journal entry; each OUTPUT is a file the script the entry reports on
wrote (its stdout saved, or the summary it wrote). Prints one line per missing number,
`LINE<TAB>NUMBER<TAB>TEXT OF THE LINE`. Exit 0 when nothing is printed, 1 otherwise.
Report only; never edits. It reads no config, so it takes no `--config` (the neighbouring
scripts that do read `config.yaml` have one) and imports nothing from the repo.

WHY. Issue #62: the first Knight 2025 entry held figures worked out by hand beside the
script, and several were wrong. "Every number is printed by one command" is now a check.

WHAT A NUMBER IS. Integers; decimals (`0.93`, `.93`); thousands separators (`50,000`);
scientific notation (`1e-8`); percentages (`93%`); fractions written `52/56` or `52 of 56`.
A fraction is one unit: it must appear as a fraction in an output, and its two parts are
NOT looked up on their own. A sign is ignored (`-3` is 3). A number stuck to a letter or
underscore (`P1`, `N2`, `T28306C`, `b36601f`) is part of a name, not a number.

WHAT IS NOT LOOKED UP, because it is not a result. Dates (`2026-12-30`) and bare years
(1900 to 2099, four digits, so a count such as "2016 samples" is not looked up; the
second part of a fraction is never a year: `12 of 2020` is looked up as one unit);
issue and pull request numbers (`#36`, `PR 61`, `issue 37`); DOIs and URLs (and Markdown
link targets); file names and paths (anything ending in a common extension); `SHA-256`;
numbered-list markers and the number that starts a heading (`## 3. Method`); a code block
that is a command (indented or fenced, whose first line starts with a command word such
as `python`, or fenced as bash/sh/shell/console; in any other fenced block only the lines
starting with `$ `, and their backslash continuations, are commands, and the lines
beneath them are output and are checked); and everything under a heading named "Sources"
(numbers quoted from a paper go there) down to the next heading of the same or a higher
level.

HOW A NUMBER IS MATCHED. As a whole token against every OUTPUT pooled, never as a
substring (`48` is not satisfied by `148`). Values are compared as decimals, so `0.93`
equals `0.930` and `.93`, and `50,000` equals `50000`, and `1e-8` equals `1e-08`; the
precision is not otherwise loosened (`0.93` is not satisfied by `0.9286`). `93%` is
satisfied by `93%`, `93` or `0.93`, and an entry `0.5` by an output `50%`. A plain number
is also satisfied by either part of a fraction an output prints (`56` by `52/56`).

A RATIO AFTER A FRACTION. A decimal or percentage in brackets straight after a fraction
(`52/56 (0.93)`, `52 of 56 (93%)`) is not looked up in the outputs. It is checked against
the fraction: it passes when it is the fraction's value rounded to the places it shows
(a percentage is rounded as a percentage). Half up and half even both count, so an exact
tie (`1/8` as `0.12` or `0.13`) passes; truncation does not (`52/56 (0.92)` is reported),
nor does a zero denominator. The check needs no output file. A bracket that holds more than
the ratio, or text between the fraction and the bracket, is no pair: the number is looked
up as before. The fraction itself is still looked up.

THE LIMIT. A silent run means every figure in the entry appears somewhere in the outputs.
It does not show that the figure is the right one for its sentence: a figure copied from
the wrong row or subset passes if that value is printed anywhere else. A reviewer still
reads each figure against its row.
"""

from __future__ import annotations

import argparse
import re
import sys
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal
from pathlib import Path

_NUM = r"(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)"
_SCI = r"(?:\d+(?:\.\d+)?[eE][+-]?\d+)"
_FRAC = rf"{_NUM}(?:/| of ){_NUM}"
_PCT = rf"{_NUM}%"
# Order matters: the longest reading of a token first.
_TOKEN = re.compile(rf"(?<![\w.]){_SCI}(?![\w])|(?<![\w.])(?:{_FRAC}|{_PCT}|{_NUM})(?![\w])(?!\.\d)")

_IGNORED = [
    re.compile(p, re.I)
    for p in (
        r"\]\([^)]*\)",  # Markdown link target
        r"https?://\S+",
        r"\b10\.\d{4,9}/\S+",  # DOI
        r"\b\d{4}-\d{2}-\d{2}\b",  # date
        r"(?:#|\bPRs?\s*#?|\bissues?\s*#?|\bpull requests?\s*#?)\d+",
        r"[\w./-]+\.(?:py|md|ya?ml|tsv|csv|txt|json|gz|xlsx|log|sh|toml|pdf)\b",
        r"\bSHA-\d+\b",
    )
]
_YEAR = re.compile(r"(?<![\w.,])(?:19|20)\d\d(?!\w|,\d|\.\d)")
_COMMAND = re.compile(
    r"^\s*(?:\$|python3?\b|pytest\b|assaywatch\b|snakemake\b|git\b|gh\b|conda\b|pip\b|bash\b|sh\b"
    r"|ruff\b|mlr\b|jq\b|grep\b|cat\b|cd\b|\./|scripts/)"
)
_DOLLAR = re.compile(r"^\s*\$\s")
_SHELL_FENCE = re.compile(r"^\s*(?:```|~~~)\s*(?:bash|sh|shell|zsh|console)\b", re.I)
_FENCE = re.compile(r"^\s*(?:```|~~~)")
_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_LEADING_NUMBER = re.compile(r"^\s*(?:\d+[.)]|\d+(?:\.\d+)+\.?)\s+")


def _canon(token: str) -> str:
    """One spelling per value: commas out, trailing zeros out (`0.930` -> `0.93`)."""
    d = Decimal(token.replace(",", ""))
    return format(d.normalize(), "f")


def _kind_and_keys(token: str) -> tuple[str, list[str]]:
    """Return what the token is and the canonical strings an output may satisfy it with."""
    if "/" in token or " of " in token:
        a, b = re.split(r"/| of ", token)
        return "fraction", [f"{_canon(a)}/{_canon(b)}"]
    if token.endswith("%"):
        v = Decimal(token[:-1].replace(",", ""))
        return "percent", [_canon(token[:-1]), _canon(str(v / 100))]
    return "number", [_canon(token)]


def _tokens(text: str) -> list[str]:
    return [m.group(0) for m in _TOKEN.finditer(text)]


_RATIO_AFTER = re.compile(rf"\s*\(({_NUM}%?)\)")


def _lookups(text: str) -> list[tuple[str, str | None]]:
    """Each token of a (blanked) line, with the fraction it is bracketed after, if any.

    `52/56 (0.93)`: the `0.93` comes back paired with `52/56`. Anything else (text between
    the two, more than the ratio in the bracket) is not a pair.
    """
    found: list[tuple[str, str | None]] = []
    pair_at, fraction = -1, None
    for m in _TOKEN.finditer(text):
        tok = m.group(0)
        found.append((tok, fraction if m.start() == pair_at else None))
        fraction = None
        if _kind_and_keys(tok)[0] == "fraction":
            after = _RATIO_AFTER.match(text, m.end())
            if after:
                pair_at, fraction = after.start(1), tok
    return found


def _ratio_fits(ratio: str, fraction: str) -> bool:
    """True when `ratio` is the fraction's value rounded to the ratio's own decimals.

    A percentage is rounded as a percentage (`93%` is 92.857 to 0 places). A tie (`1/8` is
    0.125 exactly) passes at either neighbour, so half-up and half-even reports both pass;
    anything else, truncation included, does not.
    """
    a, b = (Decimal(_canon(p)) for p in re.split(r"/| of ", fraction))
    if b == 0:
        return False
    pct = ratio.endswith("%")
    shown = Decimal(ratio.rstrip("%").replace(",", ""))
    true = a / b * (100 if pct else 1)
    step = Decimal(1).scaleb(shown.as_tuple().exponent)
    return any(true.quantize(step, rounding=r) == shown for r in (ROUND_HALF_UP, ROUND_HALF_EVEN))


def _printed(text: str) -> set[str]:
    """Every value an output prints: fractions whole and by part, percents as % and bare."""
    seen: set[str] = set()
    for tok in _tokens(text):
        kind, keys = _kind_and_keys(tok)
        seen.update(keys)
        if kind == "fraction":
            a, b = re.split(r"/| of ", tok)
            seen.update((_canon(a), _canon(b)))
        elif kind == "percent":
            seen.add(_canon(tok[:-1]))
    return seen


def _blank(line: str) -> str:
    for pat in _IGNORED:
        line = pat.sub(lambda m: " " * len(m.group(0)), line)
    return _YEAR.sub(lambda m: m.group(0) if _in_fraction(line, m) else " " * len(m.group(0)), line)


def _in_fraction(line: str, year: re.Match) -> bool:
    """A year-like number that is a part of a fraction (`12 of 2020`, `5/2016`) is not a year."""
    before, after = line[: year.start()], line[year.end() :]
    return bool(re.search(r"[\d.,]\s*(?:/|\s+of)\s*$", before) or re.match(r"\s*(?:/|of\s)\s*\d", after))


def _looked_up(entry_text: str):
    """Yield (line number, line, token) for every number in the entry that is a result."""
    lines = entry_text.splitlines()
    in_fence = False
    fence_is_command = False
    skip_block = False  # inside an indented command block, until a blank line
    sources_level: int | None = None
    prev_blank = True
    continued = False  # inside a `$` command that ends in a backslash
    for n, line in enumerate(lines, 1):
        if _FENCE.match(line):
            if in_fence:
                in_fence = False
            else:
                in_fence = True
                nxt = lines[n] if n < len(lines) else ""
                # A `$` block is not skipped whole: only its `$` lines are commands.
                fence_is_command = bool(
                    _SHELL_FENCE.match(line) or (_COMMAND.match(nxt) and not _DOLLAR.match(nxt))
                )
            continued = False
            prev_blank = False
            continue
        if in_fence:
            is_command = _DOLLAR.match(line) or continued
            continued = bool(is_command) and line.rstrip().endswith("\\")
            if sources_level is None and not fence_is_command and not is_command:
                yield from ((n, line, t, f) for t, f in _lookups(_blank(line)))
            continue
        if not line.strip():
            skip_block = False
            prev_blank = True
            continue
        indented = line.startswith(("    ", "\t"))
        if indented and prev_blank and _COMMAND.match(line):
            skip_block = True
        prev_blank = False
        if skip_block:
            continue
        head = _HEADING.match(line)
        if head:
            level = len(head.group(1))
            if sources_level is not None and level <= sources_level:
                sources_level = None
            if sources_level is None and head.group(2).strip().lower().rstrip(":") == "sources":
                sources_level = level
                continue
            text = _LEADING_NUMBER.sub("", head.group(2) + " ")
        else:
            text = _LEADING_NUMBER.sub("", line + " ") if re.match(r"^\s*\d+[.)]\s", line) else line
        if sources_level is not None:
            continue
        yield from ((n, line, t, f) for t, f in _lookups(_blank(text)))


def _read(path: Path) -> str:
    try:
        return path.read_text()
    except OSError as exc:
        raise SystemExit(f"cannot read {path}: {exc.strerror}") from exc


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("entry", type=Path, help="the journal entry (Markdown)")
    ap.add_argument(
        "outputs", type=Path, nargs="+", metavar="OUTPUT", help="output file(s) of the entry's script"
    )
    args = ap.parse_args(argv)

    printed: set[str] = set()
    for path in args.outputs:
        printed |= _printed(_read(path))

    missing = 0
    for n, line, token, fraction in _looked_up(_read(args.entry)):
        if fraction is not None:  # a ratio in brackets: the fraction decides, no output needed
            ok = _ratio_fits(token, fraction)
        else:
            ok = bool(printed.intersection(_kind_and_keys(token)[1]))
        if not ok:
            print(f"{n}\t{token}\t{line.strip()}")
            missing += 1
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
