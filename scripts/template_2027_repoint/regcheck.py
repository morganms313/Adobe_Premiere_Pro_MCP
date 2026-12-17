# Detect a ® after the Crunchyroll wordmark: orange components; ® = small component
# to the right of the largest wordmark component, near its top edge.
import subprocess, sys, numpy as np
from scipy import ndimage
def frame(p, t):
    pr=subprocess.run(["ffprobe","-v","error","-select_streams","v:0","-show_entries","stream=width,height","-of","csv=p=0",p],capture_output=True,text=True).stdout.split()[0]
    w,h=map(int,pr.split(",")[:2])
    raw=subprocess.run(["ffmpeg","-v","error","-ss",str(t),"-i",p,"-frames:v","1","-f","rawvideo","-pix_fmt","rgb24","-"],capture_output=True).stdout
    return np.frombuffer(raw,np.uint8).reshape(h,w,3).astype(int)
def check(p):
    best=None
    for t in (2.5,3.5,4.5):
        f=frame(p,t); r,g,b=f[...,0],f[...,1],f[...,2]
        m=(r>200)&(g>60)&(g<170)&(b<80)
        lab,n=ndimage.label(ndimage.binary_dilation(m,iterations=2))
        if n==0: continue
        objs=ndimage.find_objects(lab); areas=ndimage.sum(m,lab,range(1,n+1))
        # wordmark row: components overlapping vertically with the largest letter component
        big=[i for i in range(n) if areas[i]>200]
        if not big: continue
        ys=[objs[i][0] for i in big]; xs=[objs[i][1] for i in big]
        right=max(x.stop for x in xs); top=min(y.start for y in ys); bot=max(y.stop for y in ys)
        hgt=bot-top
        reg=[i for i in range(n) if 5<areas[i]<=200 and objs[i][1].start>=right-2 and objs[i][1].start<right+hgt*0.6 and objs[i][0].start<top+hgt*0.6]
        res=("REG" if reg else "clean")
        best=res if best!="REG" else best
    return best
if __name__=='__main__':
    for p in sys.argv[1:]:
        print(check(p), p)
