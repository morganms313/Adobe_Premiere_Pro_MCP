#!/usr/bin/env python3
"""Build the 2027 card pack check workbook from inventory.py / checks.py / sweep.py output.

report.py OUT_DIR XLSX_PATH   (needs openpyxl + Pillow)

Badge calls that were checked by eye and found fine are listed in BADGE_OK; the wording of the
real ones is in BADGE_TEXT (keyed by language and the closest library badge).
"""
import os, sys, json, time, hashlib, collections, io
from PIL import Image
from openpyxl import Workbook
from openpyxl.drawing.image import Image as XLImage
from openpyxl.styles import Font, Alignment, PatternFill
from openpyxl.utils import get_column_letter

# eyeballed 2026-12-18: card reads "DISPONIBLE SUR" = the library's French badge; the matcher just ranked PT-BR higher
BADGE_OK = {("fr-FR", "google_Portuguese-Brazil")}
BADGE_TEXT = {
    ("zh-HANT", "google_Danish"): "Google Play badge reads 在此下載; the 2026 badge library's Chinese-Taiwan badge reads 立即下載",
    ("ru-RU", "google_English"): "Google Play badge reads СКАЧАТЬ ИЗ; the 2026 badge library's Russian badge reads ДОСТУПНО В",
    ("ru-RU", "google_Turkish"): "Google Play badge reads СКАЧАТЬ ИЗ; the 2026 badge library's Russian badge reads ДОСТУПНО В",
    ("id-ID", "apple_US"): "English App Store badge (\"Download on the\"); the Indonesian badge reads \"Download di\"",
    ("id-ID", "google_English"): "English Google Play badge (\"GET IT ON\"); the Indonesian badge reads \"DAPATKAN DI\"",
    ("id-ID", "apple_BG"): "App Store badge reads \"Unduh Di\"; the 2026 badge library's Indonesian badge reads \"Download di\"",
}
SEVERITY = ["® on a No-Reg card", "No ® on a With-Reg card", "Store badge wording", "Only one store badge", "Wrong folder",
            "Filename vs folder", "Snapchat version not needed"]
HDR = Font(bold=True, color="FFFFFF"); HFILL = PatternFill("solid", fgColor="333333")
WRAP = Alignment(wrap_text=True, vertical="top", horizontal="left")


def is_snap(name):
    return "snapchat" in name.lower()


def is_app_file(name):
    return "app" in [t.lower() for t in name.rsplit(".", 1)[0].replace("-", "_").split("_")]


def snap_not_needed(c):
    """Snapchat versions are only needed for App_Bugs cards. An App card misfiled under another
    version is reported as a misfile instead, so it is not counted here."""
    return is_snap(c["file"]) and c["derivative"] != "App_Bugs" and not is_app_file(c["file"])


def rel(p):
    return p.split("/Renders/2027/")[1]


def sid(p):
    return hashlib.md5(p.encode()).hexdigest()[:12]


def header(ws, cols, widths):
    ws.append(cols)
    for i, w in enumerate(widths, 1):
        c = ws.cell(row=1, column=i); c.font = HDR; c.fill = HFILL
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"


def thumb(out, p, h=110):
    f = os.path.join(out, "stills", sid(p) + ".jpg")
    if not os.path.exists(f):
        return None
    im = Image.open(f)
    im = im.resize((max(1, int(im.width * h / im.height)), h))
    b = io.BytesIO(); im.save(b, "PNG"); b.seek(0)
    x = XLImage(b); x.width, x.height = im.width, im.height
    return x


