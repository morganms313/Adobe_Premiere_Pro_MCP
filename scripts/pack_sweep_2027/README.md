# pack_sweep_2027

Whole-pack check of the 2027 CR card pack (`Renders/2027`), built 2026-12-18.
Reads only; never moves or renames anything on Lucid. Run in this order, all into one OUT_DIR:

1. `inventory.py OUT` — every 2027 `.mov` with ffprobe specs (`cards2027.json`), old-pack sizes (`cardsold.json`). ~10 min over Lucid the first time;
   a re-run into the same OUT reuses the specs of unchanged files (~25 s).
2. `build_badge_refs.py OUT/badge_refs` — official App Store / Google Play badges from `App_Store_Bugs/App_Logos_2026` as grayscale crops.
3. `checks.py OUT` — filename vs folder (language, Reg/NoReg, aspect, frames), App/TPF cards filed under the wrong version,
   coverage gaps, and old-pack copies (same size + md5 of first/last MiB).
4. `sweep.py OUT` — ® detection on every card (reuses `OUT/regsweep_YYYYMMDD[_HHMM].txt` for files unchanged since
   that sweep began) and badge matching on every App_Bugs card; saves a 4.0 s still per card in `OUT/stills/`.
   ~2 min with a warm cache, 12 jobs.
5. `report.py OUT XLSX` (needs openpyxl) — Summary / Fix list / Coverage / All cards workbook.

Badge matching is NCC against every library badge; zh-HANS/zh-HANT Apple badges are decided on the small-text line
(下载 vs 下載). Every non-OK badge call must be checked by eye: record false calls in `report.py` `BADGE_OK` and real ones'
wording in `BADGE_TEXT`. Known equal artwork: Google Spanish = Spanish-LATAM, Indonesian = Malaysian; Apple FR = FRCA.

Snapchat rule (2026-12-18): 9x16 Snapchat versions are only needed for App_Bugs cards. `report.py` lists
Snapchat files elsewhere as "not needed" and an App_Bugs language with no Snapchat version as a coverage gap.
