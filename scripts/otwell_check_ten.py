#!/usr/bin/env python3
"""Ten values of the Otwell 2025 per-template table, read again from the source file (#38).

    python scripts/otwell_check_ten.py local/otwell2025-supplement/files/Table2.xlsx \\
        local/otwell2025-confusion/otwell2025-templates.tsv

A second reading, independent of `scripts/otwell_confusion.py`: it does not use openpyxl
or that script's code. It opens the .xlsx as the zip of XML it is, reads the first
worksheet and the shared-string table with the standard library, finds each cell by its
A1 reference from the header row, and compares ten cells, picked with a fixed seed from
the table's template IDs and Ct columns, to the values the table holds. It prints one
line per value and a count.
"""

from __future__ import annotations

import argparse
import csv
import random
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

_NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
_SEED = 38
_COLUMNS = {"template_id": "Template ID", "ct_50": "50 copies", "ct_500": "500 copies",
            "ct_5000": "5,000 copies", "ct_50000": "50,000 copies"}  # fmt: skip


def _col_letters(ref: str) -> str:
    return re.match(r"[A-Z]+", ref).group(0)


def _row_number(ref: str) -> int:
    return int(re.search(r"\d+", ref).group(0))


def read_cells(xlsx: Path) -> dict[str, str]:
    """{A1 reference: the cell's text} for the workbook's first worksheet."""
    with zipfile.ZipFile(xlsx) as z:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root.findall("m:si", _NS):
                shared.append("".join(t.text or "" for t in si.iter(f"{{{_NS['m']}}}t")))
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        first = wb.find("m:sheets/m:sheet", _NS)
        rid = first.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        target = next(r.get("Target") for r in rels if r.get("Id") == rid)
        sheet = ET.fromstring(z.read("xl/" + target.lstrip("/").removeprefix("xl/")))
    cells = {}
    for c in sheet.iter(f"{{{_NS['m']}}}c"):
        v = c.find("m:v", _NS)
        if v is None:
            inline = c.find("m:is", _NS)
            text = (
                "".join(t.text or "" for t in inline.iter(f"{{{_NS['m']}}}t")) if inline is not None else ""
            )
        elif c.get("t") == "s":
            text = shared[int(v.text)]
        else:
            text = v.text or ""
        cells[c.get("r")] = text
    return cells


def same(a: str, b: str) -> bool:
    try:
        return abs(float(a) - float(b)) < 1e-9
    except ValueError:
        return a.strip() == b.strip()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("xlsx", type=Path)
    ap.add_argument("table", type=Path)
    args = ap.parse_args(argv)

    cells = read_cells(args.xlsx)
    header = {text.strip(): _col_letters(ref) for ref, text in cells.items() if _row_number(ref) == 1}
    with args.table.open() as fh:
        rows = list(csv.DictReader(fh, delimiter="\t"))
    rng = random.Random(_SEED)
    picks = [(rng.choice(rows), rng.choice(sorted(_COLUMNS))) for _ in range(10)]
    # The picks find their sheet row through the table's `sheet_row`; that row must hold
    # the same template, or every value below is checked against the wrong row.
    id_col = header[_COLUMNS["template_id"]]
    aligned = sum(same(row["template_id"], cells.get(f"{id_col}{row['sheet_row']}", "")) for row, _ in picks)
    print(f"picked rows whose template ID matches the sheet at that row: {aligned} of {len(picks)}")
    ok = 0
    for row, col in picks:
        ref = f"{header[_COLUMNS[col]]}{row['sheet_row']}"
        source = cells.get(ref, "")
        match = same(row[col], source)
        ok += match
        print(
            f"{row['assay']} / {row['template_id']} {col}: table {row[col]!r}, {ref} {source!r}: {'same' if match else 'DIFFERENT'}"
        )
    print(f"values checked against the source file: {ok} of {len(picks)} the same")
    return 0 if ok == aligned == len(picks) else 1


if __name__ == "__main__":
    sys.exit(main())
