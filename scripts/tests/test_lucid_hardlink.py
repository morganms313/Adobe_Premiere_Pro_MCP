"""lucid-hardlink.py: path mapping, planning and linking against a stand-in for the LucidLink SDK FileSystem.
The real SDK call is only exercised on a CR Mac with a service account.  Run: python3 -m pytest scripts/tests"""
import importlib.util
import itertools
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location("lucid_hardlink", Path(__file__).resolve().parents[1] / "lucid-hardlink.py")
lh = importlib.util.module_from_spec(_spec)
sys.modules["lucid_hardlink"] = lh  # dataclasses look their module up there
_spec.loader.exec_module(lh)

BASE = "/Volumes/crunchyroll"


@dataclass
class Entry:
    name: str
    kind: str
    inode_id: str
    num_hard_links: int = 1
    size: int = 0

    is_dir = property(lambda self: self.kind == "dir")
    is_file = property(lambda self: self.kind == "file")
    is_symlink = property(lambda self: self.kind == "symlink")


class FakeFs:
    """Paths -> inodes, like the SDK: a hard link is a second path to the same inode."""

    def __init__(self, files=(), dirs=()):
        self._ids = itertools.count(1)
        self.paths = {"/": self._new("dir")}
        for d in dirs:
            self.paths[d] = self._new("dir")
        for f in files:
            self.paths[f] = self._new("file", 100)

    def _new(self, kind, size=0):
        return {"kind": kind, "inode": str(next(self._ids)), "size": size}

    def get_entry(self, path):
        if path not in self.paths:
            raise FileNotFoundError(path)
        n = self.paths[path]
        links = sum(1 for v in self.paths.values() if v is n)
        return Entry(path.rsplit("/", 1)[-1], n["kind"], n["inode"], links, n["size"])

    def read_dir(self, path):
        pre = path.rstrip("/") + "/"
        return [self.get_entry(p) for p in self.paths if p.startswith(pre) and "/" not in p[len(pre):]]

    def create_dir(self, path):
        self.paths[path] = self._new("dir")

    def create_hard_link(self, target, link):
        if link in self.paths:
            raise FileExistsError(link)
        if self.paths[target]["kind"] != "file":
            raise PermissionError(target)
        self.paths[link] = self.paths[target]


def fp(path):
    return lh.to_fs_path(f"{BASE}/mvo{path}", BASE)


def test_mount_path_maps_to_filespace_and_relative_path():
    p = lh.to_fs_path(f"{BASE}/mvo/01_Marketing Versioning Operations/a.mov", BASE)
    assert (p.mount, p.path) == ("mvo", "/01_Marketing Versioning Operations/a.mov")
    assert p.filespace_id == "409c1cc0-d6a9-40ea-8070-8bf4ef2d6012"
    assert p.local(BASE) == f"{BASE}/mvo/01_Marketing Versioning Operations/a.mov"


def test_names_are_sent_in_nfd():
    nfc = unicodedata.normalize("NFC", "Kōhai.mov")
    assert lh.to_fs_path(f"{BASE}/mvo/{nfc}", BASE).path == "/" + unicodedata.normalize("NFD", nfc)


@pytest.mark.parametrize("bad", ["/Users/x/a.mov", f"{BASE}/marketing/a.mov", f"{BASE}/nosuch/a.mov"])
def test_paths_off_a_known_filespace_are_refused(bad):
    with pytest.raises(lh.UsageError):
        lh.to_fs_path(bad, BASE)


def test_cross_filespace_link_is_refused():
    with pytest.raises(lh.UsageError, match="cross filespaces"):
        lh.plan_links(FakeFs(["/a.mov"]), [fp("/a.mov")], lh.to_fs_path(f"{BASE}/creativemarketing/b.mov", BASE),
                      False, False)


