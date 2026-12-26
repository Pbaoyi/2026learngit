"""Optional calibrated projection of small, manually selected input regions."""
import cv2
import numpy as np
import torch
from .backend import gpu
from .geometry import fit_plane

auto_deploy = False

def local(uv,region):
    x,y,w,h,deg=region
    t=np.deg2rad(deg);c,s=np.cos(t),np.sin(t)
    u,v=uv[...,0]-x,uv[...,1]-y
    return ((u*c+v*s)/w)**4+((v*c-u*s)/h)**4

def build_charts(m, anchors):
    charts=[]
    for j,label,*region in anchors:
        if not (isinstance(j,int) and 0 <= j < len(m.V)):
            raise ValueError("Chart source must index an input view")
        if len(region) != 5 or min(region[2:4]) <= 0 or not np.isfinite(region).all():
            raise ValueError("Invalid chart region")
        S=m.side
        x,y,w,h,deg=region
        d=int(np.ceil((w+h)*S))+12
        i0=(int(x*S)-d)//2*2;i1=i0+2*d
        t0=(int(y*S)-d)//2*2;t1=t0+2*d
        i0,t0=max(i0,0),max(t0,0)
        i1,t1=min(i1,S),min(t1,S)
        if i1<=i0 or t1<=t0: raise ValueError("Chart outside input image")
        z=m.sync[j][t0//2:t1//2,i0//2:i1//2].float().cpu().numpy()
        b,a=np.mgrid[t0//2:t1//2,i0//2:i1//2]
        uv=np.stack([a+.5,b+.5],-1)/(S/2)
        support=(local(uv,region)<.65)&(z[:,:,1]>.95)&(z[:,:,5]>.9)&(z[:,:,0]>0)
        if label=='footbed':
            support&=(z[:,:,2]-z[:,:,3]>.055)
        lens=float(m.K[0,0])
        xyz=np.concatenate([(uv[support]-.5)/lens,np.ones((support.sum(),1))],1)
        pts=xyz*z[support,0:1]
        beta,mad=fit_plane(pts,float(m.dist))
        rgb=m.tex[j][t0:t1,i0:i1].cpu().numpy().copy()
        # Suppress source regions off the plane, including foreground occluders.
        Y,X=np.mgrid[t0:t1,i0:i1]
        uv=np.stack([X+.5,Y+.5],-1)/S
        proj=np.concatenate([(uv-.5)/lens,np.ones((*X.shape,1))],2)
        dist0=np.abs(1/(proj@beta).clip(.01)-z[Y//2-t0//2,X//2-i0//2,0])/float(m.dist)
        agreement=np.clip((.045-dist0)/.024,0,1)
        agreement*=np.clip((1.58-local(uv,region))/.32,0,1)
        rgb[:,:,3]=(rgb[:,:,3]*agreement).round().astype(np.uint8)
        rgb[rgb[:,:,3]==0]=0

        info=dict(label=label,index=j,roi=region,origin=[i0,t0],side=S,
                  plane=beta.tolist(),V=m.V[j].cpu().tolist(),focal=lens,n=len(pts),mad=mad)
        charts.append((info,rgb))
    return charts

def apply_charts(m,V,K,depth,alpha,model):
    coverage=torch.zeros_like(alpha)
    out=model.clone()
    h,w=model.shape[:2]
    if not m.charts:return out,coverage
    pose=V.inverse().cpu().numpy().astype(float)
    view=K.cpu().numpy().astype(float)
    for info,rgba in m.charts:
        x,y,r,s,ang=info['roi']
        kind=info['label']
        n=np.array(info['plane']);lens=info['focal'];S=info['side']
        T=np.array(info['V'])@pose;C=T[:3,3];R=T[:3,:3]
        center=np.array([(x-.5)/lens,(y-.5)/lens,1.])
        center=center/(center@n)
        cosine=lambda a,b:(a@b)/np.linalg.norm(a)/np.linalg.norm(b)
        look=cosine(center,center-C)
        facing=cosine(n,center-C)
        if look<.46 or facing<.17 or (R.T@(center-C))[2]<.01:continue
        # Inverse homography, calibrated pixel centres. Works with off-axis ROI cameras.
        ks=np.array([[lens,0,.5],[0,lens,.5],[0,0,1.]])
        B=R@np.linalg.inv(view)
        H=ks@((1-n@C)*B+np.outer(C,n@B))
        a=np.deg2rad(ang)
        bbox=np.array([[i*r,t*s] for i in (-1,1) for t in (-1,1)])@np.array([[np.cos(a),np.sin(a)],[-np.sin(a),np.cos(a)]])
        corners=np.c_[(bbox+[x,y]),np.ones(4)]@np.linalg.inv(H).T
        if corners[:,2].min()<=0:continue
        bounds=corners[:,:2]/corners[:,2:]
        lo=np.maximum([0,0],np.floor(bounds.min(0)-8)).astype(int)
        hi=np.minimum([w,h],np.ceil(bounds.max(0)+8)).astype(int)
        if min(hi-lo)<12:continue
        sl=np.s_[lo[1]:hi[1],lo[0]:hi[0]]
        Y,X=np.mgrid[lo[1]:hi[1],lo[0]:hi[0]]
        ray=np.stack([X+.5,Y+.5,np.ones_like(X)],-1)
        expected=(1-n@C)/np.maximum(ray@(n@B),1.e-5)
        dz=(depth[sl].cpu().numpy().squeeze(2)-expected)/float(m.dist)
        safe=(alpha[sl].cpu().numpy().squeeze(2)>.99)/(1+(dz/.034)**4)
        target=model[sl].cpu().numpy()
        def sample_patch(xy):
            v=xy@H.T
            uv=v[:,:,:2]/np.maximum(v[:,:,2:],1e-7)
            area=local(uv,info['roi'])
            mask=np.clip((1-area)/.68,0,1)
            tex=cv2.remap(rgba,(uv*S-info['origin']-.5).astype('float32'),None,cv2.INTER_CUBIC).astype(np.float32)/255.
            return tex[:,:,:3],mask*tex[:,:,3]
        src,mask=sample_patch(ray)
        if ((mask*safe)>.3).sum()<55:continue
        # Bounded affine refinement against a *rendering* of the same object.
        def intensity(im):
            if kind=='footbed':return np.ascontiguousarray(im[:,:,1]-.68*im[:,:,0])
            return cv2.cvtColor(im,cv2.COLOR_RGB2GRAY)
        def correlation(image,mask):
            p=intensity(target);q=intensity(image)
            weight=mask*safe
            weight/=weight.sum()+1e-8
            p=p-(p*weight).sum();q=q-(q*weight).sum()
            return float((p*q*weight).sum()/np.sqrt(1e-8+(p*p*weight).sum()*(q*q*weight).sum()))
        value=correlation(src,mask)
        best=(src,mask)
        init=np.eye(2,3,dtype=np.float32)
        for mode in [cv2.MOTION_TRANSLATION,cv2.MOTION_AFFINE]:
            try:
                _,aff=cv2.findTransformECC(intensity(target),intensity(src),init.copy(),mode,
                       (cv2.TERM_CRITERIA_EPS|cv2.TERM_CRITERIA_COUNT,36,1.e-5),
                       ((mask*safe>.25)*255).astype('uint8'),5)
            except cv2.error:continue
            if not np.isfinite(aff).all() or np.linalg.norm(aff[:,:2]-np.eye(2))>.39:continue
            grid=ray.copy()
            delta=(ray-[lo[0]+.5,lo[1]+.5,0])@(aff-np.eye(2,3)).T
            if np.linalg.norm(delta,axis=2).max()>view[0,0]*.024:continue
            grid[:,:,:2]+=delta
            aligned,amask=sample_patch(grid)
            shared=np.minimum(best[1],amask)
            if (shared*safe).sum()<.77*(mask*safe).sum():continue
            test=correlation(aligned,amask)
            if correlation(aligned,shared)>correlation(best[0],shared)+.001 and test>value:
                value=test;init=aff
                best=(aligned,amask)
        if np.any(init!=np.eye(2,3)):src,mask=best
        if value<.56:continue
        # Integrate the projected texture over a finite pixel footprint. Avoid
        # excessive contrast and ringing when the source is more frontal.
        sigma=np.clip(view[0,0]/2450.,.50,1.25)
        den=cv2.GaussianBlur(mask,(0,0),sigma)[:,:,None]
        num=cv2.GaussianBlur(src*mask[:,:,None],(0,0),sigma)
        src=num/den.clip(.0001)
        # Fit illumination and contrast over the visible domain.
        weight=mask*safe
        norm=weight.sum().clip(1)
        bias=((target-src)*weight[:,:,None]).sum((0,1))/norm
        average=(src*weight[:,:,None]).sum((0,1))/norm
        variance=lambda a:np.sqrt(np.sum((a-(a*weight[:,:,None]).sum((0,1))/norm)**2*weight[:,:,None])/norm)
        gain=np.clip(variance(target)/(variance(src)+1e-6),.78,1.06)
        src=np.clip(average+(src-average)*gain+bias.clip(-.19,.19),0,1)
        reliability=np.clip((value-.56)/.28,0,1)*np.clip((look-.46)/.25,0,1)*np.clip((facing-.17)/.22,0,1)
        mix=.92*weight*reliability
        if kind=='footbed':
            # Reject the white occluding edge. Never paint behind the tongue.
            red=target[:,:,0]-target[:,:,1]
            nearby=cv2.dilate(red,np.ones((max(3,int(view[0,0]*.009)),)*2,'uint8'))
            mix*=np.clip((nearby-.023)/.066,0,1)
        g=gpu(mix.astype('float32'))[:,:,None]
        out[sl]=out[sl].lerp(gpu(src.astype('float32')),g)
        coverage[sl]=torch.maximum(g,coverage[sl])
    return out.clamp(0,1),coverage
