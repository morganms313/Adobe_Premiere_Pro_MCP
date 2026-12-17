"""Repoint and/or rename ONE project item in a .prproj, offline, by following the item to its own <Media> block.

usage: repoint_item.py ITEM_NAME [--to NEW_ABS_PATH] [--rename NEW_NAME] [--apply] PRPROJ...

  --to      rewrite that item's Media block only: FilePath, ActualMediaFilePath, every RelativePath
            (recomputed from the project's folder) and Title (new basename). MediaFileHistory is kept.
  --rename  rename the item: every <Name>ITEM_NAME</Name> becomes <Name>NEW_NAME</Name> (count printed).

The item is resolved ClipProjectItem -> MasterClip -> Clip -> Source -> Media, so two items that share a
file, or a file whose basename repeats, can be told apart. A project is skipped (never written) unless the
name matches exactly one ClipProjectItem that resolves to exactly one Media block. Dry run unless --apply.
Back the project up first; Premiere must not have it open (a save from Premiere would overwrite this, and
Project.save() on a non-active open project writes nothing). Then run relink-lucid.py --dry-run and
prproj_version.py on it.

Used 2026-12-17 for: the es-ES Stream Now App SnapChat item (--to + --rename), the ar-AE Watch On item
name (--rename), and the CRUNCHYROLL_LOGO_ORANGE / stacked-white logos (--to).
"""
import gzip, os, re, sys
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

STOP = {"ClipProjectItem", "BinProjectItem", "RootProjectItem", "Sequence", "Project"}


def parse_args(argv):
    a = list(argv)
    if not a or a[0].startswith("--"):
        sys.exit(__doc__)
    item = a.pop(0); to = rename = None; apply = False; projs = []
    while a:
        t = a.pop(0)
        if t == "--to": to = a.pop(0)
        elif t == "--rename": rename = a.pop(0)
        elif t == "--apply": apply = True
        else: projs.append(t)
    if not (to or rename) or not projs:
        sys.exit(__doc__)
    if to and not os.path.exists(to):
        sys.exit("target does not exist: " + to)
    return item, to, rename, apply, projs


def media_uids_for(root, item):
    byid, byuid = {}, {}
    for e in root:
        if "ObjectID" in e.attrib: byid[e.attrib["ObjectID"]] = e
        if "ObjectUID" in e.attrib: byuid[e.attrib["ObjectUID"]] = e
    items = [e for e in root if e.tag == "ClipProjectItem" and e.findtext(".//Name") == item]
    uids = set()
    for it in items:
        seen, frontier = set(), [it]
        for _ in range(7):
            nxt = []
            for e in frontier:
                for r in e.iter():
                    if r is e: continue
                    ref = r.attrib.get("ObjectRef") or r.attrib.get("ObjectURef")
                    if not ref or ref in seen: continue
                    seen.add(ref)
                    t = byid.get(ref)
                    if t is None: t = byuid.get(ref)
                    if t is None: continue
                    if t.tag == "Media": uids.add(t.attrib.get("ObjectUID")); continue
                    if t.tag not in STOP: nxt.append(t)
            frontier = nxt
    return items, uids, byuid


def main():
    item, to, rename, apply, projs = parse_args(sys.argv[1:])
    for p in projs:
        raw = open(p, "rb").read(); gz = raw[:2] == b"\x1f\x8b"
        data = gzip.decompress(raw) if gz else raw
        xml = data.decode("utf-8", "surrogateescape")
        items, uids, byuid = media_uids_for(ET.fromstring(data), item)
        if len(items) != 1 or len(uids) != 1:
            print(f"SKIP {p}\n   items named {item!r}: {len(items)}, media blocks: {len(uids)}"); continue
        uid = next(iter(uids)); cur = byuid[uid].findtext("ActualMediaFilePath")
        new = xml; notes = []
        if to:
            s = new.index('<Media ObjectUID="%s"' % uid); e = new.index("</Media>", s)
            b = new[s:e]; rel = os.path.relpath(to, os.path.dirname(os.path.abspath(p)))
            b = re.sub(r"<(FilePath|ActualMediaFilePath)>[^<]*</\1>", lambda m: "<%s>%s</%s>" % (m.group(1), escape(to), m.group(1)), b)
            b, nrel = re.subn(r"<RelativePath>[^<]*</RelativePath>", lambda _: "<RelativePath>%s</RelativePath>" % escape(rel), b)
            b = re.sub(r"<Title>[^<]*</Title>", lambda _: "<Title>%s</Title>" % escape(os.path.basename(to)), b)
            new = new[:s] + b + new[e:]
            notes.append(f"media {cur} -> {to} (RelativePath x{nrel})")
        if rename:
            new, c = re.subn(r"<Name>%s</Name>" % re.escape(escape(item)), lambda _: "<Name>%s</Name>" % escape(rename), new)
            notes.append(f"name {item} -> {rename} (x{c})")
        changed = new != xml
        print(f"{'OK  ' if changed else 'SAME'} {p}")
        for n in notes: print("   " + n)
        if apply and changed:
            out = new.encode("utf-8", "surrogateescape")
            open(p, "wb").write(gzip.compress(out) if gz else out)
            print("   WRITTEN")


if __name__ == "__main__":
    main()
