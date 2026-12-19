#!/usr/bin/env python3
"""Inventory every .mov in the 2027 CR card pack (and the old pack, for matching).

inventory.py OUT_DIR  -> OUT_DIR/cards2027.json, OUT_DIR/cardsold.json
Skips _zold / zOLD / zzDNU / _TEMPLATE folders and dotfiles.
"""
import os, sys, json, subprocess
from concurrent.futures import ThreadPoolExecutor

RENDERS = "/Volumes/crunchyroll/mvo/01_Marketing Versioning Operations/_Resources/GFX/CR_Brand_SimpleCards/CR_Simplifed Cards/Renders"
P2027 = os.path.join(RENDERS, "2027")
SKIP = ("zold", "zzdnu", "_template")

def walk(root, exclude=None):
    out = []
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if not x.startswith(".") and not any(s in x.lower() for s in SKIP)
                   and (exclude is None or os.path.join(d, x) != exclude)]
        for f in files:
            if f.lower().endswith(".mov") and not f.startswith("."):
                out.append(os.path.join(d, f))
    return out

def probe(p):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=codec_name,profile,width,height,r_frame_rate,nb_frames", "-of", "json", p],
                       capture_output=True, text=True)
    try:
        s = json.loads(r.stdout)["streams"][0]
    except Exception:
        s = {"error": r.stderr.strip()[:200]}
    try:
        st = os.stat(p)
    except FileNotFoundError:
        return None  # moved/deleted while we were sweeping (the pack is being cleaned up live)
    s.update(path=p, size=st.st_size, mtime=st.st_mtime)
    return s

def main(out):
    import time
    started = time.strftime("%Y-%m-%d %H:%M %Z")
    new = walk(P2027)
    old = walk(RENDERS, exclude=P2027)
    print(len(new), "2027 cards,", len(old), "old-pack cards", flush=True)
    # reuse the previous run's ffprobe result for a file whose path, size and mtime are unchanged
    prev = {}
    pj = os.path.join(out, "cards2027.json")
    if os.path.exists(pj):
        prev = {c["path"]: c for c in json.load(open(pj))}
    def probe_cached(p):
        c = prev.get(p)
        if c and "error" not in c:
            try:
                st = os.stat(p)
            except FileNotFoundError:
                return None
            if st.st_size == c["size"] and st.st_mtime == c["mtime"]:
                return c
        return probe(p)
    with ThreadPoolExecutor(16) as ex:
        newp = [x for x in ex.map(probe_cached, new) if x]
    print(sum(1 for x in newp if prev.get(x["path"]) is x), "probes reused", flush=True)
    meta = {"swept_at": started}
    json.dump(meta, open(os.path.join(out, "meta.json"), "w"))
    json.dump(newp, open(os.path.join(out, "cards2027.json"), "w"), indent=0)
    # old pack: size only (matching is by size then md5)
    oldp = []
    for p in old:
        try:
            st = os.stat(p)
        except FileNotFoundError:
            continue
        oldp.append({"path": p, "size": st.st_size, "mtime": st.st_mtime})
    json.dump(oldp, open(os.path.join(out, "cardsold.json"), "w"), indent=0)

if __name__ == "__main__":
    main(sys.argv[1])
