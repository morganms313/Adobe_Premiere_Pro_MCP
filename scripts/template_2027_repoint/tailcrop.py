import sys, subprocess, numpy as np
from scipy import ndimage
sys.path.insert(0, sys.argv[1]); from regcheck import frame
out=sys.argv[2]; tiles=[]
for i,p in enumerate(sys.argv[3:]):
    f=frame(p,3.5); r,g,b=f[...,0],f[...,1],f[...,2]
    m=(r>200)&(g>60)&(g<170)&(b<80)
    lab,n=ndimage.label(ndimage.binary_dilation(m,iterations=2))
    objs=ndimage.find_objects(lab); areas=ndimage.sum(m,lab,range(1,n+1))
    big=[k for k in range(n) if areas[k]>200]
    top=min(objs[k][0].start for k in big); bot=max(objs[k][0].stop for k in big); right=max(objs[k][1].stop for k in big)
    h=bot-top; y0=max(0,top-h//3); x0=max(0,right-int(h*1.2)); crop=f[y0:y0+int(h*1.5), x0:x0+int(h*1.8)].astype(np.uint8)
    # resize to 120x100 nearest
    H,W=crop.shape[:2]; yi=(np.arange(100)*H/100).astype(int); xi=(np.arange(120)*W/120).astype(int)
    t=crop[yi][:,xi]; t[:,-2:]=128; t[-2:,:]=128; tiles.append(t)
while len(tiles)%9: tiles.append(np.zeros_like(tiles[0]))
rows=[np.hstack(tiles[i:i+9]) for i in range(0,len(tiles),9)]
img=np.vstack(rows); h,w=img.shape[:2]
subprocess.run(["ffmpeg","-v","error","-y","-f","rawvideo","-pix_fmt","rgb24","-s",f"{w}x{h}","-i","-",out],input=img.tobytes())
