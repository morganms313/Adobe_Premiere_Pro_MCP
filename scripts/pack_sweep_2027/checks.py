#!/usr/bin/env python3
"""Filename-vs-folder checks, folder coverage, and old-pack matching for the 2027 card pack.

checks.py OUT_DIR -> OUT_DIR/checks.json, OUT_DIR/coverage.json
  reads OUT_DIR/cards2027.json and OUT_DIR/cardsold.json (inventory.py)

Old-pack match: same byte size, then md5 of the first and last 1 MiB. ProRes sizes vary with
content, so an equal size plus equal head and tail means the same file (a copy, not a new render).
"""
import os, re, sys, json, hashlib, collections
from concurrent.futures import ThreadPoolExecutor

RENDERS = "/Volumes/crunchyroll/mvo/01_Marketing Versioning Operations/_Resources/GFX/CR_Brand_SimpleCards/CR_Simplifed Cards/Renders"
P2027 = RENDERS + "/2027"
LANG_RE = re.compile(r"(?<![A-Za-z])([a-z]{2})-(\d{3}|[A-Za-z]{2,4})(?![A-Za-z])")
SHORT = {"RU": "ru", "FR": "fr", "DE": "de", "IT": "it", "PL": "pl", "KR": "ko", "KO": "ko", "AR": "ar",
         "TH": "th", "VN": "vi", "VI": "vi", "ID": "id", "MY": "ms", "MS": "ms", "BR": "pt", "PT": "pt",
         "ES": "es", "HI": "hi", "TA": "ta", "TE": "te", "EN": "en"}
ASPECT = {"16x9": (1920, 1080), "1x1": (1080, 1080), "9x16": (1080, 1920), "4x5": (1080, 1350)}


def parse(p):
    rel = p.split("/Renders/2027/")[1]
    parts = rel.split("/")
    d = {"rel": rel, "family": parts[0], "derivative": parts[1] if len(parts) > 2 else "",
         "file": parts[-1], "tier": "", "lang": "", "sub": ""}
    for i, x in enumerate(parts[:-1]):
        if x in ("No_CR_Registered_Trademark", "With_CR_Registered_Trademark"):
            d["tier"] = "No-Reg" if x.startswith("No") else "With-Reg"
            rest = parts[i + 1:-1]
            if rest:
                d["lang"] = rest[0]
                d["sub"] = "/".join(rest[1:])
            d["pre"] = "/".join(parts[2:i])  # e.g. price subfolders above the tier
            break
    return d


def file_lang(name):
    stem = name.rsplit(".", 1)[0]
    m = LANG_RE.findall(stem)
    langs = {f"{a}-{b}".lower() for a, b in m if not b.isdigit() or b == "419"}
    langs = {l for l in langs if not re.match(r"\d+x\d+", l)}
    if langs:
        return langs
    toks = re.split(r"[_\-. ]", stem)
    short = {SHORT[t] for t in toks if t in SHORT}
    return short


def aspect_of(name):
    m = re.search(r"(?<!\d)(16x9|1x1|9x16|4x5)(?!\d)", name)
    return m.group(1) if m else None


