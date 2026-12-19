#!/usr/bin/env python3
"""Per-card checks on the 2027 CR card pack.

sweep.py OUT_DIR [--limit N] [--only SUBSTR]
  reads  OUT_DIR/cards2027.json   (inventory.py)
         OUT_DIR/regsweep_*.txt   (earlier regcheck results: "REG|clean <path>")
         OUT_DIR/badge_refs/      (build_badge_refs.py)
  writes OUT_DIR/sweep.json and OUT_DIR/stills/<id>.jpg (4.0 s hold frame, half size)

Per card:
  reg      REG / clean. Reused from an earlier sweep when the path is listed there and the
           file has not changed since before that sweep (mtime before the date in the regsweep_ filename);
           otherwise detected here (same detector as template_2027_repoint/regcheck.py).
  badges   App_Bugs cards only: the badge row under the wordmark is found, split into its two
           badges, and each is ranked against every official badge by normalized
           cross-correlation (grayscale, resized to the crop).
"""
import os, sys, json, glob, subprocess, hashlib, argparse, time
import numpy as np
from PIL import Image
from scipy import ndimage
from concurrent.futures import ThreadPoolExecutor

# lang folder -> (Apple country code, Google language name)
EXPECT = {
    "ar-AE": ("AR", "Arabic-Saudi-Arabia"), "de-DE": ("DE", "German"), "en-US": ("US", "English"),
    "en-IN": ("US", "English"), "es-419": ("ESMX", "Spanish-LATAM"), "es-ES": ("ES", "Spanish"),
    "fr-FR": ("FR", "French"), "hi-IN": ("IN", "Hindi"), "id-ID": ("ID", "Indonesian"),
    "it-IT": ("IT", "Italian"), "ko-KR": ("KR", "Korean"), "ms-MY": ("MY", "Malaysian"),
    "pl-PL": ("PL", "Polish"), "pt-BR": ("PTBR", "Portuguese-Brazil"), "pt-PT": ("PTPT", "Portuguese-Portugal"),
    "ru-RU": ("RU", "Russian"), "ta-IN": ("IN-TA", "Tamil"), "te-IN": ("IN-TE", "Telugu"),
    "th-TH": ("TH", "Thai"), "vi-VN": ("VN", "Vietnamese"), "zh-HANS": ("CN(SC)", "Chinese-China"),
    "zh-HANT": ("HKTW(TC)", "Chinese-Taiwan"),
}
# badges whose artwork reads the same in the library (not a defect when swapped)
SAME = [{"google_Spanish", "google_Spanish-LATAM"}, {"google_Indonesian", "google_Malaysian"},
        {"apple_FR", "apple_FRCA"}]  # FR and FRCA Apple badges are the same artwork


def grab(p, t, w, h):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t), "-i", p, "-frames:v", "1",
                          "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
    if len(raw) < w * h * 3:
        return None
    return np.frombuffer(raw[:w * h * 3], np.uint8).reshape(h, w, 3)


def orange(f):
    r, g, b = f[..., 0].astype(int), f[..., 1].astype(int), f[..., 2].astype(int)
    return (r > 200) & (g > 60) & (g < 170) & (b < 80)


def reg_detect(f):
    m = orange(f)
    lab, n = ndimage.label(ndimage.binary_dilation(m, iterations=2))
    if n == 0:
        return None
    objs = ndimage.find_objects(lab); areas = ndimage.sum(m, lab, range(1, n + 1))
    big = [i for i in range(n) if areas[i] > 200]
    if not big:
        return None
    right = max(objs[i][1].stop for i in big)
    top = min(objs[i][0].start for i in big); bot = max(objs[i][0].stop for i in big)
    hgt = bot - top
    reg = [i for i in range(n) if 5 < areas[i] <= 200 and objs[i][1].start >= right - 2
           and objs[i][1].start < right + hgt * 0.6 and objs[i][0].start < top + hgt * 0.6]
    return "REG" if reg else "clean"


