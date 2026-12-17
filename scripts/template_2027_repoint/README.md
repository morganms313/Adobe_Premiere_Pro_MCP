# template_2027_repoint

Repoints the CR Premiere template projects' CTA card items from the old
`Renders/<Family>/…` pack to the 2027 pack (`Renders/2027/<CTA>/<derivative>/…`),
offline, without opening Premiere. First run 2026-12-17.

1. `map2027.py <paths.txt>` — for each old card path (one per line, as extracted from a
   template's `<ActualMediaFilePath>`s), list 2027 candidates (same language, variant,
   aspect, SnapChat flag) and whether the bytes are identical.
2. `cmpcards.py <map.txt>` — spec + frame diff (whole frame, headline band, wordmark tail).
3. Build `map2027_<date>.tsv` (`old_abs<TAB>new_abs`); drop misfiles and ambiguous ones by hand.
4. `regcheck.py <cards…>` — ® detector (orange components; a small blob right of the
   wordmark's top edge = ®). `tailcrop.py <bin_dir> <out.png> <cards…>` — tail crops to eyeball.
5. `repoint2027.py <map.tsv> [--apply] <prproj…>` — rewrites matching `<Media>` blocks
   (FilePath, ActualMediaFilePath, RelativePath, Title) and renames matching `<Name>`s.
   Back the project up first; Premiere must not have it open. Then run
   `relink-lucid.py --dry-run` and `prproj_version.py` on it.

`retarget.py SRC DST OLD_MGT_DIR NEW_MGT_DIR` — write template copy SRC to path DST, moving
its `Motion Graphics Template Media` paths, `project.settings.lastknown*` and every
`<RelativePath>` to DST's folder. Used 2026-12-17 to restore the main MM template from the
Tools copy after it had reverted to its July content.
