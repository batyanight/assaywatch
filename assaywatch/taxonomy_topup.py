"""The taxonomy top-up: place the called taxids the tracked taxonomy cache lacks (#94, #100).

An assessing stage stops on a taxid the cache cannot place (`taxonomy.check_placed`). This
stage asks NCBI about just those taxids and writes what it learns to
`<retrieved>/.taxonomy.topup.json.gz`, the top-up: the cache's own keys plus `base`, the
path and SHA-1 of the cache it was built against. The top-up is run state (gitignored),
and `taxonomy.load_taxonomy` reads it as a gap filler only, so a node the tracked cache
holds keeps the cache's placement. The tracked cache itself changes only through a pull
request.

    assaywatch taxonomy-topup --retrieved data/retrieved --registry registry --email ADDR
    assaywatch taxonomy-topup ... --dry-run     # list the taxids, ask NCBI nothing

Exit codes: 0 done (a taxid NCBI has no record of is recorded under `missing`, not an error
here), 1 NCBI unreachable, 2 usage.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import re
import sys
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import Any

from assaywatch import ncbi
from assaywatch.taxonomy import TOPUP_NAME, Taxonomy, load_taxonomy

_BATCH = 200
_DESCRIPTION = "NCBI taxonomy links and merges for taxids the tracked cache lacks; assaywatch taxonomy-topup"


@dataclass(frozen=True)
class TopupResult:
    asked: int  # taxids sent to NCBI
    placed: int  # of those, taxids the tree can place afterwards (a merged one counts)
    merged: dict[int, int]  # asked taxid -> its current taxid
    deleted: tuple[int, ...]  # asked taxids NCBI has no record of
    held: int  # taxids the top-up file holds after this run
    cache_sha1: str
    topup_sha1: str


def wanted_taxids(retrieved: Path, registry_dir: Path, cfg: dict) -> set[int]:
    """Every taxid of the retrieved archives and the registry that the tracked cache cannot place.

    The cache alone decides, not an existing top-up: what the top-up already holds is
    skipped later, by `top_up`, so this is the set the cache needs help with.
    """
    from assaywatch import registry
    from assaywatch.lineage import read_taxid_map

    cache = (cfg.get("drift") or {}).get("scope_taxonomy")
    if not cache:
        raise ValueError("drift.scope_taxonomy is not set, so there is no taxonomy cache to top up")
    taxids = set(read_taxid_map(cfg.get("lineage") or {}, Path(retrieved)).values())
    for assay in registry.load(Path(registry_dir), pending=True).values():
        if assay.target.taxid is not None:
            taxids.add(assay.target.taxid)
        taxids.update(assay.target.scope_taxids or [])
    tree = load_taxonomy(cache)
    return {t for t in taxids if not tree.holds(t)}


def _resolve_merges(
    wanted: list[int], records: dict[int, ncbi.TaxonRecord], transport: ncbi.Transport, batch: int
) -> tuple[dict[int, int], list[int]]:
    """({old taxid: new taxid}, [taxids NCBI has no record of]) for the requested taxids.

    A merged id that the efetch reply answers is keyed to the record under its new id
    (`AkaTaxIds`); its merge is read off that record. An id the reply does not answer is
    asked about with `-format docsum`, and one that is not merged there either is missing.
    This is the reading scripts/build_taxonomy_cache.py does (#90).
    """
    merged = {t: records[t].taxid for t in wanted if t in records and t in records[t].aka_taxids}
    unresolved = [t for t in wanted if t not in records]
    merged.update(ncbi.merged_taxids(unresolved, transport, batch=batch))
    return merged, sorted(t for t in unresolved if t not in merged)


def top_up(
    wanted: Iterable[int], tree: Taxonomy, transport: ncbi.Transport, *, batch: int = _BATCH
) -> tuple[dict, TopupResult]:
    """Ask NCBI for the wanted taxids `tree` cannot place; return (top-up document, result).

    The document holds only what `tree` lacks: no node `tree` places is restated. It has no
    `base`, and the result's hashes are empty: the paths are the caller's (see `main`).
    """
    todo = sorted({t for t in wanted if not tree.holds(t)})
    records = ncbi.taxon_records(todo, transport, batch=batch)
    merged, missing = _resolve_merges(todo, records, transport, batch)
    found = ncbi.taxonomy_tree(records)
    parent = {k: v for k, v in found.parent.items() if k not in tree.parent}
    rank = {k: v for k, v in found.rank.items() if k not in tree.parent and k not in tree.rank}
    asked = set(todo)
    name = {
        k: v
        for k, v in found.name.items()
        if k not in tree.parent
        and k not in tree.name
        and (found.rank.get(k) == "species" or v.startswith("unclassified ") or k in asked)
    }
    new_merges = {k: v for k, v in merged.items() if k not in tree.merged}
    after = Taxonomy({**parent, **tree.parent}, {**new_merges, **tree.merged})
    doc = {
        "description": _DESCRIPTION,
        "built": date.today().isoformat(),
        "parent": {str(k): v for k, v in sorted(parent.items())},
        "rank": {str(k): v for k, v in sorted(rank.items()) if v != "no rank"},
        "name": {str(k): v for k, v in sorted(name.items())},
        "merged": {str(k): v for k, v in sorted(new_merges.items())},
        "missing": missing,
    }
    result = TopupResult(
        asked=len(todo),
        placed=sum(after.holds(t) for t in todo),
        merged=dict(sorted(merged.items())),
        deleted=tuple(missing),
        held=len(parent),
        cache_sha1="",
        topup_sha1="",
    )
    return doc, result


def _sha1(path: Path) -> str:
    return hashlib.sha1(path.read_bytes()).hexdigest()


def _write_gz_json(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with gzip.open(tmp, "wt") as fh:
        json.dump(doc, fh, separators=(",", ":"))
    os.replace(tmp, path)


def _fold(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    """The existing top-up plus this run's additions; what is already held keeps its place."""
    out = dict(new)
    for key in ("parent", "rank", "name", "merged"):
        out[key] = {**new.get(key, {}), **old.get(key, {})}
    held = {int(k) for k in out["parent"]}
    out["missing"] = sorted(
        {int(t) for t in [*old.get("missing", []), *new.get("missing", [])]}
        - held
        - {int(k) for k in out["merged"]}
    )
    return out


def _run_date(cfg: dict, record: Path | None) -> str:
    """The run's date: the config's, else the date-named folder the record goes in, else today.

    The pipeline's effective config carries no `run_date`, and a resumed run keeps the date it
    started with, so the record's own folder (`results/DATE/`) is the run's date, not the clock.
    """
    if cfg.get("run_date"):
        return str(cfg["run_date"])
    if record is not None and re.fullmatch(r"\d{4}-\d{2}-\d{2}", record.resolve().parent.name):
        return record.resolve().parent.name
    return date.today().isoformat()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="assaywatch taxonomy-topup", description=__doc__.split("\n\n")[0])
    ap.add_argument("--retrieved", type=Path, required=True, help="the archives; the top-up is written here")
    ap.add_argument("--registry", type=Path, required=True)
    ap.add_argument("--email", required=True, help="contact address for NCBI")
    ap.add_argument("--config", type=Path, default=None)
    ap.add_argument("--record", type=Path, default=None, help="write the run record here (JSON)")
    ap.add_argument("--dry-run", action="store_true", help="list the taxids it would ask for; ask nothing")
    args = ap.parse_args(argv)

    from assaywatch.score import load_config

    cfg = load_config(args.config)
    cache = (cfg.get("drift") or {}).get("scope_taxonomy")
    if not cache or not Path(cache).exists():
        ap.error(f"drift.scope_taxonomy is {cache!r}: there is no taxonomy cache to top up")
    cache = Path(cache)
    topup_path = args.retrieved / TOPUP_NAME

    tree = load_taxonomy(cache, topup_path)
    todo = sorted(t for t in wanted_taxids(args.retrieved, args.registry, cfg) if not tree.holds(t))
    if args.dry_run:
        for taxid in todo:
            print(taxid)
        print(f"{len(todo)} taxids would be asked of NCBI; nothing was fetched", file=sys.stderr)
        return 0

    old: dict[str, Any] = {}
    if topup_path.exists():
        with gzip.open(topup_path, "rt") as fh:
            old = json.load(fh)
    try:
        transport = ncbi.eutils(args.email, ncbi.api_key())
        doc, result = top_up(todo, tree, transport)
    except ncbi.NcbiError as exc:
        print(f"taxonomy-topup: NCBI unreachable: {exc}", file=sys.stderr)
        return 1

    doc = _fold(old, doc)
    doc["base"] = {"path": str(cache), "sha1": _sha1(cache)}
    _write_gz_json(topup_path, doc)
    result = replace(
        result, held=len(doc["parent"]), cache_sha1=doc["base"]["sha1"], topup_sha1=_sha1(topup_path)
    )

    with gzip.open(cache, "rt") as fh:
        cache_built = json.load(fh).get("built")
    record = {
        "run_date": _run_date(cfg, args.record),
        "cache": {"path": str(cache), "sha1": result.cache_sha1, "built": cache_built},
        "topup": {"path": str(topup_path), "sha1": result.topup_sha1, "taxids_held": result.held},
        "asked": result.asked,
        "placed": result.placed,
        "merged": {str(k): v for k, v in result.merged.items()},
        "deleted": list(result.deleted),
    }
    if args.record is not None:
        args.record.parent.mkdir(parents=True, exist_ok=True)
        args.record.write_text(json.dumps(record, indent=2) + "\n")
    print(
        f"taxonomy-topup: asked {result.asked}, placed {result.placed}, merged {len(result.merged)}, "
        f"NCBI has no record of {len(result.deleted)}; the top-up holds {result.held} taxids ({topup_path})",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
