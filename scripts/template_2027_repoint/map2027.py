import os, re, sys, json, subprocess
R="/Volumes/crunchyroll/mvo/01_Marketing Versioning Operations/_Resources/GFX/CR_Brand_SimpleCards/CR_Simplifed Cards/Renders"
N=os.path.join(R,"2027")
fam={"Coming_Soon":"COMING_SOON_[CR_LOGO]","Stream_Now":"STREAM_NOW_[CR_LOGO]","Subscribe_Now":"SUBSCRIBE_NOW[CR_LOGO]",
     "Watch_More":"WATCH_MORE[CR_LOGO]","Watch_Now":"WATCH_NOW_[CR LOGO]","Watch_On":"WATCH_ON[CR_LOGO]"}
paths=[l.strip() for l in open(sys.argv[1]) if "Simplifed Cards" in l]
out=[]
for p in paths:
    rel=p.split("/Renders/",1)[1]
    rel=os.path.normpath(rel)
    parts=rel.split("/")
    f,tier,lang,leaf,fn=parts[0],parts[1],parts[2],parts[3],parts[-1]
    app="App" in leaf
    snap="SnapChat" in fn or "Snapchat" in fn
    asp=re.search(r"_(16x9|1x1|9x16)(_Snapchat)?\.(mov|mp4)$",fn).group(1)
    base=os.path.join(N,fam[f])
    derivs=[d for d in os.listdir(base) if not d.startswith(".")]
    d=[x for x in derivs if (x=="App_Bugs") == app and x!="Try_Premium_Free" and x!="Pricing"]
    cands=[]
    for dd in d:
        t=os.path.join(base,dd,"No_CR_Registered_Trademark")
        if not os.path.isdir(t): continue
        for L in os.listdir(t):
            if L.lower()!=lang.lower(): continue
            for root,_,files in os.walk(os.path.join(t,L)):
                if "zOLD" in root or "zzOLD" in root.upper(): continue
                for x in files:
                    if not x.lower().endswith((".mov",".mp4")): continue
                    xs="snapchat" in x.lower()
                    if xs!=snap: continue
                    if not re.search(r"_%s(_Snapchat)?\.(mov|mp4)$"%asp,x,re.I): continue
                    cands.append(os.path.join(root,x))
    old=os.path.join(R,rel)
    oldsz=os.path.getsize(old) if os.path.exists(old) else None
    res=[]
    for c in cands:
        same=None
        if oldsz is not None and os.path.getsize(c)==oldsz:
            same = subprocess.run(["cmp","-s",old,c]).returncode==0
        else: same=False
        res.append((c.split("/2027/",1)[1], same))
    out.append({"old":rel,"cands":res})
for o in out:
    tag = "NONE" if not o["cands"] else ("SAME" if all(s for _,s in o["cands"]) and len(o["cands"])==1 else ("CHANGED" if len(o["cands"])==1 else "MULTI"))
    print(tag, "|", o["old"])
    for c,s in o["cands"]: print("     ->", "same" if s else "DIFF", c)