def main(out, xlsx):
    meta = json.load(open(os.path.join(out, "meta.json")))
    checks = {c["path"]: c for c in json.load(open(os.path.join(out, "checks.json")))}
    sweep = {s["path"]: s for s in json.load(open(os.path.join(out, "sweep.json")))}
    cov = json.load(open(os.path.join(out, "coverage.json")))
    issues = []  # (issue type, path, detail)
    gone = []
    for p, c in checks.items():
        s = sweep.get(p, {})
        if s.get("error") == "gone":
            gone.append(p); continue
        tier = c["tier"]
        if c["family"] == "SIMPLE_BUMPER":
            continue  # 3-second bumper, not a CTA card
        reg = s.get("reg")
        if tier == "No-Reg" and reg == "REG":
            d = "The ® shows after the Crunchyroll wordmark, but the card is in No_CR_Registered_Trademark"
            if snap_not_needed(c):
                d += ". It's a Snapchat version outside App_Bugs, so it may just need removing rather than fixing"
            issues.append(("® on a No-Reg card", p, d))
        if tier == "With-Reg" and reg == "clean":
            issues.append(("No ® on a With-Reg card", p, "No ® after the wordmark, but the card is in With_CR_Registered_Trademark (and named Reg)"))
        for f in c["flags"]:
            if f.startswith("72 frames"):
                continue
            kind = "Wrong folder" if "filed under" in f or "subfolder (" in f else "Filename vs folder"
            issues.append((kind, p, f))
        if snap_not_needed(c) and tier:
            issues.append(("Snapchat version not needed", p, "Snapchat versions are only needed for App_Bugs cards"))
        lang = c["lang"]
        bs = s.get("badges")
        if bs is not None:
            kinds = [b["kind"] for b in bs]
            if len(bs) == 1:
                issues.append(("Only one store badge", p, "Only the " + ("App Store" if kinds[0] == "apple" else "Google Play") + " badge is on the card"))
            for b in bs:
                if b["verdict"] == "OK" or (lang, b["best"]) in BADGE_OK:
                    continue
                txt = BADGE_TEXT.get((lang, b["best"]), f"{'App Store' if b['kind']=='apple' else 'Google Play'} badge looks closest to the library's {b['best'].split('_',1)[1]} badge, not {b.get('expected','?').split('_',1)[-1]}")
                issues.append(("Store badge wording", p, txt))
    # No-Reg missing where With-Reg exists
    fams = collections.defaultdict(dict)
    for k, langs in cov["coverage"].items():
        fam, der, pre, tier = k.split("|")
        fams[(fam, der, pre)][tier] = {l for l in langs if l}
    gaps = []
    for (fam, der, pre), t in sorted(fams.items()):
        n, w = t.get("No-Reg", set()), t.get("With-Reg", set())
        nl, wl = {x.lower() for x in n}, {x.lower() for x in w}
        for l in sorted(w):
            if l.lower() not in nl:
                gaps.append((fam, der, l, "Has a With-Reg card but no No-Reg card"))
        for l in sorted(n):
            if l.lower() not in wl:
                gaps.append((fam, der, l, "Has a No-Reg card but no With-Reg card"))
        case = sorted({x for x in n | w if x.lower() in nl & wl and (x not in n or x not in w)})
        if case:
            gaps.append((fam, der, ", ".join(case), "Same language folder spelled differently in the two trademark folders"))
    for k, langs in cov["coverage"].items():
        fam, der, pre, tier = k.split("|")
        for l, a in langs.items():
            base = {x.split()[0] for x in a}
            miss = [x for x in ("16x9", "1x1", "9x16") if x not in base]
            if der == "App_Bugs" and not any("Snapchat" in x for x in a):
                miss.append("9x16 Snapchat (App cards need one)")
            if miss and l and fam != "SIMPLE_BUMPER":
                gaps.append((fam, der, l, f"{tier}: missing {', '.join(miss)}"))

    prio = lambda g: (0 if "no No-Reg" in g[3] else 1 if "missing" in g[3] else 2 if "spelled" in g[3] else 3)
    gaps.sort(key=lambda g: (prio(g), g[0], g[1], g[2]))

    wb = Workbook()
    # ---- Summary
    ws = wb.active; ws.title = "Summary"
    cnt = collections.Counter(i[0] for i in issues)
    cards = [c for p, c in checks.items() if p not in gone]
    same_old = sum(1 for c in cards if c["old_match"])
    lines = [
        ["2027 CR end card pack check"],
        [f"Pack read at {meta['swept_at']} (Renders/2027 on the MVO filespace). Files moved after that are not reflected."],
        [""],
        ["Cards checked", len(cards)],
        ["App_Bugs cards with store badges checked", sum(1 for c in cards if sweep.get(c['path'], {}).get('badges') is not None)],
        ["Cards that are the same file as one in the old pack (copied, not re-rendered)", same_old],
        [""],
        ["Issues found", "Files"],
    ] + [[k, cnt[k]] for k in SEVERITY if cnt.get(k)] + [
        ["Coverage gaps (see Coverage tab)", len(gaps)],
        [""],
        ["What each check means"],
        ["® on a No-Reg card", "The registered-trademark mark is visible after the wordmark on a card filed as No-Reg."],
        ["No ® on a With-Reg card", "A card filed (and named) as Reg shows no ®."],
        ["Store badge wording", "The App Store / Google Play badges were compared with the official 2026 badge library (_Resources/GFX/App_Store_Bugs/App_Logos_2026) for the card's language. Every flagged badge was looked at by eye."],
        ["Only one store badge", "An App_Bugs card that carries only one of the two store badges."],
        ["Filename vs folder", "The language or Reg/NoReg in the filename disagrees with the folder it sits in."],
        ["Wrong folder", "App or Try Premium Free cards filed under a different card version."],
        ["Snapchat version not needed", "Snapchat versions are only needed for App_Bugs cards, so Snapchat files under the standard or Try Premium Free versions are extras. (App cards misfiled under another version are listed as Wrong folder instead.) An App_Bugs language with no Snapchat version is listed on the Coverage tab."],
        ["Old pack", "Same byte size and identical start and end of file as a card in the old Renders folders."],
        [""],
        ["Not flagged", "fr-FR Google Play badges read DISPONIBLE SUR, which matches the library. France and French-Canada App Store badges are the same artwork. Simple Bumper files are 3-second bumpers and were skipped."],
    ]
    if gone:
        lines += [[""], [f"{len(gone)} files moved or were deleted while the check ran (not reported)", "\n".join(rel(g) for g in gone)]]
    for l in lines:
        ws.append(l)
    ws["A1"].font = Font(bold=True, size=14)
    ws.column_dimensions["A"].width = 62; ws.column_dimensions["B"].width = 110
    for row in ws.iter_rows():
        for c in row:
            c.alignment = WRAP

    # ---- Fix list (grouped)
    ws = wb.create_sheet("Fix list")
    header(ws, ["Issue", "CTA", "Version", "Trademark folder", "Language", "Files", "What's wrong", "Folder", "Example"],
           [24, 30, 24, 14, 10, 34, 60, 70, 40])
    groups = collections.OrderedDict()
    order = SEVERITY
    for kind in order:
        for k, p, d in issues:
            if k != kind:
                continue
            c = checks[p]
            if k == "Only one store badge":   # same story across many CTAs: one row per language
                key = (k, "", "App_Bugs", "both", c["lang"], d)
            elif k == "Snapchat version not needed":   # one row per CTA version and trademark folder
                key = (k, c["family"], c["derivative"], c["tier"], "", d)
            else:
                key = (k, c["family"], c["derivative"], c["tier"], c["lang"], d)
            groups.setdefault(key, []).append(p)
    r = 2
    for (k, fam, der, tier, lang, d), ps in groups.items():
        if k == "Snapchat version not needed":
            lang = ", ".join(sorted({checks[x]["lang"] for x in ps}))
            files = "\n".join(sorted(os.path.basename(x) for x in ps))
            folder = os.path.dirname(os.path.dirname(rel(ps[0]))) + "/<lang>"
        elif k == "Only one store badge":
            fams_ = sorted({checks[x]["family"] for x in ps})
            fam = "\n".join(fams_)
            files = f"{len(ps)} files (every size, both trademark folders) - full list on the All cards tab"
            folder = "<CTA>/App_Bugs/<No_ or With_CR_Registered_Trademark>/" + lang
        else:
            files = "\n".join(sorted(os.path.basename(x) for x in ps))
            folder = os.path.dirname(rel(ps[0]))
        ws.append([k, fam, der, tier, lang, files, d, folder])
        img = thumb(out, ps[0])
        if img:
            ws.add_image(img, f"I{r}")
            ws.row_dimensions[r].height = max(90, 15 * len(ps))
        for c in ws[r]:
            c.alignment = WRAP
        r += 1

    # ---- Coverage
    ws = wb.create_sheet("Coverage")
    header(ws, ["CTA", "Version", "Language", "Gap"], [34, 28, 24, 70])
    for g in gaps:
        ws.append(list(g))
    ws.append([]); ws.append([f"{len(cov['empty_lang_folders'])} language folders in the pack are empty (placeholders); not listed."])

    # ---- All cards
    ws = wb.create_sheet("All cards")
    header(ws, ["CTA", "Version", "Trademark folder", "Language", "File", "Size", "Frames", "®", "Store badges",
                "Same file as old pack", "Notes", "Modified", "Path (under Renders/2027)"],
           [30, 24, 14, 10, 52, 11, 7, 8, 40, 60, 50, 17, 90])
    issue_by = collections.defaultdict(list)
    for k, p, d in issues:
        issue_by[p].append(f"{k}: {d}")
    for p, c in sorted(checks.items(), key=lambda x: rel(x[0])):
        if p in gone:
            continue
        s = sweep.get(p, {})
        bs = s.get("badges")
        if bs is None:
            btxt = ""
        else:
            names = []
            for b in bs:
                ok = b["verdict"] == "OK" or (c["lang"], b["best"]) in BADGE_OK
                names.append(("App Store" if b["kind"] == "apple" else "Google Play") + (" OK" if ok else " CHECK"))
            btxt = ", ".join(names)
        notes = issue_by.get(p, [])
        if c["sub"]:
            notes.append(f"subfolder: {c['sub']}")
        ws.append([c["family"], c["derivative"], c["tier"] or c.get("pre", ""), c["lang"], c["file"],
                   f"{c['width']}x{c['height']}", c["frames"],
                   {"REG": "®", "clean": "none"}.get(s.get("reg"), s.get("reg") or s.get("error", "")),
                   btxt, "\n".join(c["old_match"]), "\n".join(notes),
                   time.strftime("%Y-%m-%d %H:%M", time.localtime(c["mtime"])), rel(p)])
    ws.auto_filter.ref = ws.dimensions
    wb.properties.creator = "Morgan Starling"
    wb.save(xlsx)
    print("issues", dict(cnt), "groups", len(groups), "gaps", len(gaps), "gone", len(gone))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