def flags_for(c, d):
    f = []
    name = d["file"]
    toks = re.split(r"[_\-. ]", name.rsplit(".", 1)[0])
    has_noreg = any(t.lower() == "noreg" for t in toks)
    has_reg = any(t.lower() == "reg" for t in toks)
    if d["tier"] == "No-Reg" and has_reg and not has_noreg:
        f.append("filename says Reg but it's in the No-Reg folder")
    if d["tier"] == "With-Reg" and has_noreg:
        f.append("filename says NoReg but it's in the With-Reg folder")
    fl = file_lang(name)
    folder = d["lang"].lower()
    if fl and folder and re.match(r"^[a-z]{2}-", folder):
        ok = any(l == folder or (len(l) == 2 and folder.startswith(l + "-")) for l in fl)
        if not ok:
            f.append(f"filename language {'/'.join(sorted(fl))} doesn't match the {d['lang']} folder")
    a = aspect_of(name)
    if a and c.get("width") and (c["width"], c["height"]) != ASPECT[a]:
        f.append(f"named {a} but it is {c['width']}x{c['height']}")
    if c.get("nb_frames") and c["nb_frames"] != "120":
        f.append(f"{c['nb_frames']} frames long (the others are 120)")
    if d["sub"]:
        sl, dl = d["sub"].lower(), d["derivative"].lower()
        if "app" in re.split(r"[_\- ]", sl) and "app" not in dl:
            f.append(f"App card filed under {d['derivative']} (subfolder {d['sub']}), not App_Bugs")
        if "trypremiumfree" in sl.replace("_", "") and "premium" not in dl:
            f.append(f"Try Premium Free card filed under {d['derivative']} (subfolder {d['sub']}), not Try_Premium_Free")
        if d["tier"] == "No-Reg" and re.search(r"(?<!no)_reg(\b|_|$)", sl):
            f.append(f"Reg subfolder ({d['sub']}) inside the No-Reg folder")
        if d["tier"] == "With-Reg" and "noreg" in sl.replace("_", ""):
            f.append(f"NoReg subfolder ({d['sub']}) inside the With-Reg folder")
    return f


def headtail(p):
    h = hashlib.md5()
    try:
        with open(p, "rb") as fh:
            h.update(fh.read(1 << 20))
            fh.seek(-min(1 << 20, os.path.getsize(p)), 2)
            h.update(fh.read(1 << 20))
    except OSError:
        return None
    return h.hexdigest()


def main(out):
    cards = json.load(open(os.path.join(out, "cards2027.json")))
    old = json.load(open(os.path.join(out, "cardsold.json")))
    by_size = collections.defaultdict(list)
    for o in old:
        by_size[o["size"]].append(o["path"])
    need = {c["path"] for c in cards if c["size"] in by_size}
    need |= {p for c in cards if c["size"] in by_size for p in by_size[c["size"]]}
    print(len(need), "files to head/tail hash", flush=True)
    with ThreadPoolExecutor(16) as ex:
        order = sorted(need)
        ht = dict(zip(order, ex.map(headtail, order)))
    res = []
    cov = collections.defaultdict(lambda: collections.defaultdict(list))
    for c in cards:
        d = parse(c["path"])
        d["flags"] = flags_for(c, d)
        h = ht.get(c["path"])
        d["old_match"] = sorted(p.split("/Renders/")[1] for p in by_size.get(c["size"], []) if h and ht.get(p) == h)
        d["width"], d["height"], d["frames"], d["mtime"], d["path"] = c.get("width"), c.get("height"), c.get("nb_frames"), c["mtime"], c["path"]
        res.append(d)
        key = f"{d['family']}|{d['derivative']}|{d.get('pre','')}|{d['tier']}"
        asp = aspect_of(d["file"]) or "?"
        if "snapchat" in d["file"].lower():
            asp += " Snapchat"
        cov[key][d["lang"]].append(asp)
    # empty language folders
    empties = []
    for dirpath, dirs, files in os.walk(P2027):
        dirs[:] = [x for x in dirs if not x.startswith(".") and not any(s in x.lower() for s in ("zold", "zzdnu", "_template"))]
        base = os.path.basename(dirpath)
        parent = os.path.basename(os.path.dirname(dirpath))
        if parent in ("No_CR_Registered_Trademark", "With_CR_Registered_Trademark") and re.match(r"^[a-z]{2}-", base, re.I):
            movs = [f for f in files if f.lower().endswith(".mov") and not f.startswith(".")]
            if not movs and not any(dirs):
                empties.append(dirpath.split("/Renders/2027/")[1])
    json.dump(res, open(os.path.join(out, "checks.json"), "w"), indent=0)
    json.dump({"coverage": cov, "empty_lang_folders": sorted(empties)}, open(os.path.join(out, "coverage.json"), "w"), indent=0)
    print("flags:", sum(1 for r in res if r["flags"]), "same-as-old:", sum(1 for r in res if r["old_match"]), "empty folders:", len(empties))


if __name__ == "__main__":
    main(sys.argv[1])
