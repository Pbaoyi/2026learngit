"""Single GPU river forecast. Runtime dependencies: numpy and torch. No network I/O."""
import argparse, hashlib, json, os, time, zipfile
from pathlib import Path
import numpy as np
import torch
from torch import nn

MODELS=['lstm','geo','river','matched']
SEEDS=[17,42,73]

class Forecast(nn.Module):
    """For graph models, project self and incoming neighbors into a joint hidden space."""
    def __init__(self,f,graph,hidden=64):
        super().__init__()
        self.graph=graph
        self.spatial=nn.Sequential(nn.Linear(2*f,32),nn.ReLU()) if graph else nn.Identity()
        self.rnn=nn.LSTM(32 if graph else f,hidden,batch_first=True)
        self.head=nn.Sequential(nn.Dropout(.2),nn.Linear(hidden,1))
    def forward(self,x):
        # x is [batch, time, nodes, channels]. Independent recurrent states per window/site.
        b,t,n,f=x.shape
        h=self.spatial(x).transpose(1,2).reshape(b*n,t,-1)
        _,(last,_)=self.rnn(h)
        return self.head(last[-1]).view(b,n)

def window(series,idx,lookback):
    # idx is target day. Latest allowed predictor is idx - 1.
    return series[idx[:,None]+torch.arange(-lookback,0,device=series.device)]

def save(obj,path):
    tmp=path.with_suffix('.tmp')
    torch.save(obj,tmp)
    os.replace(tmp,path)

def train_one(key,seed,d,x,y,mask,device,args,run,signature):
    prefix=run/f'{key}_{seed}'
    done=prefix.with_suffix('.npz')
    if done.exists():
        with np.load(done) as p:
            if str(p['signature'])==signature:
                print('Already complete:',prefix.name,flush=True)
                return
        raise ValueError('Different settings detected. Select a new output directory.')
    torch.manual_seed(seed)
    graph=key!='lstm'
    if graph:
        # Row i receives from column j. Cache A X at each time BEFORE slicing windows.
        mat=torch.tensor(d[key],device=device)
        incoming=mat@x
        features=torch.cat([x,incoming],dim=-1)
    else: features=x
    net=Forecast(x.shape[-1],graph).to(device)
    opt=torch.optim.Adam(net.parameters(),lr=.001)
    a,b=map(int,d['split'])
    history=[]
    stop=args.epochs
    best=float('inf')
    best_epoch=0
    bestfile=prefix.with_suffix('.best.pt')
    statefile=prefix.with_suffix('.resume.pt')
    if statefile.exists():
        state=torch.load(statefile,map_location=device,weights_only=True)
        if state['signature']!=signature: raise ValueError('Incompatible run folder.')
        net.load_state_dict(state['net'])
        opt.load_state_dict(state['opt'])
        best,best_epoch,history=state['best'],state['best_epoch'],state['history']
    def predict(start,end):
        net.eval()
        with torch.no_grad():
            return torch.cat([net(window(features,idx,args.days)) for idx in
                              torch.arange(start,end,device=device).split(args.batch)])
    last_val=min(b,a+2*args.batch) if args.smoke else b
    for epoch in range(len(history)+1,stop+1):
        if len(history)-best_epoch>=args.patience:break
        tick=time.monotonic()
        torch.manual_seed(seed*10000+epoch)
        net.train()
        order=torch.randperm(a-args.days,device=device)+args.days
        if args.smoke:order=order[:args.batch*2]
        loss_sum=torch.zeros(2,device=device)
        for idx in order.split(args.batch):
            opt.zero_grad(set_to_none=True)
            pred=net(window(features,idx,args.days))
            total=((pred-y[idx]).square()*mask[idx]).sum()
            count=mask[idx].sum().clamp_min(1)
            loss=total/count
            loss.backward()
            nn.utils.clip_grad_norm_(net.parameters(),1.)
            opt.step()
            loss_sum+=torch.stack([total.detach(),count.float()])
        valhat=predict(a,last_val)
        val=(((valhat-y[a:last_val])**2)[mask[a:last_val]]).mean().item()
        if not np.isfinite(val):raise FloatingPointError('Non-finite validation loss')
        sec=time.monotonic()-tick
        tr=(loss_sum[0]/loss_sum[1]).item()
        history.append([epoch,tr,val,sec])
        if val<best:
            best,best_epoch=val,epoch
            save(net.state_dict(),bestfile)
        save(dict(net=net.state_dict(),opt=opt.state_dict(),history=history,best=best,
                  best_epoch=best_epoch,signature=signature),statefile)
        print(f'{key} seed={seed} epoch={epoch} train={tr:.5f} val={val:.5f} best={best_epoch} {sec:.2f}s',flush=True)
        if epoch-best_epoch>=args.patience:break
    net.load_state_dict(torch.load(bestfile,map_location=device,weights_only=True))
    start,end=(a,last_val) if args.smoke else (b,len(y))
    forecast=predict(start,end).cpu().numpy()*d['sd'][:,-1]+d['mu'][:,-1]
    if not np.isfinite(forecast).all():raise FloatingPointError('Non-finite forecast')
    with prefix.with_suffix('.partial').open('wb') as stream:
        np.savez_compressed(stream,pred=np.maximum(0,forecast).astype('f'),history=history,
                            dates=d['dates'][start:end],ids=d['ids'],best_epoch=best_epoch,
                            signature=signature)
    os.replace(prefix.with_suffix('.partial'),done)