def find_badges(f):
    """Bounding boxes (x0,y0,x1,y1) of the store badges under the wordmark, left to right."""
    om = orange(f)
    # wordmark rows only: the Google Play logo has orange in it too, but only a few px per row
    ys = np.nonzero(om.sum(axis=1) > 60)[0]
    if len(ys) == 0:
        return []
    start = ys.max() + 8
    g = f[start:].astype(int).max(axis=2)
    m = g > 70
    rows = np.nonzero(m.any(axis=1))[0]
    if len(rows) == 0:
        return []
    # bands of rows (gaps <= 6 px); the first one at least 25 px tall is the badge row
    # (thin bands just under the wordmark are the "y" descender's anti-aliased edge)
    bands, cur = [], [rows[0]]
    for r in rows[1:]:
        if r - cur[-1] > 6:
            bands.append(cur); cur = [r]
        else:
            cur.append(r)
    bands.append(cur)
    # badges are the lowest outlined element. Take bands from the bottom up and keep the first
    # one holding at least one box with a badge outline (a lit top and bottom edge); this skips a
    # second text line under the wordmark (te-IN "లో") and a rating line under the badges (pt-BR).
    for band in reversed([b for b in bands if 25 <= b[-1] + 1 - b[0] <= 110]):
        y0, y1 = band[0], band[-1] + 1
        cols = np.nonzero(m[y0:y1].any(axis=0))[0]
        groups, cur = [], [cols[0]]
        for c in cols[1:]:
            if c - cur[-1] > 2:   # each badge's outline is unbroken, so any gap splits badges (some sit ~5 px apart)
                groups.append(cur); cur = [c]
            else:
                cur.append(c)
        groups.append(cur)
        boxes = []
        for gcols in groups:
            x0, x1 = gcols[0], gcols[-1] + 1
            if x1 - x0 < 60:
                continue
            sub = m[y0:y1, x0:x1]
            rr = np.nonzero(sub.any(axis=1))[0]
            top, bot = sub[rr[0]:rr[0] + 3].any(axis=0).mean(), sub[rr[-1] - 2:rr[-1] + 1].any(axis=0).mean()
            if top < 0.6 or bot < 0.6:
                continue  # no outline: text, not a badge
            boxes.append((int(x0), int(start + y0 + rr[0]), int(x1), int(start + y0 + rr[-1] + 1)))
        if boxes:
            return boxes
    return []


_REFS = None
def refs(ref_dir):
    global _REFS
    if _REFS is None:
        _REFS = {os.path.basename(p)[:-4]: Image.open(p).convert("L") for p in glob.glob(os.path.join(ref_dir, "*.png"))}
    return _REFS


def ncc(a, b):
    a = a - a.mean(); b = b - b.mean()
    d = np.sqrt((a * a).sum() * (b * b).sum())
    return float((a * b).sum() / d) if d else 0.0


def rank_badge(crop, ref_dir):
    c = np.asarray(crop.convert("L"), float)
    out = []
    for name, im in refs(ref_dir).items():
        r = np.asarray(im.resize(crop.size, Image.LANCZOS), float)
        out.append((ncc(c, r), name))
    out.sort(reverse=True)
    return out


def zh_glyph(crop, ref_dir):
    """NCC of the badge's lower text line (where 下载/下載 sits) against the SC and TC refs."""
    def region(im):
        w, h = im.size
        return np.asarray(im.convert("L").crop((int(w * .28), int(h * .58), int(w * .62), int(h * .95))), float)
    c = region(crop)
    out = []
    for name in ("apple_CN(SC)", "apple_HKTW(TC)"):
        r = refs(ref_dir)[name].resize(crop.size, Image.LANCZOS)
        out.append(ncc(c, region(r)))
    return out


def same(a, b):
    return a == b or any(a in s and b in s for s in SAME)


def badge_verdict(lang, ranked):
    """ranked: list of (score,name). Returns dict."""
    exp = EXPECT.get(lang)
    best_s, best = ranked[0]
    kind = "apple" if best.startswith("apple_") else "google"
    res = {"kind": kind, "best": best, "best_score": round(best_s, 3),
           "runner": ranked[1][1], "runner_score": round(ranked[1][0], 3)}
    if not exp:
        res["verdict"] = "NO EXPECTATION"; return res
    want = f"apple_{exp[0]}" if kind == "apple" else f"google_{exp[1]}"
    ws = next((s for s, n in ranked if n == want), None)
    res["expected"] = want; res["expected_score"] = round(ws, 3) if ws is not None else None
    if same(best, want):
        res["verdict"] = "OK"
    elif ws is not None and best_s - ws < 0.02:
        res["verdict"] = "CLOSE"   # look at it
    else:
        res["verdict"] = "WRONG"
    return res


