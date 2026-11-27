#!/usr/bin/env python3
"""lucid_link.py: the link-parsing and inode-walk half of resolve-lucid.sh.

CR moved every Mac to LucidLink 3 in Nov 2026; LucidLink 2 is deprecated and its
`lucid://` links no longer open. The two link forms:

  LucidLink 3  https://app.lucidlink.com/l/1/<ids>/<token>   (/g/1/ = guest link)
               <ids> is base64url of "<workspace>/<filespace>/<parent>/<entry>",
               each object id "hi:lo". No name or path anywhere in it.
  LucidLink 2  lucid://<filespace>.crunchyroll/file/<hi:lo>/<Name>

On the LucidLink 3 mount an object id IS the inode: (hi << 32) | lo. So either
form tells us which mount and which inode to look for. A LucidLink 3 link can be
opened (LucidLink reveals it in Finder, and resolve-lucid.sh checks the inode of
what Finder shows); an old link can't, so it is found by walking for the inode.

    lucid_link.py parse URL [--mount-base DIR]
        -> "kind<TAB>mount<TAB>inode<TAB>open_url<TAB>name" ("-" if empty), exit 0;
           error, exit 2
    lucid_link.py walk INODE ROOT [ROOT...] [--budget S] [--max-depth N]
        -> the path, exit 0; nothing found, exit 1

Run the tests with: python3 -m pytest scripts/tests
"""
from __future__ import annotations

import argparse
import base64
import os
import re
import sys
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote

MOUNT_BASE = os.environ.get("LUCID_MOUNT_BASE", "/Volumes/crunchyroll")

# LucidLink 3 filespace ids -> mount folder (same table as cr-request-check's conventions.yaml).
FILESPACE_IDS = {
    "409c1cc0-d6a9-40ea-8070-8bf4ef2d6012": "mvo",
    "d0cf58b9-bdf5-4162-b571-6904a1e07338": "creativemarketing",
    "f92dc756-6d00-4952-8241-12883314d353": "globalcreative-partners",
    "4fe1eb3e-1870-4f88-b614-8910099fa8c2": "ucanz-partners",
}
RETIRED_FILESPACES = {"marketing"}  # retired 2026-07; its old paths live under mvo/creativemarketing now

_NEW_RE = re.compile(r"^https://app\.lucidlink\.com(?P<path>/[lg]/1/(?P<ids>[A-Za-z0-9_-]+)/[A-Za-z0-9_-]+)/?$")
_OLD_RE = re.compile(r"^lucid://(?P<fs>[^./]+)\.[^/]+/file/(?P<obj>\d+:\d+)/(?P<name>[^?#]*)")
_OBJ_RE = re.compile(r"^(\d+):(\d+)$")
OPEN_PREFIX = "lucidlink://direct-link?linkPath="


class LinkError(ValueError):
    pass


@dataclass(frozen=True)
class Link:
    kind: str  # "ll3" or "ll2"
    mount: str
    inode: int
    open_url: str = ""  # only LucidLink 3 links can be opened
    name: str = ""  # only LucidLink 2 links carry one


def object_inode(obj_id: str) -> int | None:
    m = _OBJ_RE.match(obj_id)
    return (int(m.group(1)) << 32) | int(m.group(2)) if m else None


def parse(url: str, mount_base: str = MOUNT_BASE) -> Link:
    url = url.strip()
    m = _NEW_RE.match(url)
    if m:
        ids = m.group("ids")
        try:
            parts = base64.urlsafe_b64decode(ids + "=" * (-len(ids) % 4)).decode().split("/")
        except (ValueError, UnicodeDecodeError) as e:
            raise LinkError(f"can't decode the LucidLink 3 link: {e}") from e
        inode = object_inode(parts[3]) if len(parts) == 4 else None
        if inode is None:
            raise LinkError("can't decode the LucidLink 3 link (unexpected id layout)")
        fs = FILESPACE_IDS.get(parts[1])
        if fs is None:
            raise LinkError(f"link is to an unknown filespace ({parts[1]}); add it to FILESPACE_IDS in {__file__}")
        return Link("ll3", f"{mount_base}/{fs}", inode, OPEN_PREFIX + m.group("path"))
    m = _OLD_RE.match(url)
    if m:
        fs = m.group("fs")
        if fs in RETIRED_FILESPACES:
            raise LinkError(f"the '{fs}' filespace is retired; find the folder by name under {mount_base}")
        inode = object_inode(m.group("obj"))
        assert inode is not None  # _OLD_RE only matches a well-formed hi:lo
        return Link("ll2", f"{mount_base}/{fs}", inode, name=unquote(m.group("name")))
    raise LinkError(f"not a LucidLink link: {url}")


def walk(inode: int, roots: list, budget_s: float = 60.0, max_depth: int = 7) -> Path | None:
    """Breadth-first search of each root, in order, for the entry with this inode.
    Symlinks are never followed. Returns None when nothing matched within the
    depth limit or the time budget (shared by all roots)."""
    deadline = time.monotonic() + budget_s
    for root in roots:
        root = Path(root)
        try:
            if root.stat().st_ino == inode:
                return root
        except OSError:
            continue
        queue = deque([(root, 0)])
        while queue:
            if time.monotonic() >= deadline:
                return None
            d, depth = queue.popleft()
            try:
                with os.scandir(d) as it:
                    entries = sorted(it, key=lambda e: e.name)
            except OSError:
                continue
            for e in entries:
                try:
                    if e.inode() == inode:
                        return Path(e.path)
                    if depth + 1 < max_depth and e.is_dir(follow_symlinks=False):
                        queue.append((Path(e.path), depth + 1))
                except OSError:
                    continue
    return None


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(prog="lucid_link.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("parse")
    p.add_argument("url")
    p.add_argument("--mount-base", default=MOUNT_BASE)
    w = sub.add_parser("walk")
    w.add_argument("inode", type=int)
    w.add_argument("roots", nargs="+")
    w.add_argument("--budget", type=float, default=60.0)
    w.add_argument("--max-depth", type=int, default=7)
    a = ap.parse_args(argv)

    if a.cmd == "parse":
        try:
            link = parse(a.url, a.mount_base)
        except LinkError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        # "-" for an empty field: bash `read` with IFS=$'\t' collapses empty ones
        print("\t".join([link.kind, link.mount, str(link.inode), link.open_url or "-", link.name or "-"]))
        return 0
    found = walk(a.inode, a.roots, a.budget, a.max_depth)
    if found is None:
        return 1
    print(found)
    return 0


if __name__ == "__main__":
    sys.exit(main())
