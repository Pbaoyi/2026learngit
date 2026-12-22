import test from 'node:test';
import assert from 'node:assert/strict';
import {RangeClient} from '../src/imagery.js';
test('CORS-hidden Content-Range is validated using STAC size and exact 206 length',async()=>{
 const original=globalThis.fetch;
 try{globalThis.fetch=async(_url,{headers})=>{const [a,b]=headers.Range.slice(6).split('-').map(Number);return new Response(new Uint8Array(b-a+1),{status:206});};
 const r=await new RangeClient('https://example.invalid/image.tif',100000).request({headers:{Range:'bytes=65536-131072'}});
 assert.equal((await r.getData()).byteLength,34464);assert.equal(r.getHeader('content-range'),'bytes 65536-99999/100000');
 }finally{globalThis.fetch=original;}
});
test('short 206 data never enters GeoTIFF decoding',async()=>{
 const original=globalThis.fetch;
 try{globalThis.fetch=async()=>new Response(new Uint8Array(2),{status:206});await assert.rejects(()=>new RangeClient('https://example.invalid/image.tif',100000).request({headers:{Range:'bytes=0-100'}}),/分块不完整/);}finally{globalThis.fetch=original;}
});
test('visible wrong Content-Range is rejected even when body length matches',async()=>{
 const original=globalThis.fetch;
 try{globalThis.fetch=async()=>new Response(new Uint8Array(101),{status:206,headers:{'Content-Range':'bytes 100-200/100000'}});await assert.rejects(()=>new RangeClient('https://example.invalid/image.tif',100000).request({headers:{Range:'bytes=0-100'}}),/分块不完整/);}finally{globalThis.fetch=original;}
});
