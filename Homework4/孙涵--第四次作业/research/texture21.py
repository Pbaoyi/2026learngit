"""Input-only high resolution transfer on locally coherent stroke patches."""
import torch
import torch.nn.functional as F
from .backend import avg, fade, grey, sample

auto_deploy=False
def luma(x):return grey(x)[:,:,None]
def axis_grad(x):
    gx=(torch.roll(x,-1,1)-torch.roll(x,1,1))*.5
    gy=(torch.roll(x,-1,0)-torch.roll(x,1,0))*.5
    return gx,gy
def ncc(a,b,r):
    dot=avg(a*b,r)
    return dot/((avg(a*a,r)+.00009)*(avg(b*b,r)+.00009)).sqrt()
def multiscale(tex,coord,dx,dy,footprint):
    # A one-pass mapping from a locally planar UV chart. Use a four-tap
    # area filter for high minification rather than aliasing fine weave.
    image=tex[:,:,:3].permute(2,0,1)[None].float()/255.
    def fetch(u,mode='bilinear'):
        return F.grid_sample(image,(2*u-1)[None],mode=mode,padding_mode='border',
                             align_corners=False)[0].permute(1,2,0)
    core=fetch(coord,'bicubic').clamp(0,1)
    if not footprint:return core
    fine=(fetch(coord+.24*(dx+dy))+fetch(coord-.24*(dx+dy))+
          fetch(coord+.24*(dx-dy))+fetch(coord-.24*(dx-dy)))*.25
    return core.lerp(fine,.92)
def project_texture(tex,uv,corr,reference,visibility,quality,xy,r,edge,side,full_side):
    # Fit smooth displacement only on a supported single surface. The residual
    # is averaged symmetrically; a linear projective gradient is preserved.
    h,w=uv.shape[:2]
    pitch=uv.new_tensor([w,h])
    corrected=sample(uv,corr)
    dx,dy=axis_grad(corrected)
    cross=lambda a,b:a[:,:,:1]*b[:,:,1:]-a[:,:,1:]*b[:,:,:1]
    jac=cross(dx,dy)*full_side**2
    frob=(dx.square().sum(2,True)+dy.square().sum(2,True))*full_side**2
    cond=2*jac/frob.clamp_min(1.e-6)
    valid=fade((cond-.18)/.52)*fade((jac-.08)/.38)*fade((3.5-jac)/1.75)
    q=quality*fade((visibility-.25)/.66)*valid
    # Regularise the local map on a wider support than the original flow,
    # without crossing discontinuous surfaces, folded projections or masks.
    shift=(corrected-xy)*pitch
    sm=avg(shift,max(3,round(r*1.35)))
    drift=(sm-shift).norm(dim=2,keepdim=True)
    flat=fade((avg(q,r)-.34)/.47)*fade((r*.65-drift)/(r*.52))*(1-edge*.86)
    # Local affine stabilizer with a subpixel cap. Correct for crop scale.
    offset=(sm-shift)/pitch*full_side
    small=offset/(1+(offset.norm(dim=2,keepdim=True)/max(.65,r*.115))**2).sqrt()
    field=corrected+.72*flat*small/full_side
    dx,dy=axis_grad(field)
    rgb=multiscale(tex,field,dx,dy,side/full_side>1.5)
    before=luma(reference)
    after=luma(rgb)
    # Symmetric gradient agreement is a signed test. Inverted or duplicated
    # strokes must not become preferred merely for having higher contrast.
    t=max(1,r//3)
    x,y=axis_grad(avg(before,t))
    u,v=axis_grad(avg(after,t))
    match=avg(x*u+y*v,r)/((avg(x*x+y*y,r)+.000007)*(avg(u*u+v*v,r)+.000007)).sqrt()
    diff=avg((before-after).abs(),max(2,r//2))
    safety=q*fade((match+.02)/.68)/(1+(diff/.128)**3)
    return rgb,safety
def merge_texture(base,model,res,weights,rel,photos,safety,ok,r,occlusion):
    # A stroke is identified from repeated local contrast and gradients;
    # no template, OCR dictionary, target photograph or semantic labels.
    c=luma(model);g=luma(base)
    fine=max(1,r//4)
    mid=max(2,r//2)
    response=c-avg(c,mid)
    edge=fade((avg(response.abs(),r)-.008)/.032)
    ink=fade((avg((c-avg(c,r)).abs(),r)-.012)/.041)
    region=avg(torch.maximum(ink,edge),fine)
    seq=torch.stack(photos)
    good=torch.stack(safety)
    # A local inverse-compositional residual, expressed in target pixels,
    # compensates subpixel misregistration between reliable camera samples.
    h,w=c.shape[:2]
    yy,xx=torch.meshgrid(torch.arange(h,device=c.device),torch.arange(w,device=c.device),indexing='ij')
    xy=torch.stack([xx+.5,yy+.5],2)
    hh=c.new_tensor([w,h])
    def refine(u,v):
        y=luma(u)
        ratio=max(2,r//3)
        gd=avg(y,1)
        gx,gy=axis_grad(gd)
        err=c-y
        residual=err-avg(err,mid)
        inv=1/(1+(residual/.085)**2)
        xx,yy,xy0,xr,yr=avg(torch.cat([gx*gx,gy*gy,gx*gy,gx*residual,gy*residual],2)*inv,ratio).split(1,dim=2)
        xx=xx+.00022;yy=yy+.00022
        det=(xx*yy-xy0*xy0).clamp_min(1e-9)
        vec=torch.cat([yy*xr-xy0*yr,xx*yr-xy0*xr],2)/det
        conf=avg(v,ratio)
        move=vec/(1+(vec.norm(dim=2,keepdim=True)/1.1).square()).sqrt()
        out=sample(u,(xy+.85*move*conf)/hh)
        # Keep the result only if low-band correspondence becomes better.
        gain=avg(residual.abs()-(c-luma(out)-avg(err,mid)).abs(),ratio)
        return u.lerp(out,fade(gain/.009))
    seq=torch.stack([refine(u,v) for u,v in zip(photos,safety)])
    good=torch.stack(safety)
    q=rel*(.14+.86*good)
    smooth=torch.stack([avg(u,mid) for u in q])
    pref=(.4*q+.6*smooth)*fade(rel*4)
    pref=pref/pref.amax(0).clamp_min(.00001)
    strongest=good.amax(0)
    pick=pref.pow(2.4)
    ref=(seq*pick).sum(0)/pick.sum(0).clamp_min(.00001)
    y=luma(ref)
    sim=ncc(c-avg(c,r),y-avg(y,r),r)
    local=fade((sim-.43)/.44)*fade((avg(strongest,mid)-.14)/.58)
    mask=region*ok*local*(1-.64*occlusion)
    # Guard the direction of each line. A consistent source can add missing
    # detail, unstable fine contrast is damped rather than extrapolated.
    low=avg(y-c,mid)
    detail=y-c-low
    band=low-avg(y-c,r)
    agree=fade((ncc(response,y-avg(y,mid),mid)-.34)/.53)
    signal=detail.clamp(-.10,.10)+.31*band.clamp(-.09,.09)
    strength=fade((avg((c-avg(c,r)).abs(),r)-.029)/.044)
    gain=mask*agree*strength*(.19 if r<12 else .14)
    output=(model+gain*signal.clamp(-.1,.1)).clamp(0.,1.)
    return output,mask*agree*strength,signal
