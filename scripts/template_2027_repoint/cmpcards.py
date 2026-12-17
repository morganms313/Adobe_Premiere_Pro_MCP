import subprocess, sys, re, os, numpy as np
R="/Volumes/crunchyroll/mvo/01_Marketing Versioning Operations/_Resources/GFX/CR_Brand_SimpleCards/CR_Simplifed Cards/Renders"
def probe(p):
    o=subprocess.run(["ffprobe","-v","error","-select_streams","v:0","-show_entries","stream=codec_name,width,height,r_frame_rate,nb_frames","-of","csv=p=0",p],capture_output=True,text=True).stdout.strip()
    return o
def frame(p,w,h,t=3.0):
    raw=subprocess.run(["ffmpeg","-v","error","-ss",str(t),"-i",p,"-frames:v","1","-f","rawvideo","-pix_fmt","gray","-"],capture_output=True).stdout
    return np.frombuffer(raw,dtype=np.uint8).reshape(h,w).astype(float)
cur=None
for line in open(sys.argv[1]):
    if line.startswith(("SAME","CHANGED","MULTI","NONE")):
        cur=line.split("|",1)[1].strip(); continue
    m=re.match(r"\s+-> (same|DIFF) (.*)",line)
    if not m or m.group(1)=="same": continue
    new=os.path.join(R,"2027",m.group(2).strip()); old=os.path.join(R,cur)
    po,pn=probe(old),probe(new)
    _,w,h,_,_=pn.split(",")[:5] if pn.count(",")>=4 else (0,0,0,0,0)
    w,h=int(w),int(h)
    try:
        a=frame(old,w,h); b=frame(new,w,h)
        full=np.abs(a-b).mean()
        # headline band = top 40% ; wordmark tail = right part of the middle band
        hb=np.abs(a[:int(h*0.4)]-b[:int(h*0.4)]).mean()
        tail=np.abs(a[int(h*0.35):int(h*0.65), int(w*0.72):int(w*0.9)]-b[int(h*0.35):int(h*0.65), int(w*0.72):int(w*0.9)]).mean()
    except Exception as e:
        full=hb=tail=-1
    flag="" if (po==pn and full<1.0) else "  <<<"
    print(f"{full:6.2f} head{hb:6.2f} tail{tail:6.2f} | {po} -> {pn} | {cur.split('/')[-1]} -> {m.group(2).split('/')[-1]}{flag}")