def test_file_to_new_name_and_into_existing_folder():
    fs = FakeFs(["/src/a.mov"], ["/src", "/out"])
    assert lh.plan_links(fs, [fp("/src/a.mov")], fp("/out/b.mov"), False, False) == ([], [("/src/a.mov", "/out/b.mov")])
    assert lh.plan_links(fs, [fp("/src/a.mov")], fp("/out"), False, False) == ([], [("/src/a.mov", "/out/a.mov")])


def test_trailing_slash_on_a_missing_folder_is_an_error_not_a_file_name():
    fs = FakeFs(["/a.mov"])
    with pytest.raises(lh.UsageError, match="does not exist"):
        lh.plan_links(fs, [fp("/a.mov")], fp("/out"), True, False)


def test_several_sources_need_an_existing_folder():
    fs = FakeFs(["/a.mov", "/b.mov"])
    with pytest.raises(lh.UsageError):
        lh.plan_links(fs, [fp("/a.mov"), fp("/b.mov")], fp("/c.mov"), False, False)


def test_folder_needs_recursive_and_mirrors_the_tree():
    fs = FakeFs(["/src/a.mov", "/src/sub/b.wav"], ["/src", "/src/sub", "/out"])
    with pytest.raises(lh.UsageError, match="--recursive"):
        lh.plan_links(fs, [fp("/src")], fp("/out"), False, False)
    mkdirs, links = lh.plan_links(fs, [fp("/src")], fp("/out"), False, True)
    assert mkdirs == ["/out/src", "/out/src/sub"]
    assert links == [("/src/a.mov", "/out/src/a.mov"), ("/src/sub/b.wav", "/out/src/sub/b.wav")]


def test_folder_into_itself_is_refused():
    fs = FakeFs(["/src/a.mov"], ["/src"])
    with pytest.raises(lh.UsageError, match="into itself"):
        lh.plan_links(fs, [fp("/src")], fp("/src"), False, True)


def test_apply_links_share_the_inode_and_existing_names_are_skipped(capsys):
    fs = FakeFs(["/src/a.mov", "/src/b.mov", "/out/b.mov"], ["/src", "/out"])
    mkdirs, links = lh.plan_links(fs, [fp("/src/a.mov"), fp("/src/b.mov")], fp("/out"), False, False)
    assert lh.apply(fs, mkdirs, links) == 1  # b.mov already there: skipped, never overwritten
    assert fs.get_entry("/out/a.mov").inode_id == fs.get_entry("/src/a.mov").inode_id
    assert fs.get_entry("/src/a.mov").num_hard_links == 2
    assert fs.get_entry("/out/b.mov").inode_id != fs.get_entry("/src/b.mov").inode_id
    assert "SKIP  exists: /out/b.mov" in capsys.readouterr().err


def test_apply_creates_mirrored_folders_first():
    fs = FakeFs(["/src/sub/b.wav"], ["/src", "/src/sub", "/out"])
    mkdirs, links = lh.plan_links(fs, [fp("/src")], fp("/out"), False, True)
    assert lh.apply(fs, mkdirs, links) == 0
    assert fs.get_entry("/out/src/sub").is_dir
    assert fs.get_entry("/out/src/sub/b.wav").num_hard_links == 2


def test_dry_run_plans_from_the_mount_without_the_sdk(tmp_path, capsys):
    base = tmp_path / "crunchyroll"
    (base / "mvo/src/sub").mkdir(parents=True)
    (base / "mvo/out").mkdir()
    (base / "mvo/src/a.mov").write_bytes(b"x")
    (base / "mvo/src/sub/b.wav").write_bytes(b"y")
    rc = lh.main(["--mount-base", str(base), "-n", "-r", str(base / "mvo/src"), str(base / "mvo/out") + "/"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "would LINK  /out/src/a.mov  ->  /src/a.mov" in out
    assert "would LINK  /out/src/sub/b.wav  ->  /src/sub/b.wav" in out
    assert "2 link(s), 2 folder(s); nothing changed" in out


def test_mixed_filespaces_are_a_usage_error():
    assert lh.main(["--mount-base", BASE, "-n", f"{BASE}/mvo/a.mov", f"{BASE}/creativemarketing/b.mov"]) == 2
