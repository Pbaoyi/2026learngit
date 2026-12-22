import {validate,calculate} from './analysis.js';
import {acquire,packScenes} from './imagery.js';
self.onmessage=async({data})=>{
 const progress=(percent,message)=>self.postMessage({type:'progress',percent,message});
 try{
  progress(3,'检查边界与参数');
  const c=validate(data.payload);
  const {scenes,sources}=await acquire(c,progress);
  progress(74,'计算共同像元与六组对照');
  const report=calculate(c,scenes,sources,progress);
  const scenePack=packScenes(c,scenes);
  self.postMessage({type:'done',report,scenePack},[scenePack.buffer]);
 }catch(e){
  self.postMessage({type:'error',message:e.message||'计算未完成，请检查边界或网络。'});
 }
};