def main(args):
    torch.set_num_threads(min(4,os.cpu_count() or 1))
    device=torch.device(args.device)
    if device.type=='cuda':
        if not torch.cuda.is_available():raise RuntimeError('CUDA unavailable. Check the GPU image and PyTorch before training.')
        print(torch.cuda.get_device_name(0),torch.cuda.get_device_capability(),flush=True)
    print('torch',torch.__version__,'CUDA',torch.version.cuda,'numpy',np.__version__,flush=True)
    if args.smoke:args.epochs=1
    path=Path(args.data)
    sha=hashlib.sha256(path.read_bytes()).hexdigest()
    with np.load(path,allow_pickle=False) as f:d=dict(f)
    if args.batch<1 or not 1<=args.days<int(d['split'][0]) or min(args.epochs,args.patience)<1:raise ValueError('Invalid training settings')
    run=Path(args.out)/('check' if args.smoke else 'runs')
    run.mkdir(parents=True,exist_ok=True)
    config=dict(days=args.days,batch=args.batch,epochs=args.epochs,patience=args.patience,
                models=args.models,seeds=args.seeds,sha256=sha,smoke=args.smoke,
                code_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    signature=hashlib.sha256(json.dumps(config,sort_keys=True).encode()).hexdigest()
    manifest=run/'experiment.json'
    if manifest.exists() and json.loads(manifest.read_text())['signature']!=signature:
        raise ValueError('Settings changed. Use --out with another directory.')
    manifest.write_text(json.dumps(dict(**config,signature=signature,torch=torch.__version__,
                        cuda=torch.version.cuda,device=torch.cuda.get_device_name() if device.type=='cuda' else 'cpu'),indent=2))
    x=torch.tensor(d['x'],device=device)
    mask=torch.tensor(np.isfinite(d['q']),device=device)
    y=x[:,:,3]
    for model in args.models:
        for seed in args.seeds:
            train_one(model,seed,d,x,y,mask,device,args,run,signature)
    if args.smoke:
        print('CHECK_OK: validation sample only. No test metrics generated.')
    else:
        # Portability: prediction and history files contain plain numeric arrays, no pickles.
        target=run.parent/'RiverResults.zip'
        with zipfile.ZipFile(target.with_suffix('.part'),'w',zipfile.ZIP_DEFLATED) as z:
            z.write(manifest,manifest.name)
            for model in args.models:
                for seed in args.seeds:
                    for suffix in ('.npz','.best.pt'):
                        p=run/f'{model}_{seed}{suffix}'
                        z.write(p,p.name)
        os.replace(target.with_suffix('.part'),target)
        print('TRAINING_COMPLETE',target,flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--device',choices=['cuda','cpu'],default='cuda')
    p.add_argument('--data',default='data/series.npz')
    p.add_argument('--out',default='results')
    p.add_argument('--days',type=int,default=30)
    p.add_argument('--batch',type=int,default=128)
    p.add_argument('--epochs',type=int,default=60)
    p.add_argument('--patience',type=int,default=8)
    p.add_argument('--smoke',action='store_true')
    p.add_argument('--models',nargs='+',choices=MODELS,default=MODELS)
    p.add_argument('--seeds',nargs='+',type=int,default=SEEDS)
    main(p.parse_args())
