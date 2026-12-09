#!/usr/bin/env python3
"""lucid-hardlink.py: "copy" a file inside a LucidLink filespace without moving any data.

A Finder copy inside a filespace reads the whole file and uploads it again. A hard
link instead gives the same file a second name: it is instant at any size and
uploads nothing. LucidLink 3 supports them (filespace format 3.8+), but only
through its Python SDK so far; the SMB mount and Finder can't make one.

What a hard link is, and is not:
  * Both names are ONE file. An in-place edit through either name shows in both.
    Apps that save by writing a new file and renaming it over the old one break
    the link instead: that name becomes its own file, the other keeps the old one.
  * Deleting one name leaves the others; the data goes when the last name does.
  * Same filespace only (mvo -> mvo, never mvo -> creativemarketing). Files only:
    a folder is mirrored with --recursive (real new folders, linked files).

    lucid-hardlink.py SRC DEST                 # DEST = new file path, or an existing folder
    lucid-hardlink.py SRC... DEST_FOLDER/      # several files into one folder
    lucid-hardlink.py -r SRC_FOLDER DEST/      # mirror a folder tree, every file linked
    lucid-hardlink.py --dry-run ...            # plan from the mount: no sign-in or SDK needed, nothing changes
    lucid-hardlink.py --check PATH...          # link count + inode of each file

Paths are the usual /Volumes/crunchyroll/<filespace>/... mount paths. Existing
destinations are never overwritten (reported and skipped).

Setup, once per Mac:
  1. A service account in the LucidLink workspace (web dashboard -> Service
     accounts) with access to the filespace. Its token looks like
     sa_live:<key_id>:<secret>. Store it in the login Keychain, never in a file:
         security add-generic-password -s lucidlink-service-account -a crunchyroll -w
     (prompts for the token, so it stays out of shell history).
  2. The SDK needs Python 3.11+ and macOS 14+:
         python3 -m venv ~/.venvs/lucidlink && ~/.venvs/lucidlink/bin/pip install lucidlink
     and run this script with ~/.venvs/lucidlink/bin/python.

Exit: 0 all done, 1 some item failed or was skipped, 2 setup or usage error.
Run the tests with: python3 -m pytest scripts/tests
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lucid_link import FILESPACE_IDS, MOUNT_BASE  # noqa: E402

KEYCHAIN_SERVICE = "lucidlink-service-account"
KEYCHAIN_ACCOUNT = "crunchyroll"
MIN_FORMAT_VERSION = 12  # filespace.version 12 = format 3.8, the first with hard links
MOUNT_IDS = {mount: fs_id for fs_id, mount in FILESPACE_IDS.items()}


class UsageError(Exception):
    pass


@dataclass(frozen=True)
class FsPath:
    mount: str  # mount folder name, e.g. "mvo"
    path: str  # filespace-relative, "/" rooted, NFD

    @property
    def filespace_id(self) -> str:
        return MOUNT_IDS[self.mount]

    def local(self, mount_base: str = MOUNT_BASE) -> str:
        return os.path.join(mount_base, self.mount, self.path.lstrip("/"))


def to_fs_path(local_path: str, mount_base: str = MOUNT_BASE) -> FsPath:
    """/Volumes/crunchyroll/mvo/a/b.mov -> FsPath("mvo", "/a/b.mov")."""
    p = os.path.normpath(os.path.abspath(local_path))
    base = os.path.normpath(mount_base)
    if not p.startswith(base + os.sep):
        raise UsageError(f"not on a LucidLink mount under {base}: {local_path}")
    mount, _, rest = p[len(base) + 1:].partition(os.sep)
    if mount not in MOUNT_IDS:
        raise UsageError(f"unknown filespace '{mount}' (known: {', '.join(sorted(MOUNT_IDS))}): {local_path}")
    # LucidLink stores names in NFD; macOS paths may arrive in NFC (typed or pasted).
    return FsPath(mount, unicodedata.normalize("NFD", "/" + rest.replace(os.sep, "/")).rstrip("/") or "/")


def _join(parent: str, name: str) -> str:
    return parent.rstrip("/") + "/" + name


def plan_links(fs, sources: list[FsPath], dest: FsPath, dest_is_dir_hint: bool, recursive: bool):
    """Return (mkdirs, links): folders to create, then (target, link) pairs, all filespace-relative.

    `fs` is the SDK FileSystem (or a stand-in): get_entry(path), read_dir(path).
    """
    mounts = {s.mount for s in sources} | {dest.mount}
    if len(mounts) > 1:
        raise UsageError(f"hard links can't cross filespaces: {', '.join(sorted(mounts))}")
    dest_entry = _entry_or_none(fs, dest.path)
    dest_is_dir = dest_entry is not None and dest_entry.is_dir
    if dest_entry is not None and not dest_is_dir:
        raise UsageError(f"destination exists and is a file: {dest.path}")
    if dest_entry is None and (dest_is_dir_hint or len(sources) > 1):
        raise UsageError(f"destination folder does not exist: {dest.path}")
    if len(sources) > 1 and not dest_is_dir:
        raise UsageError("several sources need an existing destination folder")

    mkdirs: list[str] = []
    links: list[tuple[str, str]] = []
    for src in sources:
        entry = fs.get_entry(src.path)
        name = src.path.rsplit("/", 1)[-1]
        target = _join(dest.path, name) if dest_is_dir else dest.path
        if entry.is_symlink:
            raise UsageError(f"is a symbolic link (only files can be hard-linked): {src.path}")
        if entry.is_dir:
            if not recursive:
                raise UsageError(f"is a folder (use --recursive to mirror it): {src.path}")
            if target == src.path or target.startswith(src.path + "/"):
                raise UsageError(f"can't mirror a folder into itself: {src.path} -> {target}")
            _walk(fs, src.path, target, mkdirs, links)
        else:
            links.append((src.path, target))
    return mkdirs, links


def _walk(fs, src_dir: str, dst_dir: str, mkdirs: list[str], links: list[tuple[str, str]]) -> None:
    mkdirs.append(dst_dir)
    for e in sorted(fs.read_dir(src_dir), key=lambda e: e.name):
        s, d = _join(src_dir, e.name), _join(dst_dir, e.name)
        if e.is_dir:
            _walk(fs, s, d, mkdirs, links)
        elif e.is_file:
            links.append((s, d))
        else:
            print(f"SKIP symlink {s}", file=sys.stderr)


def _entry_or_none(fs, path: str):
    try:
        return fs.get_entry(path)
    except FileNotFoundError:  # the SDK's FsNotFoundError is a FileNotFoundError
        return None


def apply(fs, mkdirs: list[str], links: list[tuple[str, str]]) -> int:
    """Create folders and links, verify each link shares the source's inode. Returns the failure count."""
    failures = 0
    for d in mkdirs:
        if _entry_or_none(fs, d) is None:
            fs.create_dir(d)
            print(f"MKDIR {d}")
    for target, link in links:
        try:
            fs.create_hard_link(target, link)
        except FileExistsError:
            print(f"SKIP  exists: {link}", file=sys.stderr)
            failures += 1
            continue
        except OSError as e:
            print(f"FAIL  {target} -> {link}: {e}", file=sys.stderr)
            failures += 1
            continue
        a, b = fs.get_entry(target), fs.get_entry(link)
        if a.inode_id != b.inode_id:
            print(f"FAIL  {link} was created but does not share {target}'s inode", file=sys.stderr)
            failures += 1
            continue
        print(f"LINK  {link}  (links: {b.num_hard_links}, {_size(b.size)})")
    return failures


