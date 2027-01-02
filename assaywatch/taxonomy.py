"""NCBI taxonomy ancestry, offline, so scope_taxids can match descendants.

`scope_taxids` lists the species an assay is meant to detect. GenBank records
are often annotated below species rank: a strain, or since NCBI's move to
binomial virus species names, a no-rank child that keeps the old common name
(3139435 "canine distemper virus" under 3052342 *Morbillivirus canis*). An exact
match drops all of those, which on 2026-10-17 excluded about 90% of in-scope
records in every scoped assay. Scope therefore means "the record's taxid, or any
ancestor of it, is listed".

Lineage grouping uses the same tree for two more things. A record's taxid is
rolled up to its species (`species_of`), so a no-rank child and its species are
one lineage: JC polyomavirus 10632 under 1891763 *Betapolyomavirus secuhominis*
otherwise reads as two, and the species copy looks new to the archive. And a
taxid under an "unclassified ..." node (`in_unclassified`) is a bucket of
untyped records, not a lineage: 1193974 "Human enterovirus" under "unclassified
Enterovirus" held 33 coxsackievirus A6 records in 2018.

The tree is a parent map, ranks, names and a merged-taxid map, built from NCBI by
scripts/build_taxonomy_cache.py and read from a committed file, so reports
never touch the network. Merges matter in both directions: a scope list can name
a taxid NCBI has since merged (11232 -> 3052342), and so can an old record.
"""

from __future__ import annotations

import gzip
import json
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

# The taxonomy top-up's file name in the retrieved directory (gitignored run state).
TOPUP_NAME = ".taxonomy.topup.json.gz"
_MAX_LISTED = 20  # taxids printed per group in the stop message


class Taxonomy:
    def __init__(
        self,
        parent: dict[int, int],
        merged: dict[int, int],
        rank: dict[int, str] | None = None,
        name: dict[int, str] | None = None,
        deleted: Iterable[int] = (),
    ) -> None:
        self.parent = parent
        self.merged = merged
        self.rank = rank or {}  # absent = "no rank"
        self.name = name or {}
        self._ancestors: dict[int, frozenset[int]] = {}
        self.deleted: frozenset[int] = frozenset(deleted)  # the files' `missing` lists

    def canonical(self, taxid: int) -> int:
        """Follow merges to the taxid NCBI uses now."""
        seen = set()
        while taxid in self.merged and taxid not in seen:
            seen.add(taxid)
            taxid = self.merged[taxid]
        return taxid

    def holds(self, taxid: int) -> bool:
        """True if the canonical taxid has a parent link, i.e. the tree can place it."""
        return self.canonical(taxid) in self.parent

    def ancestors(self, taxid: int) -> frozenset[int]:
        """The taxid itself (canonical) and every ancestor up to the root."""
        taxid = self.canonical(taxid)
        got = self._ancestors.get(taxid)
        if got is not None:
            return got
        chain, t = [], taxid
        while t not in self._ancestors and t not in chain:
            chain.append(t)
            p = self.parent.get(t)
            if p is None or p == t:
                break
            t = p
        tail = self._ancestors.get(t, frozenset())
        for node in reversed(chain):
            tail = tail | {node}
            self._ancestors[node] = tail
        return self._ancestors[taxid]

    def within(self, taxid: int, scope: set[int]) -> bool:
        """True if `taxid` or an ancestor is in `scope` (already canonical)."""
        return not self.ancestors(taxid).isdisjoint(scope)

    def _path_up(self, taxid: int) -> list[int]:
        """The taxid (canonical) then its ancestors, nearest first."""
        path, t = [], self.canonical(taxid)
        while t is not None and t not in path:
            path.append(t)
            p = self.parent.get(t)
            t = None if p == t else p
        return path

    def species_of(self, taxid: int) -> int | None:
        """The nearest taxid at species rank, the taxid itself included; None above species."""
        return next((t for t in self._path_up(taxid) if self.rank.get(t) == "species"), None)

    def in_unclassified(self, taxid: int) -> bool:
        """True if the taxid or an ancestor is one of NCBI's "unclassified ..." nodes."""
        return any(self.name.get(t, "").startswith("unclassified ") for t in self._path_up(taxid))


def _read(path: Path | str) -> dict:
    with gzip.open(path, "rt") as fh:
        return json.load(fh)


