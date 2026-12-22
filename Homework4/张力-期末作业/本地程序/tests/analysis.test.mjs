import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import zlib from 'node:zlib';
import {validate,calculate,classify,quality} from '../src/analysis.js';
const manifest=JSON.parse(fs.readFileSync('dist/data/jinji-observations.json'));
const raw=zlib.gunzipSync(fs.readFileSync('dist/data/jinji-observations.bin.gz'));
function scenesFor(c){const total=manifest.nx*manifest.ny,x0=Math.round((c.bounds[0]-manifest.bounds[0])/10),y0=Math.round((manifest.bounds[3]-c.bounds[3])/10),scenes={2024:[],2025:[]};manifest.scenes.forEach((s,k)=>{const ndvi=new Float32Array(c.n),scl=new Uint8Array(c.n);for(let i=0;i<c.n;i++){const j=(y0+Math.floor(i/c.nx))*manifest.nx+x0+i%c.nx;ndvi[i]=raw.readFloatLE(k*total*5+j*4);scl[i]=raw[k*total*5+total*4+j];}scenes[+s.date.slice(0,4)].push({...s,ndvi,scl});});return scenes;}
const payload=g=>({geometry:g,yearBefore:2024,yearAfter:2025,monthStart:7,monthEnd:8,threshold:.03,maxGap:7,side:'both'});
test('minimum coverage and opposite thresholds remain distinct',()=>{assert.equal(quality(29,29),false);assert.equal(quality(30,50),true);assert.equal(quality(118,201),false);const row=(w,v,usable=true)=>({width:w,usable,single:[v],median:[0]});assert.equal(classify([row(50,-.06),row(100,.017),row(150,.048)],.03).widthFlip,true);assert.equal(classify([row(50,-.06),row(150,.048,false)],.03).widthFlip,false);assert.equal(classify([row(50,-.02),row(150,.02)],.03).widthFlip,false);});
test('invalid/self-crossing geometry and future windows rejected',()=>{assert.throws(()=>validate(payload({type:'Polygon',coordinates:[[[120,31],[120.001,31.001],[120,31.001],[120.001,31],[120,31]]]})));assert.throws(()=>validate({...payload({type:'Point',coordinates:[120,31]})}));});
for(const name of ['sample','line-left','line-right','polygon-hole'])test(`${name}: browser calculations reproduce Python reference`,()=>{
 const expected=JSON.parse(fs.readFileSync(`tests/fixtures/${name}.json`));
 const p={...payload(expected.geometry),side:expected.parameters.side};const c=validate(p);const actual=calculate(c,scenesFor(c),{provider:'test'});
 assert.equal(actual.units.length,expected.units.length);assert.deepEqual(actual.originalDates,expected.originalDates);assert.ok(actual.parameters.bounds.every(v=>v%10===0)); // Empty edge padding may differ at projection round-off boundaries; compare all scientific outputs below.
 function compare(a,b,path=''){
  if(Array.isArray(b)){assert.equal(a.length,b.length,path);b.forEach((v,i)=>compare(a[i],v,path+'/'+i));}
  else if(b&&typeof b==='object'){for(const [k,v]of Object.entries(b))if(!['geometry','center','provider','generatedAt','version','id'].includes(k))compare(a[k],v,path+'/'+k);}
  else if(typeof b==='number')assert.ok(Math.abs(a-b)<1e-6,`${path}: ${a} vs ${b}`);
  else assert.equal(a,b,path);
 }
 compare(actual.units,expected.units,'units');compare(actual.dateAnalysis,expected.dateAnalysis,'dates');
});
