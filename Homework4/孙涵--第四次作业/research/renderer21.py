"""V21 source renderer for registered, object-centred Gaussian clouds."""
import cv2
import numpy as np
import torch
import torch.nn.functional as F
from .backend import Projection, initialize, gpu, avg, fade, sample, grey
from .depth21 import partition
from .chart21 import apply_charts, build_charts
from .texture21 import merge_texture, project_texture
from .geometry import center_pair

auto_deploy = False


class LayeredProjection(Projection):
    @torch.no_grad()
    def __init__(self, means, quats, scales, opacities, colors, views, focal, rgba, anchors=()):
        self.device = initialize()
        xyz, q, s, op, rgb, self.V = map(gpu, (means, quats, scales, opacities, colors, views))
        n = len(xyz)
        if not n or xyz.shape != (n,3) or q.shape != (n,4) or s.shape != (n,3) or op.shape != (n,) or rgb.shape != (n,3):
            raise ValueError("Unexpected Gaussian shapes")
        if not all(torch.isfinite(t).all() for t in (xyz,q,s,op,rgb,self.V)):
            raise ValueError("Nonfinite input")
        if s.min() <= 0 or q.norm(dim=1).min() < 1e-8 or op.min()<0 or op.max()>1 or rgb.min()<0 or rgb.max()>1:
            raise ValueError("Supply positive scales, valid quaternions and unit-range opacity and RGB")
        self.G = (xyz, F.normalize(q, dim=1), s, op, rgb)
        self.tex = torch.as_tensor(rgba, device="cuda")
        if self.tex.ndim != 4 or self.tex.dtype != torch.uint8:
            raise ValueError("Expected uint8 RGBA images")
        count, side, width, channels = self.tex.shape
        if not count or channels!=4 or side!=width or side%2 or side<64 or self.V.shape!=(count,4,4):
            raise ValueError("Expected a square, even, registered image stack with side >= 64")
        if not np.isfinite(float(focal)) or float(focal)<=0:
            raise ValueError("Normalized source focal must be positive")
        self.side = side
        self.K = gpu([[float(focal),0,.5],[0,float(focal),.5],[0,0,1]])
        self.C = self.V.inverse()[:,:3,3]
        self.dist = self.C.norm(dim=1).median()
        if self.dist <= .01:
            raise ValueError("Centre the object at the origin")
        self.sync, self.ldi, self.stats = [], [], []
        K = self.K.clone()
        K[:2] *= side//2
        for j,V in enumerate(self.V):
            _,a,z = self.field(V,K,side//2,side//2)
            layers,stat = partition(self,V,K,side//2,side//2,z,a)
            im = F.avg_pool2d(self.tex[j].permute(2,0,1)[None].float(),2,2)[0].permute(1,2,0)/255.
            self.sync.append(torch.cat((z,a,im),dim=2).half())
            self.ldi.append(self.center_layers(z.half().float(),layers.half().float()))
            self.stats.append(stat)
        self.charts = build_charts(self, anchors)

    def center_layers(self,depth,raw):
        # Dequantize the stored separation around the measured first moment.
        # Never give weight to the other side of a fully opaque ray.
        n,f,p,q=raw.split(1,2)
        gap=(f-n).clamp_min(0)
        a,b=center_pair(depth,gap,p)
        q=q*(a>0)
        return torch.cat([a,b,p,q],2).contiguous()


    @torch.no_grad()
    def _material(self,V,K,w,h,layers,count=5):
        base,alpha,depth=self.field(V,K,w,h)
        pose=V.inverse();centre=pose[:3,3]
        # Regularise only local depth; the colour is always directly sampled on the input frame.
        focal=float(K[0,0]);r=max(2,round(focal/132))
        scale=self.dist
        def smooth(z,r,a):
            den=avg(a,r)
            return avg(z*a,r)/den.clamp_min(.00001)
        solid=(alpha>.975).float()
        z=smooth(depth,r,solid)
        for i in range(2):
            near=solid/(1+((depth-z)/(.017*scale))**2)
            z=smooth(depth,r,near)
        Z=z
        yy,xx=torch.meshgrid(torch.arange(h,device=V.device),torch.arange(w,device=V.device),indexing='ij')
        ray=torch.stack([(xx+.5-K[0,2])/K[0,0],(yy+.5-K[1,2])/K[1,1],torch.ones_like(xx)],2)
        direction=ray@pose[:3,:3].T
        world=Z*direction+centre
        edge=torch.zeros_like(Z)
        if layers is not None:
            front,back,p0,q=layers.split(1,2)
            # Only near a supported separation. Blend continuously at mixed
            # pixels, and preserve ordinary single-surface behaviour elsewhere.
            # Require local separation as well as a split. Two depths mixed
            # in a similar proportion on an entire flat patch often indicate
            # an uncertain reconstruction rather than an occlusion boundary.
            radius=max(2,r//2)
            def guided(z,weight):
                m=avg(weight,radius)
                return (avg(z*weight,radius)+.055*z)/(.055+m)
            dispersion=(avg(p0*p0,r)-avg(p0,r).square()).clamp_min(0).sqrt()
            edge=avg(q,radius)*fade((dispersion-.07)/.25)
            gap=guided((back-front).clamp_min(0),q)
            front,back=center_pair(depth,gap,p0)
            valid=alpha>.99
            err=(((p0*front+(1-p0)*back)-depth).abs()*valid).amax()/scale
            assert err<1.e-5
            self.moment_error=float(err)
            edge=edge*fade((front/scale-.05)/.25)
            self.edge=edge
            nworld=front*direction+centre
            fworld=back*direction+centre
        photos=[];safety=[]
        xy=torch.stack([(xx+.5)/w,(yy+.5)/h],2)

        occ=fade((alpha-.955)/.045)*fade((avg(solid,max(2,r//2))-.66)/.34)
        score=F.normalize(self.C,dim=1)@F.normalize(centre,dim=0)
        order=score.topk(min(count,len(score))).indices.tolist()
        res=[];weights=[]
        base_lo=avg(base,r)
        for j in order:
            v=self.V[j]
            p=world@v[:3,:3].T+v[:3,3]
            uv=p[:,:,:2]/p[:,:,2:].clamp_min(.0001)*self.K[0,0]+.5
            srcmap=self.sync[j].float()
            buf=sample(srcmap,uv)
            delta=(buf[:,:,:1]-p[:,:,2:]).abs()/scale
            # Reject surface disagreements, view-dependent obstructions and outer masks.
            ok=fade((buf[:,:,1:2]-.92)/.075)*fade((buf[:,:,5:]-.84)/.15)
            ok*=1/(1+(delta/.029)**4)
            src=(self.C[j]-world)
            look=(F.normalize(src,dim=2)*F.normalize(centre-world,dim=2)).sum(2,keepdim=True)
            agree=torch.exp((look-1)*28.)
            if focal>float(self.K[0,0])*self.side*.55:
                rgb=sample(self.tex[j].float(),uv)[:,:,:3]/255.
            else:rgb=buf[:,:,2:5]
            if layers is not None:
                single=rgb
                def layer(point):
                    pos=point@v[:3,:3].T+v[:3,3]
                    loc=pos[:,:,:2]/pos[:,:,2:].clamp_min(.0001)*self.K[0,0]+.5
                    # Test each of the four contributing source texels against its
                    # own observed surfaces BEFORE interpolation, then renormalize.
                    high=focal>float(self.K[0,0])*self.side*.55
                    side=self.side if high else self.side//2
                    coord=loc*side-.5
                    corner=coord.floor()
                    total=pos.new_zeros(h,w,1)
                    value=pos.new_zeros(h,w,3)
                    read=lambda a,grid:F.grid_sample(a.permute(2,0,1)[None],grid[None]*2-1,
                           mode='nearest',padding_mode='zeros',align_corners=False)[0].permute(1,2,0)
                    for offset in ((0,0),(1,0),(0,1),(1,1)):
                        pixel=corner+corner.new_tensor(offset)
                        grid=(pixel+.5)/side
                        k=(1-(pixel-coord).abs()).prod(2,True)
                        buf2=read(srcmap,grid)
                        z1,z2,mass,q2=read(self.ldi[j],grid).split(1,2)
                        def ez(dep):return 1/(1+(((dep-pos[:,:,2:])/scale)/.020)**4)
                        observed=mass*ez(z1)+(1-mass)*ez(z2)
                        visible=ez(buf2[:,:,:1]).lerp(observed*fade((observed-.30)/.40),q2)
                        visible*=k*fade((buf2[:,:,1:2]-.92)/.075)*fade((buf2[:,:,5:]-.84)/.15)
                        col=read(hires,grid)[:,:,:3]/255. if high else buf2[:,:,2:5]
                        total+=visible
                        value+=visible*col
                    return value/total.clamp_min(.0001),total
                if focal>float(self.K[0,0])*self.side*.55:hires=self.tex[j].float()
                cn,vn=layer(nworld)
                cf,vf=layer(fworld)
                a=p0*vn
                b=(1-p0)*vf
                support=a+b
                layered=(a*cn+b*cf)/support.clamp_min(.0001)
                # Reject implausible displacements. Mask before computing the
                # residual flow, so registration never bridges a hidden back face.
                better=avg((single-base).abs().mean(2,True)-(layered-base).abs().mean(2,True),r)
                mask=.82*edge*avg(fade((support-.12)/.57)*fade((better+.029)/.049),radius)*fade(support/.35)
                rgb=single.lerp(layered,mask)
                ok=ok.lerp(support,mask)
            # Fit a spatially regularized registration at a fixed angular resolution.
            # The two images for DIS are render and reprojected *input* only.
            def image(rgb):
                a=(grey(rgb)*255.).clamp(0.,255.).round().byte().cpu().numpy()
                return cv2.resize(a,(nw,nh),interpolation=cv2.INTER_AREA)
            nw,nh=max(64,int(w*min(1,665/focal))),max(64,int(h*min(1,665/focal)))
            dis=cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
            dis.setFinestScale(0)
            guide=avg(fade((alpha-.6)/.3)*fade((buf[:,:,5:]-.65)/.32),r)
            aa=image(base);bb=image(base.lerp(rgb,guide))
            fwd=dis.calc(aa,bb,None)
            bwd=dis.calc(bb,aa,None)
            f=gpu(cv2.resize(fwd,(w,h)))
            inv=sample(gpu(bwd),xy+f/gpu([nw,nh]))
            consist=1/(1+((inv+f).norm(dim=2,keepdim=True)/1.6)**2)
            fr=(f.norm(dim=2,keepdim=True)/8.)
            agree=agree**.42
            # Smooth the displacement to retain glyph shapes. Resample on the original grid.
            quality=consist/(1+fr**4)
            off=smooth(f,r,quality)
            corr=xy+off/gpu([nw,nh])
            warped=sample(rgb,corr)
            tight=sample(ok,corr)
            m=avg(tight,r)
            hf=grey(warped-avg(warped,r))
            target=grey(base-base_lo)
            x=avg(torch.stack([hf*target,hf*hf,target*target],2),r)
            sim=x[:,:,:1]/((x[:,:,1:2]+.0002)*(x[:,:,2:]+.0002)).sqrt()
            error=avg((warped-base).abs().mean(2,keepdim=True),r)
            diff=avg((warped-base).abs().mean(2,keepdim=True),max(1,r//3))
            agree=agree*avg(quality,r)*(.25+.75*fade((sim+.05)/.65))
            quality=agree/(1+(error/.095)**2+(diff/.16)**4)
            weight=avg(quality,r)*m*fade(tight*6)*fade(m*4)
            weights.append(weight);res.append(warped)
            candidate,safe=project_texture(self.tex[j],uv,corr,base,tight,consist/(1+fr**4),xy,r,edge,self.side,focal/float(self.K[0,0]))
            if layers is not None:safe=safe*fade((.20-avg(edge,r//2))/.13)
            photos.append(candidate);safety.append(safe)
        wts=torch.stack(weights)
        m=wts.amax(0)
        rel=wts/m.clamp_min(.000001)
        trust=occ*m/(m+.026)
        def merge(sharp,strength):
            weights=rel.pow(sharp)
            ref=(torch.stack(res)*weights).sum(0)/weights.sum(0).clamp_min(.000001)
            bias=avg((ref-base)*trust,r*2)/avg(trust,r*2).clamp_min(.15)
            tex=ref-.32*bias
            blend=trust*strength
            y=base.lerp(tex,blend).clamp(0,1)
            return torch.cat([y,alpha],2)
        aligned=merge(1.6,.91)
        # Restore fine luminance directly from the contributing photographs.
        # Keep the smoother multi-view consensus for chroma and low frequencies.
        a=aligned[:,:,:3]
        sharp=rel.pow(2.7)
        spread=torch.stack(res)
        imprint=(spread*sharp).sum(0)/sharp.sum(0).clamp_min(.00001)
        yc=grey(imprint)[:,:,None]
        # No extrapolation across occlusions, with contrast bounded to 16/255.
        half=max(1,round(focal/580))
        ok=fade((avg(trust,half+1)-.37)/.51)*trust
        detail=(yc-avg(yc,half)).clamp(-.125,.125)
        delta=(.40*detail+.18*(yc-avg(yc,half*2)).clamp(-.085,.085)).clamp(-.063,.063)
        final=(a+ok*delta).clamp(0.,1.)

        material,mask,signal=merge_texture(base,final,res,wts,rel,photos,safety,ok,r,edge)
        if layers is not None:
            stable=fade((.18-avg(edge,max(2,r//2)))/.15)
            mask=mask*stable
            material=final.lerp(material,stable)
        self.auto_map=material
        self.auto_support=mask
        material,decal=apply_charts(self,V,K,depth,alpha,material)
        self.decal=decal
        return final,material,torch.maximum(mask,decal)
    @torch.no_grad()
    def render(self,V,K,w,h,variant='joint'):
        if torch.cuda.current_device()!=self.device:
            raise RuntimeError("Render on the original CUDA device")
        V,K=gpu(V),gpu(K)
        if V.shape!=(4,4) or K.shape!=(3,3) or min(w,h)<32:
            raise ValueError("Expected a 4x4 view matrix, 3x3 intrinsics and at least 32x32 pixels")
        if not torch.isfinite(V).all() or not torch.isfinite(K).all() or min(K[0,0],K[1,1])<=0:
            raise ValueError("Invalid target camera")
        if variant not in ('sync','layers','uv','texture','auto','joint'):raise KeyError(variant)
        _,a,z=self.field(V,K,w,h)
        ldi=partition(self,V,K,w,h,z,a)[0] if variant in ('layers','joint','auto') else None
        if ldi is not None:ldi=self.center_layers(z,ldi)
        x,y,_=self._material(V,K,w,h,ldi)
        if variant in ('auto','uv'):return torch.cat([self.auto_map,a],2)
        return torch.cat([y if variant in ('joint','texture') else x,a],2)