def load_taxonomy(path: Path | str, topup: Path | str | None = None) -> Taxonomy:
    """Read the cache written by scripts/build_taxonomy_cache.py, then its top-up if one exists.

    The top-up fills gaps only: a node the cache holds keeps the cache's parent, rank and
    name, and a merge the cache records keeps the cache's target. A taxid the top-up places
    is no longer listed as deleted, even when the cache's `missing` list names it.
    """
    data = _read(path)
    parent = {int(k): int(v) for k, v in data["parent"].items()}
    merged = {int(k): int(v) for k, v in data["merged"].items()}
    rank = {int(k): v for k, v in data.get("rank", {}).items()}
    name = {int(k): v for k, v in data.get("name", {}).items()}
    deleted = {int(t) for t in data.get("missing", [])}
    if topup is not None and Path(topup).exists():
        extra = _read(topup)
        for k, v in extra.get("parent", {}).items():
            parent.setdefault(int(k), int(v))
        for k, v in extra.get("merged", {}).items():
            merged.setdefault(int(k), int(v))
        for k, v in extra.get("rank", {}).items():
            rank.setdefault(int(k), v)
        for k, v in extra.get("name", {}).items():
            name.setdefault(int(k), v)
        deleted |= {int(t) for t in extra.get("missing", [])}
    tree = Taxonomy(parent, merged, rank, name)
    tree.deleted = frozenset(t for t in deleted if not tree.holds(t))
    return tree


def taxonomy_from_config(cfg: dict, retrieved: Path | None = None) -> Taxonomy | None:
    """The cache named by ``drift.scope_taxonomy``, or None when no path is set.

    A path that is set but missing is an error, not a quiet fall back to exact
    matching: exact matching is the bug this module exists to fix. With `retrieved`,
    the top-up in that directory (TOPUP_NAME) is read too when it exists.
    """
    path = (cfg.get("drift") or {}).get("scope_taxonomy")
    if not path:
        return None
    if not Path(path).exists():
        raise FileNotFoundError(
            f"drift.scope_taxonomy is {path!r} but the file is missing; "
            "build it with `python scripts/build_taxonomy_cache.py`"
        )
    return load_taxonomy(path, None if retrieved is None else Path(retrieved) / TOPUP_NAME)


@dataclass(frozen=True)
class Unplaced:
    taxid: int  # the current (canonical) id
    call_rows: int  # call rows carrying it or a taxid merged into it
    deleted: bool  # NCBI has no record of it


class UnplacedTaxids(Exception):
    """Called taxids the taxonomy cache (with its top-up) cannot place."""

    def __init__(self, unplaced: Iterable[Unplaced], cache: Path, topup: Path, retrieved: Path) -> None:
        self.unplaced = tuple(unplaced)
        self.cache = cache
        self.topup = topup
        self.retrieved = retrieved
        super().__init__(f"{len(self.unplaced)} called taxids are not placed")

    def __reduce__(self) -> tuple[type[UnplacedTaxids], tuple[tuple[Unplaced, ...], Path, Path, Path]]:
        # `composition_build` raises this in a child process and the parent re-raises it:
        # the default pickle would call `__init__` with the message alone and fail.
        return (type(self), (self.unplaced, self.cache, self.topup, self.retrieved))

    @staticmethod
    def _group(rows: list[Unplaced], label: str) -> str:
        if not rows:
            return ""
        shown = [
            f"{u.taxid} ({u.call_rows} call rows)" if i == 0 else f"{u.taxid} ({u.call_rows})"
            for i, u in enumerate(rows[:_MAX_LISTED])
        ]
        if len(rows) > _MAX_LISTED:
            shown.append(f"... and {len(rows) - _MAX_LISTED} more")
        return f"  {label} ({len(rows)}): " + ", ".join(shown) + "\n"

    def message(self, stage: str) -> str:
        fetch = [u for u in self.unplaced if not u.deleted]
        gone = [u for u in self.unplaced if u.deleted]
        return (
            f"{stage}: stopped before assessing any status: {len(self.unplaced)} called taxids are "
            f"not in the taxonomy cache ({self.cache}) or its top-up ({self.topup}). A taxid the "
            "tree cannot place is not rolled up to its species and matches scope_taxids and "
            "exclusivity_taxids only as itself, so statuses would move with nothing said "
            "(assaywatch#76).\n"
            + self._group(fetch, "not yet fetched")
            + self._group(gone, "NCBI has no record of")
            + "To place the ones not yet fetched: assaywatch taxonomy-topup --retrieved "
            f"{self.retrieved} --registry REGISTRY --email ADDRESS (--dry-run lists them all), "
            "then rerun this stage.\n"
            "In a pipeline run, resume with --config run_date=DATE.\n"
        )


def check_placed(called: Mapping[int, int], taxonomy: Taxonomy, *, cache: Path, retrieved: Path) -> None:
    """Raise UnplacedTaxids when a called taxid has no place in the tree.

    `called` is call rows per taxid. A merged-away taxid is counted under its current id,
    so one current id shows one figure.
    """
    rows: Counter[int] = Counter()
    for taxid, n in called.items():
        if not taxonomy.holds(taxid):
            rows[taxonomy.canonical(taxid)] += n
    if not rows:
        return
    unplaced = [
        Unplaced(t, n, t in taxonomy.deleted) for t, n in sorted(rows.items(), key=lambda kv: (-kv[1], kv[0]))
    ]
    raise UnplacedTaxids(unplaced, cache, retrieved / TOPUP_NAME, retrieved)
