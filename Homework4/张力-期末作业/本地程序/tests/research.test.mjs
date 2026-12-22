import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {disjoint,seasonal,quantile} from '../src/research.js';
import {packScenes,sliceScenePack} from '../src/imagery.js';

test('rings partition nested masks without duplicated pixels',()=>{
 assert.deepEqual(disjoint([[1,2],[1,2,3],[1,2,3,4,5]]),[[1,2],[3],[4,5]]);
});

test('seasonal count includes zero observations; IQR requires three dates',()=>{
 const q=seasonal([{ndvi:[.1,NaN,.2]},{ndvi:[.3,NaN,NaN]},{ndvi:[.5,NaN,.4]}],3);
 assert.deepEqual([...q.count],[3,0,2]);
 assert.ok(Math.abs(q.iqr[0]-.2)<1e-6);
 assert.ok(Number.isNaN(q.iqr[1])&&Number.isNaN(q.iqr[2]));
 assert.equal(quantile([0,0,4],.5),0);
});

test('every demo ring and date-pair ring reconstructs original cumulative statistics',()=>{
 const r=JSON.parse(fs.readFileSync('dist/data/demo.json','utf8'));
 for(const u of r.units){
  const packs=[[u.research.bands,u.buffers,'single']];
  r.dateAnalysis.pairs.forEach((p,i)=>packs.push([u.research.dateBands[i],p.units[u.id].buffers,'alternative']));
  for(const [bands,rows,key] of packs)for(let j=0;j<3;j++){
   const b=bands.slice(0,j+1),n=b.reduce((s,x)=>s+x.common,0);
   assert.equal(n,rows[j].common);
   assert.equal(b.reduce((s,x)=>s+x.total,0),rows[j].total);
   if(n){
    const v=b.reduce((s,x)=>s+(x.single[0]??0)*x.common,0)/n;
    assert.ok(Math.abs(v-(key==='single'?rows[j].single[0]:rows[j].alternative))<1e-6,`${u.id}/${j}/${key}`);
   }
  }
 }
});

test('review cases have tailored unit-specific desk reviews and honest pending validation',()=>{
 const rc=JSON.parse(fs.readFileSync('dist/data/review-cases.json','utf8'));
 assert.equal(rc.independentlyValidated,0);
 assert.equal(rc.cases.length,5);
 const locations=new Set(rc.cases.map(c=>c.deskReview?.location));
 const interpretations=new Set(rc.cases.map(c=>c.deskReview?.interpretation));
 assert.equal(locations.size,5);
 assert.equal(interpretations.size,5);
 const s01=rc.cases.find(c=>c.id==='S01'),s05=rc.cases.find(c=>c.id==='S05');
 assert.match(s01.selectionReason,/稳定接近零/);
 assert.match(s05.deskReview.interpretation,/云影/);
});

test('packScenes and sliceScenePack preserve exact sub-window NDVI and SCL values',()=>{
 const full={epsg:32650,bounds:[668000,3548000,668040,3548030],nx:4,ny:3,n:12,years:[2024,2025],months:[7,8]};
 const make=(date,offset)=>({date,ids:[`ID_${date}`],ndvi:Float32Array.from({length:12},(_,i)=>i===5?NaN:offset+i*0.01),scl:Uint8Array.from({length:12},(_,i)=>i===5?3:4)});
 const scenes={2024:[make('2024-08-10',0.2)],2025:[make('2025-08-12',0.3)]};
 const pack=packScenes(full,scenes);
 const sub={epsg:32650,bounds:[668010,3548000,668030,3548020],nx:2,ny:2,n:4,years:[2024,2025],months:[7,8]};
 const sliced=sliceScenePack(pack,sub);
 // Full grid is 4x3 north-to-south (3548030..3548000); sub is y:3548020..3548000 (rows 1..2), x:668010..668030 (cols 1..2) -> indices 5,6,9,10
 assert.ok(Number.isNaN(sliced[2024][0].ndvi[0]));
 assert.equal(sliced[2024][0].scl[0],3);
 assert.ok(Math.abs(sliced[2024][0].ndvi[1]-0.26)<1e-6);
 assert.ok(Math.abs(sliced[2025][0].ndvi[3]-0.40)<1e-6);
});
