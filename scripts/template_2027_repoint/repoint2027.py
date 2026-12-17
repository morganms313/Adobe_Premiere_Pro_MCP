"""Repoint a CR template's CTA card items from the old Renders pack to the 2027 pack.
usage: repoint2027.py MAP.tsv [--apply] PRPROJ...   (MAP.tsv: old_abs<TAB>new_abs)"""
import gzip, os, re, sys, shutil
from xml.sax.saxutils import escape, unescape
args=sys.argv[1:]; mapf=args.pop(0); apply="--apply" in args; projs=[a for a in args if a!="--apply"]
M=[l.rstrip("\n").split("\t") for l in open(mapf) if l.strip() and not l.startswith("#")]
for o,n in M: assert os.path.exists(n), n
MEDIA=re.compile(r"<Media\b.*?</Media>", re.DOTALL)
for p in projs:
    raw=open(p,"rb").read(); gz=raw[:2]==b"\x1f\x8b"
    xml=(gzip.decompress(raw) if gz else raw).decode("utf-8","surrogateescape")
    pdir=os.path.dirname(os.path.abspath(p)); hits={}
    def fix(m):
        b=m.group(0)
        am=re.search(r"<ActualMediaFilePath>([^<]*)</ActualMediaFilePath>",b)
        if not am: return b
        cur=unescape(am.group(1))
        for o,n in M:
            if cur==o:
                hits[o]=hits.get(o,0)+1
                b=b.replace(escape(o),escape(n))
                rel=os.path.relpath(n,pdir)
                b=re.sub(r"<RelativePath>[^<]*</RelativePath>",lambda _:"<RelativePath>%s</RelativePath>"%escape(rel),b)
                b=b.replace("<Title>%s</Title>"%escape(os.path.basename(o)),"<Title>%s</Title>"%escape(os.path.basename(n)))
                return b
        return b
    new=MEDIA.sub(fix,xml)
    # rename bin items whose name is the old basename (only where the basename is unique to one mapping)
    renamed=0
    for o,n in M:
        if o not in hits: continue
        ob,nb=os.path.basename(o),os.path.basename(n)
        if ob==nb or sum(os.path.basename(x)==ob for x,_ in M)>1: continue
        new,c=re.subn(r"<Name>%s</Name>"%re.escape(escape(ob)),"<Name>%s</Name>"%escape(nb),new); renamed+=c
    left=[o for o,_ in M if escape(o) in new.replace("<MediaFileHistory","\x00")] # crude
    stray=[o for o,n in M if re.search(r"<(ActualMediaFilePath|FilePath)>%s<"%re.escape(escape(o)),new)]
    print(f"{p}\n   media blocks repointed: {sum(hits.values())} ({len(hits)}/{len(M)} mappings hit), item names changed: {renamed}, old paths still live: {len(stray)}")
    for s in stray: print("     STRAY", s)
    if apply and new!=xml:
        data=new.encode("utf-8","surrogateescape")
        open(p,"wb").write(gzip.compress(data) if gz else data)
        print("   WRITTEN")
