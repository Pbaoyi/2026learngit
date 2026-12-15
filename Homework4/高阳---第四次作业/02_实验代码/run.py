"""Cloud entry point. No uploads, installers or account access."""
from pathlib import Path
import sys, os, hashlib, subprocess, json, zipfile, importlib.util, argparse, csv, time
BASE=Path(__file__).resolve().parent
os.chdir(BASE)
os.environ['MPLBACKEND']='Agg'
os.environ['PYTHONUTF8']='1'
os.environ.setdefault('OPENBLAS_NUM_THREADS','1')
os.environ.setdefault('OMP_NUM_THREADS','4')
result=Path('results')
pack=result/'RiverResults.zip'
def call(*args):
    print('>>>',*map(str,args),flush=True)
    subprocess.run([sys.executable,'-u',*map(str,args)],check=True)
def verify():
    for line in Path('SHA256SUMS').read_text(encoding='utf8').splitlines():
        digest,name=line.split('  ',1)
        if hashlib.sha256(Path(name).read_bytes()).hexdigest()!=digest:
            raise ValueError('File checksum mismatch: '+name)
    print('Plan A | LSTM, Geo, River, Matched | 3 seeds | Persistence baseline | inputs OK',flush=True)
def summarize():
    call('group_eval.py',pack,'--data','data','--out',result/'tables')
    with (result/'tables/group_metrics.csv').open(encoding='utf-8-sig') as f:
        metrics=[r for r in csv.DictReader(f) if r['sample']=='common' and r['group'] in ('all_74','different_31','receivers_38')]
    with (result/'tables/paired_gain.csv').open(encoding='utf-8-sig') as f:
        rows=[r for r in csv.DictReader(f) if r['sample']=='common' and r['group'] in ('all_74','different_31','receivers_38') and r['contrast'] in ('river_minus_matched','river_minus_geo','river_minus_lstm','river_minus_persistence')]
    text=['River model: paired delta NSE on common test days, 3-seed mean by station.']
    for r in metrics:
        text.append('{group} {model} | NSE {n:.4f} | KGE {k:.4f} | RMSE {v:.3f} | MAE {m:.3f}'.format(**r,n=float(r['median_NSE']),k=float(r['median_KGE']),v=float(r['median_RMSE']),m=float(r['median_MAE'])))
    for row in rows:
        text.append('{group}   {contrast}   median {v:+.5f}   wins/ties/losses {wins}/{ties}/{losses}'.format(v=float(row['median_delta_NSE']),**row))
    print('\n'.join(text))
    (result/'readout.txt').write_text('\n'.join(text)+'\n',encoding='utf8')
def bundle(include_figs):
    parts=[pack,result/'readout.txt',*sorted((result/'tables').glob('*.csv'))]
    if include_figs: parts.extend(sorted((result/'analysis').glob('*.*')))
    target=Path('DanubeA_Results.zip')
    with zipfile.ZipFile(target.with_suffix('.tmp'),'w',zipfile.ZIP_DEFLATED) as z:
        for p in parts: z.write(p,p.relative_to(result).as_posix())
    os.replace(target.with_suffix('.tmp'),target)
    print('Saved:',target.resolve(),flush=True)
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--check',action='store_true',help='check files only')
    parser.add_argument('--smoke',action='store_true',help='two training batches per model; no test metrics')
    parser.add_argument('--cpu',action='store_true',help='only for --smoke')
    parser.add_argument('--analyse',action='store_true',help='postprocess existing results/RiverResults.zip only')
    parser.add_argument('--plots',action='store_true',help='also create spatial figures')
    a=parser.parse_args()
    if a.cpu and not a.smoke:parser.error('CPU permitted only for smoke tests')
    verify()
    if a.check:return
    if a.analyse and not pack.is_file():raise FileNotFoundError(pack)
    if not a.analyse and (not pack.exists() or a.smoke):
        device='cpu' if a.cpu else 'cuda'
        if not a.cpu:
            import torch
            if not torch.cuda.is_available():raise RuntimeError('No CUDA device available')
            t=torch.ones((32,32),device='cuda')
            if (t@t).mean().item()!=32:raise RuntimeError('CUDA test failed')
            print('GPU',torch.cuda.get_device_name(0),torch.__version__,torch.version.cuda,flush=True)
        call('train.py','--device',device,'--out','preflight','--smoke','--seeds','17','--batch','8')
        if a.smoke:return
        call('train.py','--device','cuda','--out',result,'--batch','128','--epochs','60','--patience','8','--seeds','17','42','73')
    with zipfile.ZipFile(pack) as z:
        cfg=json.loads(z.read('experiment.json'))
        if cfg['models']!=['lstm','geo','river','matched'] or cfg['seeds']!=[17,42,73] or cfg['smoke'] or cfg['batch']!=128 or cfg['code_sha256']!=hashlib.sha256(Path('train.py').read_bytes()).hexdigest():
            raise ValueError('Run metadata does not match the full experiment')
        if z.testzip():raise ValueError('Bad result archive')
    summarize()
    bundle(False)
    if a.plots:
        call('spatial.py','--out',result/'analysis')
        call('evaluate.py',pack,'--out',result/'analysis')
        bundle(True)
    print('PLAN_A_COMPLETE: DanubeA_Results.zip',flush=True)
if __name__=='__main__':main()