def _size(n: int) -> str:
    x = float(n)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if x < 1024:
            return f"{x:.0f} {unit}" if unit == "B" else f"{x:.1f} {unit}"
        x /= 1024
    return f"{x:.1f} TiB"


@dataclass(frozen=True)
class _LocalEntry:
    name: str
    is_dir: bool
    is_file: bool
    is_symlink: bool
    size: int


class LocalFs:
    """Read-only stand-in for the SDK FileSystem, over the desktop mount: lets --dry-run plan with no sign-in."""

    def __init__(self, mount: str, mount_base: str = MOUNT_BASE):
        self.root = os.path.join(mount_base, mount)

    def _local(self, path: str) -> str:
        return os.path.join(self.root, path.lstrip("/"))

    def get_entry(self, path: str) -> _LocalEntry:
        local = self._local(path)
        st = os.lstat(local)  # raises FileNotFoundError, like the SDK
        return _LocalEntry(os.path.basename(local.rstrip("/")), os.path.isdir(local) and not os.path.islink(local),
                           os.path.isfile(local) and not os.path.islink(local), os.path.islink(local), st.st_size)

    def read_dir(self, path: str) -> list[_LocalEntry]:
        return [self.get_entry(_join(path, n)) for n in os.listdir(self._local(path)) if not n.startswith(".")]


def print_plan(mkdirs: list[str], links: list[tuple[str, str]]) -> None:
    for d in mkdirs:
        print(f"would MKDIR {d}")
    for t, l in links:
        print(f"would LINK  {l}  ->  {t}")
    print(f"{len(links)} link(s), {len(mkdirs)} folder(s); nothing changed")


