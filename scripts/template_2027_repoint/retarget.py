"""Write SRC project to DST path, retargeting folder-specific paths. usage: retarget.py SRC DST OLD_MGT_DIR NEW_MGT_DIR"""
import gzip, os, re, sys
from xml.sax.saxutils import escape, unescape
src,dst,om,nm=sys.argv[1:5]
x=gzip.open(src).read().decode("utf-8","surrogateescape")
n0=x.count(escape(om)); x=x.replace(escape(om),escape(nm))
ddir=os.path.dirname(dst)
x=re.sub(r"(<project\.settings\.lastknowngoodprojectpath>)[^<]*",lambda m:m.group(1)+escape(dst),x)
x=re.sub(r"(<project\.settings\.lastknownparentdirectorypathaboveprojectpath>)[^<]*",lambda m:m.group(1)+escape(os.path.dirname(ddir)),x)
cnt=[0,0]
def fix(m):
    b=m.group(0); a=None
    for t in ("ActualMediaFilePath","FilePath"):
        h=re.search(r"<%s>([^<]*)</%s>"%(t,t),b)
        if h and unescape(h.group(1)).startswith("/"): a=unescape(h.group(1)); break
    if not a: return b
    rel=os.path.relpath(a,ddir); cnt[0]+=1
    b2=re.sub(r"<RelativePath>[^<]*</RelativePath>",lambda _:"<RelativePath>%s</RelativePath>"%escape(rel),b)
    if b2!=b: cnt[1]+=1
    return b2
x=re.sub(r"<Media\b.*?</Media>",fix,x,flags=re.S)
outside=len(re.findall(r"<RelativePath>",re.sub(r"<Media\b.*?</Media>","",x,flags=re.S)))
open(dst,"wb").write(gzip.compress(x.encode("utf-8","surrogateescape")))
print(f"MGT path hits {n0}; media blocks {cnt[0]}, RelativePath changed in {cnt[1]}; RelativePath outside Media blocks: {outside}")
