#!/usr/bin/env python3
"""Render the official App Store / Google Play badges into grayscale reference crops.

build_badge_refs.py OUT_DIR -> OUT_DIR/apple_<CODE>.png, OUT_DIR/google_<Language>.png
Apple: the black-lockup SVG per country code (Preferred_Badge first), rendered with qlmanage
on a white canvas, cropped to the badge (pixels < 200). Google: the color PNG, cropped to
non-transparent pixels and flattened on black (the cards show it on black).
"""
import os, sys, glob, subprocess, tempfile
import numpy as np
from PIL import Image

LIB = "/Volumes/crunchyroll/mvo/01_Marketing Versioning Operations/_Resources/GFX/App_Store_Bugs/App_Logos_2026"

def pick_svg(code_dir):
    svgs = [p for p in glob.glob(os.path.join(glob.escape(code_dir), "**", "*.svg"), recursive=True)]
    blk = [p for p in svgs if "blk" in os.path.basename(p).lower() or "black" in p.lower()]
    pref = [p for p in blk if "Preferred" in p]
    return (pref or blk or svgs or [None])[0]

def crop_badge_white_canvas(img):
    a = np.asarray(img.convert("L"))
    ys, xs = np.nonzero(a < 200)
    return img.convert("L").crop((xs.min(), ys.min(), xs.max() + 1, ys.max() + 1))

def main(out):
    os.makedirs(out, exist_ok=True)
    tmp = tempfile.mkdtemp()
    for code_dir in sorted(glob.glob(os.path.join(glob.escape(LIB), "Apple", "Download-on-the-App-Store", "*"))):
        code = os.path.basename(code_dir)
        svg = pick_svg(code_dir)
        if not svg:
            print("no svg", code); continue
        subprocess.run(["qlmanage", "-t", "-s", "1200", "-o", tmp, svg], capture_output=True)
        png = os.path.join(tmp, os.path.basename(svg) + ".png")
        if not os.path.exists(png):
            print("render failed", code); continue
        crop_badge_white_canvas(Image.open(png)).save(os.path.join(out, f"apple_{code}.png"))
    for p in sorted(glob.glob(os.path.join(glob.escape(LIB), "Google", "Get it on Google Play Badges", "Digital", "png", "*.png"))):
        lang = os.path.basename(p).split("_color_")[-1][:-4].strip("_ ").replace(" (4)", "")
        im = Image.open(p).convert("RGBA")
        bg = Image.new("RGBA", im.size, (0, 0, 0, 255)); bg.alpha_composite(im)
        a = np.asarray(im)[..., 3]
        ys, xs = np.nonzero(a > 20)
        bg.convert("L").crop((xs.min(), ys.min(), xs.max() + 1, ys.max() + 1)).save(os.path.join(out, f"google_{lang}.png"))
    print(len(os.listdir(out)), "refs")

if __name__ == "__main__":
    main(sys.argv[1])