def keychain_token(service: str, account: str) -> str:
    r = subprocess.run(["security", "find-generic-password", "-s", service, "-a", account, "-w"],
                       capture_output=True, text=True)
    if r.returncode != 0 or not r.stdout.strip():
        raise UsageError(f"no service-account token in the Keychain (service '{service}', account '{account}'); "
                         "see this script's Setup notes")
    return r.stdout.strip()


def _sdk():
    if sys.version_info < (3, 11):
        raise UsageError("the LucidLink SDK needs Python 3.11+; run with ~/.venvs/lucidlink/bin/python")
    try:
        import lucidlink
    except ImportError:
        raise UsageError("the lucidlink package is not installed; see this script's Setup notes") from None
    return lucidlink


def wait_visible(paths: list[str], seconds: float) -> list[str]:
    """Paths the desktop mount still doesn't show after `seconds`."""
    deadline = time.monotonic() + seconds
    missing = list(paths)
    while missing and time.monotonic() < deadline:
        missing = [p for p in missing if not os.path.exists(p)]
        if missing:
            time.sleep(1)
    return missing


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("paths", nargs="+", help="SRC... DEST, or the files to inspect with --check")
    ap.add_argument("-r", "--recursive", action="store_true", help="mirror folders: new folders, linked files")
    ap.add_argument("-n", "--dry-run", action="store_true", help="print the plan, change nothing")
    ap.add_argument("--check", action="store_true", help="print link count and inode of each path")
    ap.add_argument("--wait", type=float, default=30, help="seconds to wait for the links to show on the mount")
    ap.add_argument("--mount-base", default=MOUNT_BASE)
    ap.add_argument("--keychain-service", default=KEYCHAIN_SERVICE)
    ap.add_argument("--keychain-account", default=KEYCHAIN_ACCOUNT)
    args = ap.parse_args(argv)

    try:
        fs_paths = [to_fs_path(p, args.mount_base) for p in args.paths]
        if not args.check and len(fs_paths) < 2:
            raise UsageError("need SRC and DEST")
        if len({p.mount for p in fs_paths}) > 1:
            raise UsageError(f"all paths must be on one filespace: {', '.join(sorted({p.mount for p in fs_paths}))}")
        if args.dry_run and not args.check:
            *sources, dest = fs_paths
            local = LocalFs(dest.mount, args.mount_base)
            print_plan(*plan_links(local, sources, dest, args.paths[-1].endswith("/"), args.recursive))
            return 0
        lucidlink = _sdk()
        token = keychain_token(args.keychain_service, args.keychain_account)
    except UsageError as e:
        print(f"lucid-hardlink: {e}", file=sys.stderr)
        return 2

    mount = fs_paths[0].mount
    try:
        with lucidlink.Client() as client:
            client.login(lucidlink.ServiceAccountCredentials(token=token))
            del token
            filespace = client.workspace.link_filespace(MOUNT_IDS[mount])
            fs = filespace.file_system

            if args.check:
                bad = 0
                for p in fs_paths:
                    e = _entry_or_none(fs, p.path)
                    if e is None:
                        print(f"MISSING {p.path}")
                        bad += 1
                    else:
                        print(f"{e.num_hard_links} links  inode {e.inode_id}  {p.path}")
                return 1 if bad else 0

            if filespace.version < MIN_FORMAT_VERSION:
                print(f"lucid-hardlink: filespace '{mount}' is format version {filespace.version}; "
                      f"hard links need {MIN_FORMAT_VERSION} (format 3.8) or newer", file=sys.stderr)
                return 2

            *sources, dest = fs_paths
            mkdirs, links = plan_links(fs, sources, dest, args.paths[-1].endswith("/"), args.recursive)
            failures = apply(fs, mkdirs, links)
            filespace.sync()  # push the new names to LucidLink before the client closes
    except UsageError as e:
        print(f"lucid-hardlink: {e}", file=sys.stderr)
        return 2
    except Exception as e:  # SDK auth/network errors are not OSErrors; report them plainly
        print(f"lucid-hardlink: {type(e).__name__}: {e}", file=sys.stderr)
        return 2

    made = [FsPath(mount, l).local(args.mount_base) for _, l in links]
    if os.path.isdir(os.path.join(args.mount_base, mount)) and made and args.wait > 0:
        missing = wait_visible(made, args.wait)
        if missing:
            print(f"note: {len(missing)} link(s) not on the mount yet after {args.wait:.0f}s "
                  f"(first: {missing[0]}); the desktop client may need a moment", file=sys.stderr)
        else:
            print(f"all {len(made)} link(s) visible on the mount")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
