"""The readers of the retrieved folder follow a symlinked archive folder (#109)."""

import gzip
import os

import pytest

from assaywatch.calls import read_dates
from assaywatch.lineage import read_taxid_map
from assaywatch.metadata import read_collection_years, read_column
from assaywatch.walk import find_files

HEADER = ["accession", "taxid", "created", "updated", "title"]


def _write(folder, name, rows):
    folder.mkdir(parents=True)
    with gzip.open(folder / name, "wt") as fh:
        fh.write("\t".join(HEADER) + "\n")
        for r in rows:
            fh.write("\t".join(r) + "\n")


def _plain(root):
    _write(root / "10245" / "all", "a.meta.tsv.gz", [["AB1.1", "10245", "2020-01-02", "2021-01-01", "t"]])
    _write(root / "11111" / "all", "b.meta.tsv.gz", [["CD2.1", "11111", "2022-03-04", "2022-03-04", "t"]])
    return root


def _linked(tmp_path):
    real = _plain(tmp_path / "real")
    root = tmp_path / "linked"
    (root / "10245").mkdir(parents=True)
    os.symlink(real / "10245" / "all", root / "10245" / "all")
    (root / "11111").symlink_to(real / "11111", target_is_directory=True)
    return real, root


def test_readers_give_the_same_answer_through_symlinked_folders(tmp_path):
    real, root = _linked(tmp_path)
    cfg = {"taxid_backfill": "none.tsv.gz"}
    assert read_column(root, "taxid") == read_column(real, "taxid") != {}
    assert read_dates(root) == read_dates(real) != {}
    assert read_taxid_map(cfg, root) == read_taxid_map(cfg, real) != {}


def test_a_symlink_loop_is_an_error_naming_the_link(tmp_path):
    root = _plain(tmp_path / "r")
    (root / "10245" / "loop").symlink_to(root, target_is_directory=True)
    with pytest.raises(ValueError, match="loop"):
        list(find_files(root, "*.meta.tsv.gz"))


def test_two_symlinks_to_one_folder_are_an_error_naming_the_link(tmp_path):
    real = _plain(tmp_path / "real")
    root = tmp_path / "r"
    root.mkdir()
    (root / "a").symlink_to(real / "10245", target_is_directory=True)
    (root / "b").symlink_to(real / "10245", target_is_directory=True)
    with pytest.raises(ValueError, match="already being read"):
        list(find_files(root, "*.meta.tsv.gz"))


def test_collection_years_are_found_under_a_symlinked_asm_folder(tmp_path):
    real = tmp_path / "real" / "10245" / "asm"
    real.mkdir(parents=True)
    with gzip.open(real / "x.meta.tsv.gz", "wt") as fh:
        fh.write("accession\tcollected\nGCA_1.1\t2019-05-06\n")
    root = tmp_path / "linked" / "10245"
    root.mkdir(parents=True)
    (root / "asm").symlink_to(real, target_is_directory=True)
    assert read_collection_years(tmp_path / "linked", {"GCA_1.1"}) == {"GCA_1.1": 2019}
