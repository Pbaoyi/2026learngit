"""Estimate two visible surfaces with a shared transmittance histogram."""
import torch
import torch.nn.functional as F
from .backend import avg, fade, rasterization

auto_deploy = False

@torch.no_grad()
def partition(m,V,K,w,h,z,alpha):
    # Rasterize both zeroth and first moments of *the same* alpha-composited
    # Gaussian contributions. Do not peel opaque surfaces by removing points.
    n=32
    d=m.dist.float()
    zi=m.G[0]@V[2,:3]+V[2,3]
    mid=zi.median()
    lo,step=mid-.32*d,.020*d
    ix=torch.floor((zi-lo)/step).long().clamp_(0,n-1)
    mass=zi.new_zeros((len(zi),n))
    mass.scatter_(1,ix[:,None],1.)
    attr=torch.cat([mass,mass*((zi-mid)/d)[:,None]],1)
    f,a,_=rasterization(*m.G[:4],attr.contiguous(),V.contiguous()[None],K.contiguous()[None],w,h,
            packed=True,near_plane=.01,render_mode='RGB',channel_chunk=32)
    mass,first=f[0].split(n,dim=-1)
    total=mass.sum(2,keepdim=True)
    zsum=first.sum(2,keepdim=True)
    ae=(total-alpha).abs().max()
    err=((zsum/total.clamp_min(.01)-(z-mid)/d).abs()*(alpha>.5)).max()
    assert ae<.0001 and err<.0001,(ae,err)
    # Find a threshold from the local distribution, then use the full-resolution
    # ray masses for the actual depths. A single opaque ray can border two surfaces.
    radius=max(2,int(float(K[0,0])/170))
    lp=F.avg_pool2d(f[0].permute(2,0,1)[None],3,3,1,count_include_pad=False)[0].permute(1,2,0)
    a,b=avg(lp,max(1,round(radius/3))).split(n,dim=2)
    ma,mb=a.cumsum(2),b.cumsum(2)
    tot=ma[:,:,-1:];mu=mb[:,:,-1:]
    near=mb/ma.clamp_min(.0001)
    far=(mu-mb)/(tot-ma).clamp_min(.0001)
    balance=ma*(tot-ma)
    quality=balance*(far-near).square()
    quality[:,:,-1]=0
    cut=quality.argmax(2,keepdim=True)
    take=lambda x:torch.gather(x,2,cut)
    local_near=take(near)
    local_far=take(far)
    balance=take(balance)/tot.square().clamp_min(.005)
    sep=local_far-local_near
    valley=(take(a)+torch.gather(a,2,(cut+1).clamp_max(n-1)))
    valley=valley/a.amax(2,keepdim=True).clamp_min(.001)
    # Margin is deliberately conservative for smooth surfaces and poorly
    # supported tails. A bimodal neighbourhood needs an actual physical gap.
    q=fade((sep-.025)/.046)*fade((balance-.015)/.09)*fade((tot-.45)/.43)
    q*=1-.57*fade((valley-.23)/.93)
    def up(x,mode='bilinear'):
        return F.interpolate(x.permute(2,0,1)[None].float(),size=(h,w),mode=mode)[0].permute(1,2,0)
    i=up(cut,'nearest').long()
    tot0=mass.cumsum(2).gather(2,i)
    mu0=first.cumsum(2).gather(2,i)
    tot1=(total-tot0).clamp_min(0.)
    mu1=zsum-mu0
    # A low-support sublayer only gets the depth of the neighbouring surface
    # for storage. Its weight remains zero when it was not observed.
    n0=(mu0+.04*up(local_near))/(tot0+.04)
    n1=(mu1+.04*up(local_far))/(tot1+.04)
    p=(tot0/total.clamp_min(.0001)).clamp(0,1)
    conf=up(q)*fade((alpha-.90)/.09)*fade((n1-n0-.016)/.031)
    # Observed visibility fraction controls which layer owns each side.
    layers=torch.cat([mid+n0*d,mid+n1*d,p,conf],2)
    assert torch.isfinite(layers).all()
    record=dict(max_alpha_error=float(ae),max_depth_error_relative=float(err),
        fraction=float((conf>.20).float().sum()/alpha.sum().clamp_min(1.)),
        mixed=float(((conf>.20)&(p>.10)&(p<.90)).sum()/alpha.sum().clamp_min(1.)),
        tail=float((mass[:,:,0]+mass[:,:,-1]).sum()/total.sum().clamp_min(1.)))
    return layers,record