def card_id(p):
    return hashlib.md5(p.encode()).hexdigest()[:12]


def work(card, cache, out, ref_dir):
    p = card["path"]
    res = {"path": p}
    if not os.path.exists(p):
        res["error"] = "gone"; return res
    w, h = card.get("width"), card.get("height")
    if not w:
        res["error"] = card.get("error", "no video stream"); return res
    rel = p.split("/Renders/2027/")[-1]
    parts = rel.split("/")
    is_app = len(parts) > 1 and parts[1] == "App_Bugs"
    cached = cache.get(p)
    reuse = cached is not None and card["mtime"] < cached[1]
    hold = grab(p, 4.0, w, h)
    if hold is None:
        res["error"] = "decode failed"; return res
    Image.fromarray(hold).resize((w // 2, h // 2)).save(os.path.join(out, "stills", card_id(p) + ".jpg"), quality=85)
    if reuse:
        res["reg"] = cached[0]; res["reg_src"] = f"earlier sweep {cached[2]}"
    else:
        best = None
        for t in (2.5, 3.5, 4.5):
            f = grab(p, t, w, h)
            if f is None:
                continue
            r = reg_detect(f)
            if r == "REG":
                best = "REG"; break
            best = best or r
        res["reg"] = best or "no wordmark found"; res["reg_src"] = "checked 2026-12-18"
    if is_app:
        boxes = find_badges(hold)
        res["badge_boxes"] = boxes
        lang = parts[3] if len(parts) > 4 else None
        bl = []
        img = Image.fromarray(hold)
        for b in boxes:
            crop = img.crop(b)
            v = badge_verdict(lang, rank_badge(crop, ref_dir))
            if lang in ("zh-HANS", "zh-HANT") and v["kind"] == "apple":
                # 下载 (SC) vs 下載 (TC): whole-badge scores tie, so compare the small-text line only
                sc, tc = zh_glyph(crop, ref_dir)
                v["zh_glyph"] = "SC" if sc > tc else "TC"
                v["zh_margin"] = round(abs(sc - tc), 3)
                want = "SC" if lang == "zh-HANS" else "TC"
                v["verdict"] = "OK" if v["zh_glyph"] == want else "WRONG"
                v["best"] = "apple_CN(SC)" if v["zh_glyph"] == "SC" else "apple_HKTW(TC)"
            bl.append(v)
        res["badges"] = bl
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out"); ap.add_argument("--limit", type=int); ap.add_argument("--only")
    ap.add_argument("--jobs", type=int, default=12)
    a = ap.parse_args()
    cards = json.load(open(os.path.join(a.out, "cards2027.json")))
    if a.only:
        cards = [c for c in cards if a.only in c["path"]]
    if a.limit:
        cards = cards[:a.limit]
    # regsweep_YYYYMMDD[_HHMM].txt: results valid for files not modified since that sweep began
    cache = {}
    for f in sorted(glob.glob(os.path.join(a.out, "regsweep_*.txt"))):
        stamp = os.path.basename(f)[9:-4]
        cutoff = time.mktime(time.strptime(stamp, "%Y%m%d_%H%M" if "_" in stamp else "%Y%m%d"))
        for line in open(f):
            v, _, p = line.rstrip("\n").partition(" ")
            if v in ("REG", "clean"):
                cache[p] = (v, cutoff, stamp)
    os.makedirs(os.path.join(a.out, "stills"), exist_ok=True)
    ref_dir = os.path.join(a.out, "badge_refs")
    refs(ref_dir)
    done = 0
    results = []
    with ThreadPoolExecutor(a.jobs) as ex:
        for r in ex.map(lambda c: work(c, cache, a.out, ref_dir), cards):
            results.append(r); done += 1
            if done % 200 == 0:
                print(done, "/", len(cards), flush=True)
    name = "sweep.json" if not (a.only or a.limit) else "sweep_partial.json"
    json.dump(results, open(os.path.join(a.out, name), "w"), indent=0)
    print("wrote", name, len(results))


if __name__ == "__main__":
    main()
